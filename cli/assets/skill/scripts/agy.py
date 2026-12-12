"""One-way text worker for a Codex caller. A fallback returns to it; no host is launched on fallback."""
import argparse
from contextlib import contextmanager
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from urllib.parse import unquote, urlsplit
import uuid


class LocalOnly(Exception):
    """A normal routing outcome; the caller keeps the task."""
    def __init__(self, reason, usage=None):
        super().__init__(reason)
        self.usage = usage or {}
        self.attempt = {}


PERMISSIONS = {k: [] for k in ("allow", "ask")}
PERMISSIONS["deny"] = [f"{k}(*)" for k in (
    "read_file", "write_file", "command", "read_url", "download_url", "execute_url", "mcp")]
SETTINGS = {"toolPermission": "strict", "permissions": PERMISSIONS, "useG1Credits": False,
            "modelProvider": "", "disableSlashCommands": False}
MAX_INPUT = 24 * 1024
SECRET = re.compile(
    r"-----BEGIN [^\n]*PRIVATE KEY-----|(?:authorization\s*:\s*(?:bearer|basic)|private-token\s*:)\s*\S+"
    r"|(?<![a-z0-9])(?:gh[pousr]_|github_pat_|glpat-|sk-(?:proj-)?|xox[baprs]-)[A-Za-z0-9_-]{18,}"
    r"|\bnpm_[A-Za-z0-9]{30,}\b"
    r"|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\bAIza[A-Za-z0-9_-]{35}\b"
    r"|(?<![a-z0-9])(?:api[-_]?key|access[-_]?key|password|passwd|secret|token|_authToken)"
    r"""["']?\s*[:=](?![=>])\s*(?:["'][^\s"']|"""
    r"(?!(?:str(?:ing)?|null|none|undefined)\b|(?:[a-z_]\w*\.)+(?:env\.|token\b)|[a-z_]\w*\()"
    r"""[^\s"',;}\]]+)""", re.I)
INTERNAL_NAME = re.compile(
    r"(?<![\w.-])(?:localhost|[a-z0-9_-]+(?:\.[a-z0-9_-]+)*\.(?:localhost|local|localdomain|internal|lan|corp|intranet|home\.arpa))"
    r"\.?(?![a-z0-9_.-])", re.I | re.ASCII)
AUTHORITY = re.compile(r"""\b[a-z][a-z0-9+.-]*://[^\s/?#<>"'()]+""", re.I | re.ASCII)
IP_LITERAL = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?!\d)|(?<![\w:])(?:[a-f\d]{0,4}:){2,8}"
                        r"(?:(?:\d{1,3}\.){3}\d{1,3}|[a-f\d]{0,4})(?![\w:])", re.I | re.ASCII)
EXAMPLE_NETS = tuple(map(ipaddress.ip_network, ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32")))


def sensitive_input(prompt):
    """Conservative local checks, not a substitute for reviewing the brief. No DNS or logging."""
    if SECRET.search(prompt) or INTERNAL_NAME.search(prompt):
        return True
    for match in AUTHORITY.finditer(prompt):
        try:
            url = urlsplit(match[0])
        except ValueError:
            return True  # An ambiguous authority is not safe to classify.
        host = (url.hostname or "").rstrip(".")
        if url.password is not None or (url.username and url.scheme not in ("ssh", "git+ssh")):
            return True
        if host and "." not in host and ":" not in host:
            return True  # Unqualified intranet names.
    for match in IP_LITERAL.finditer(prompt):
        try:
            ip = ipaddress.ip_address(match[0])
        except ValueError:
            continue  # E.g. timestamps or language namespace separators.
        if ip.version == 6 and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if not ip.is_global and not any(ip in net for net in EXAMPLE_NETS):
            return True
    return False


def quota(text):
    names = {"Weekly Limit Remaining": "weekly", "Five Hour Limit Remaining": "five_hour"}
    found = {}
    for line in text.splitlines():
        fields = line.strip().split("\t")
        if len(fields) < 3 or fields[0] != "Gemini Models" or fields[1] not in names:
            continue
        key = names[fields[1]]
        if key in found or not re.fullmatch(r"(?:100|[1-9]?\d)%", fields[2]):
            raise LocalOnly("quota-unknown")
        found[key] = int(fields[2][:-1])
    if set(found) != set(names.values()):
        raise LocalOnly("quota-unknown")
    if not all(found.values()):
        raise LocalOnly("quota-exhausted")
    return found


def catalog(text):
    """Only named, direct native variants; provider aliases and orchestration are not workers."""
    rows = {}
    for line in text.splitlines():
        fields = line.strip().split("\t")
        if len(fields) != 2: continue
        key, label = fields
        if (not re.fullmatch(r"gemini-[a-z0-9][a-z0-9.-]{0,94}", key) or
                not re.fullmatch(r"Gemini [\w .()+-]{1,90}", label) or
                "orchestrat" in (key + label).lower()): continue
        if key in rows and rows[key] != label: raise LocalOnly("ambiguous-catalog")
        rows[key] = label
    if not rows or len(rows) > 160: raise LocalOnly("native-catalog-unavailable")
    return rows


def effort_info(raw):
    obj = json.loads(raw)
    cmd = obj["command"]
    if obj.get("status") != "SUCCESS" or obj.get("num_turns") != 0 or cmd.get("name") != "effort":
        raise LocalOnly("effort-unverified")
    data = cmd["data"]
    if data.get("adjustable") is False:
        return {"current": "fixed", "available": ["fixed"]}
    levels = data.get("available")
    if (data.get("adjustable") is not True or not isinstance(levels, list) or not levels or
            any(not isinstance(v, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,23}", v) or v == "fixed" for v in levels)
            or data.get("current") not in levels):
        raise LocalOnly("effort-unverified")
    return {"current": data["current"], "available": levels}


class Hints:
    """Best-effort metadata only: no briefs, answers, credentials or positive quota decisions."""
    def __init__(self, binary):
        self.root = None
        if not hasattr(os, "getuid") or not hasattr(os, "O_NOFOLLOW"): return
        try:
            account = Path.home() / ".gemini/google_accounts.json"
            if account.is_symlink() or not account.is_file(): return
            marks = [(s.st_dev, s.st_ino, s.st_mtime_ns, s.st_size) for s in (account.stat(), binary.stat())]
            self.key = hashlib.sha256(repr(marks).encode()).hexdigest()
            root = Path(tempfile.gettempdir()).resolve() / ("autocoding-agy-hints-" + str(os.getuid()))
            if any((v / ".git").exists() for v in (root, *root.parents)): return
            root.mkdir(mode=0o700, exist_ok=True)
            s = root.lstat()
            if stat.S_ISDIR(s.st_mode) and s.st_uid == os.getuid() and not (s.st_mode & 0o077):
                self.root = root
        except OSError: pass

    def get(self, name, ttl):
        if self.root is None: return None
        try:
            fd = os.open(self.root / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as f:
                s = os.fstat(f.fileno())
                if not stat.S_ISREG(s.st_mode) or s.st_uid != os.getuid() or s.st_mode & 0o077: return None
                entry = json.loads(f.read(32769)) if s.st_size <= 32768 else {}
            if entry["key"] == self.key and 0 <= time.time() - entry["at"] < ttl:
                return entry["value"]
        except (OSError, ValueError, TypeError, KeyError): pass

    def put(self, name, value):
        if self.root is None: return
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", dir=self.root, delete=False) as f:
                tmp = Path(f.name)
                json.dump({"key": self.key, "at": time.time(), "value": value}, f)
            os.replace(tmp, self.root / name)
        except OSError: pass
        finally:
            if tmp is not None: tmp.unlink(missing_ok=True)


def trusted_binary():
    paths = os.pathsep.join(s for s in os.get_exec_path() if os.path.isabs(s))
    exe = shutil.which("agy", path=paths)
    if not exe: raise LocalOnly("agy-not-installed")
    executable = Path(exe).absolute()
    for start in (Path.cwd().resolve(), Path(__file__).resolve().parent):
        for root in (start, *start.parents):
            if (root / ".git").exists():
                if any(root in p.parents for p in (executable, executable.resolve())):
                    raise LocalOnly("project-local-executable")
                break
    return executable.resolve()


def session_env():
    keys = ("PATH", "HOME", "USER", "LOGNAME", "USERPROFILE", "SYSTEMROOT", "WINDIR", "LOCALAPPDATA",
            "APPDATA", "TEMP", "TMP", "TMPDIR", "LANG", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")
    env = {k: v for k, v in os.environ.items() if k.upper() in keys}
    return {**env, "NO_COLOR": "1", "AGY_CLI_DISABLE_AUTO_UPDATE": "true", "AUTOCODING_AGY_WORKER": "1"}


def empty_project(home):
    # Print mode otherwise inherits the account's default project, even in a new cwd.
    file = home / ".gemini/config/projects/default-cli-project.json"
    if not file.is_file() or file.resolve() != file or file.stat().st_size > 4096:
        raise LocalOnly("default-project-not-isolated")
    data = json.loads(file.read_bytes())
    if (not isinstance(data, dict) or set(data) - {"id", "name", "projectResources"}
            or data.get("id") != "default-cli-project" or data.get("projectResources") not in ([], {})
            or not re.fullmatch(r"default(?:[ -]cli)?(?:[ -]project)?|cli project", str(data.get("name", "")), re.I)):
        raise LocalOnly("default-project-not-isolated")
    return file


@contextmanager
def worker_project():
    """Only a real dispatch needs a project. Never open or modify the user's default on macOS."""
    home = Path.home().resolve()
    if sys.platform != "darwin":
        empty_project(home)
        yield None
        return
    parent = home / ".gemini/config/projects"
    if parent.resolve() != parent or not parent.is_dir():
        raise LocalOnly("project-store-not-isolated")
    s = parent.stat()
    if s.st_uid != os.getuid() or s.st_mode & 0o022:
        raise LocalOnly("project-store-not-isolated")
    ident = str(uuid.uuid4())
    file = parent / (ident + ".json")
    payload = json.dumps({"id": ident, "name": "Autocoding worker", "projectResources": {}}).encode()
    # Publish a complete record exclusively; never replace a user's file. Keep
    # an inode handle so even an identical replacement is not ours to remove.
    with tempfile.NamedTemporaryFile(dir=parent, prefix=".autocoding-", suffix=".tmp") as record:
        record.write(payload); record.flush()
        os.link(record.name, file)
        try:
            yield file
        finally:
            try:
                record.seek(0)
                if os.path.samestat(os.fstat(record.fileno()), file.lstat()) and record.read(len(payload)+1) == payload:
                    file.unlink()
            except FileNotFoundError: pass


def isolation(binary, work, project=None):
    home = Path.home().resolve()
    if home == work or home in work.parents and sys.platform == "darwin":
        raise LocalOnly("workspace-not-isolated")
    for p in (work, *work.parents):
        if any((p / mark).exists() for mark in (".git", ".agents", "AGENTS.md", "GEMINI.md")):
            raise LocalOnly("workspace-not-isolated")
    if sys.platform == "darwin":
        if not Path("/usr/bin/sandbox-exec").is_file():
            raise LocalOnly("isolation-unavailable")
        # An empty cwd alone still imports global rules, hooks, plugins and other projects.
        # Mask the home, then expose only the official CLI and its authentication/runtime.
        lit = lambda p: json.dumps(str(p), ensure_ascii=False)
        cli = home / ".gemini/antigravity-cli"
        policy = ["(version 1)(allow default)", f"(deny file-read-data file-write* (subpath {lit(home)}))",
                  f"(allow file-read-data (literal {lit(binary)}))",
                  f"(allow file-read-data file-write* (subpath {lit(cli)}))"]
        if project is not None:
            policy.append(f"(allow file-read-data (literal {lit(project)}))")
        for p in (".gemini/oauth_creds.json", ".gemini/google_accounts.json", ".gemini/installation_id",
                  ".gemini/antigravity/antigravity_state.pbtxt", "Library/Keychains", ".cache/antigravity"):
            policy.append(f"(allow file-read-data (subpath {lit(home / p)}))")
        for p in ("brain", "implicit", "conversations", "knowledge", "skills", "rules", "agents", "plugins",
                  "mcp_config.json", "GEMINI.md", "AGENTS.md", "conversation_summaries.db"):
            policy.append(f"(deny file-read-data (subpath {lit(cli / p)}))")
        # An installed project may live outside the home. Hide its entire checkout as well.
        for p in (Path(__file__).resolve(), *Path(__file__).resolve().parents):
            if (p / ".git").exists() and p != work and p not in work.parents:
                policy.append(f"(deny file-read-data file-write* (subpath {lit(p)}))")
                break
        return ["/usr/bin/sandbox-exec", "-p", "".join(policy)]
    # On other hosts use the CLI's native strict tool policy only with a clean profile.
    empty_project(home)
    # Never remove a person's hooks/rules to manufacture an eligible environment.
    for name in (".gemini/.env", ".gemini/GEMINI.md", ".gemini/AGENTS.md", ".gemini/config/GEMINI.md",
                 ".gemini/config/AGENTS.md", ".gemini/config/rules", ".gemini/config/hooks.json",
                 ".gemini/config/plugins", ".gemini/config/skills", ".gemini/config/agents",
                 ".gemini/config/mcp_config.json", ".gemini/config/config.json", ".gemini/config/sidecars",
                 ".gemini/skills", ".gemini/agents", ".agents", ".gemini/antigravity/knowledge",
                 ".gemini/antigravity-cli/skills", ".gemini/antigravity-cli/agents"):
        p = home / name
        if p.is_symlink() or (p.exists() and (not p.is_dir() or any(p.iterdir()))):
            raise LocalOnly("ambient-profile-not-isolated")
    return []


def call(argv, cwd, env, data=None, timeout=25):
    proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, start_new_session=os.name == "posix")
    try:
        out, _ = proc.communicate(data, timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name == "posix":
            try: os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError: pass
        else:
            proc.kill()
        proc.communicate()
        raise LocalOnly("timed-out")
    if proc.returncode or len(out) > 2_000_000:
        raise LocalOnly("cli-unavailable-or-limited")
    return out.decode("utf-8", errors="strict")


def answer(events):
    results = []
    for line in events.splitlines():
        if not line.strip(): continue
        ev = json.loads(line)
        if not isinstance(ev, dict): raise LocalOnly("invalid-result")
        step = ev.get("step_update", {})
        if step.get("step_type") in ("tool", "subagent") or step.get("tool_info") or step.get("subagent_info"):
            raise LocalOnly("unexpected-tool-use")
        if ev.get("event") == "result": results.append(ev.get("result", {}))
    if len(results) != 1: raise LocalOnly("invalid-result")
    r = results[0]
    usage = {k: v for k, v in (r.get("usage") or {}).items() if k in (
        "input_tokens", "output_tokens", "thinking_tokens", "cache_read_tokens", "total_tokens") and type(v) is int and v >= 0}
    if r.get("status") != "SUCCESS" or r.get("num_turns") != 1 or not isinstance(r.get("response"), str) or not r["response"].strip():
        raise LocalOnly("no-usable-result", usage)
    return {"answer": r["response"], "usage": usage}


def route(prompt, probe=False, model=None, effort=None):
    # Deny recursion inside our own worker, including catalog or quota probes.
    # Absence is not proof of host identity; the directly invoked host owns routing.
    if os.environ.get("AUTOCODING_AGY_WORKER") == "1":
        raise LocalOnly("nested-worker")
    if not probe and (not prompt.strip() or len(prompt.encode()) > MAX_INPUT or sensitive_input(prompt)
                      or ("%" in prompt and sensitive_input(unquote(prompt)))):
        raise LocalOnly("input-not-shareable")
    binary = trusted_binary()
    if not probe and (not model or not effort):
        raise LocalOnly("select-model-and-effort")
    if effort is not None and (not model or not re.fullmatch(r"[a-z][a-z0-9-]{0,23}", effort)):
        raise LocalOnly("invalid-effort")
    with tempfile.TemporaryDirectory(prefix="autocoding-agy-") as temp:
        work = Path(temp).resolve()
        client = [*isolation(binary, work), str(binary)]
        cmd = [*client, "--sandbox", "--settings",
               json.dumps(SETTINGS), "--log-file", str(work / "cli.log")]
        env = session_env()
        hints = Hints(binary)
        if hints.get("limit", 20) is True: raise LocalOnly("quota-exhausted")
        def meta(flags, command, structured=False):
            fmt = ["--output-format", "json"] if structured else []
            return call([*cmd, *flags, "-p", command, *fmt, "--print-timeout", "15s"], work, env)
        def remaining():
            try: return quota(meta([], "/usage"))
            except LocalOnly as e:
                if str(e) == "quota-exhausted": hints.put("limit", True)
                raise
        available = remaining()
        # Cached catalog is a discovery hint only. Dispatch always checks the live catalog.
        advertised = hints.get("catalog", 120) if probe and not model else None
        if not isinstance(advertised, str):
            rows = catalog(call([*client, "models"], work, env))
            hints.put("catalog", "\n".join(k+"\t"+v for k, v in rows.items()))
        else:
            rows = catalog(advertised)
        if probe and not model:
            return {"route": "agy", "dispatched": False, "quota": available, "models": rows}
        if model not in rows: raise LocalOnly("model-not-advertised")
        flags = ["--model", model]
        if effort and effort != "fixed": flags += ["--effort", effort]
        if list(catalog(meta(flags, "/model"))) != [model]: raise LocalOnly("model-mismatch")
        levels = effort_info(meta(flags, "/effort", True))
        if effort is not None and levels["current"] != effort: raise LocalOnly("effort-mismatch")
        if probe:
            return {"route": "agy", "dispatched": False, "quota": available, "model": model, "efforts": levels}
        # Recheck the shared entitlement after selection, immediately before sending any material.
        available = remaining()
        attempt = {"model": model, "effort": effort, "dispatched": True}
        request = {"event": "user", "message": {"content": "You are a text-only worker for an existing task. "
                    "Use only the supplied text. Do not use tools, start Codex or agy, or delegate. "
                    "Return the requested deliverable directly.\n\n" + prompt}}
        start = time.monotonic()
        with worker_project() as project:
            send = cmd if project is None else [
                *isolation(binary, work, project), str(binary), "--project", project.stem, *cmd[len(client):]]
            try:
                raw = call([*send, *flags, "--disable-slash-commands", "--input-format", "stream-json",
                            "--output-format", "stream-json", "--print-timeout", "90s"], work, env,
                           (json.dumps(request, ensure_ascii=False) + "\n").encode(), 100)
                parsed = answer(raw)
            except (LocalOnly, OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
                error = exc if isinstance(exc, LocalOnly) else LocalOnly("invalid-or-unconfirmed-result")
                error.attempt = {**attempt, "elapsed_ms": int((time.monotonic()-start)*1000)}
                raise error
        return {"route": "agy", **attempt, "quota": available, "elapsed_ms": int((time.monotonic()-start)*1000), **parsed}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--probe", action="store_true", help="discover quota, models or a model's efforts; no model turn")
    group.add_argument("--share", choices=("public", "approved"), help="declare that the exact stdin is shareable")
    p.add_argument("--model", help="one exact, currently advertised direct Gemini model ID")
    p.add_argument("--effort", help="the task-selected effort advertised for that variant (fixed for a fixed model)")
    args = p.parse_args()
    try:
        prompt = "" if args.probe else sys.stdin.buffer.read(MAX_INPUT + 1).decode()
        result = route(prompt, args.probe, args.model, args.effort)
    except LocalOnly as e:
        result = {"route": "codex", "reason": str(e), "dispatched": False, **e.attempt}
        if e.usage: result["usage"] = e.usage
    except (OSError, UnicodeError, ValueError, TypeError, AttributeError, KeyError):
        result = {"route": "codex", "reason": "unavailable-or-unrecognized", "dispatched": False}
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
