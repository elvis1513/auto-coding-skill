"""Optional, one-way text worker. Never launches Codex or loads a project into agy."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile


class LocalOnly(Exception):
    """A normal routing outcome; the caller keeps the task."""
    def __init__(self, reason, usage=None):
        super().__init__(reason)
        self.usage = usage or {}


PERMISSIONS = {k: [] for k in ("allow", "ask")}
PERMISSIONS["deny"] = [f"{k}(*)" for k in (
    "read_file", "write_file", "command", "read_url", "download_url", "execute_url", "mcp")]
SETTINGS = {"toolPermission": "strict", "permissions": PERMISSIONS, "useG1Credits": False,
            "modelProvider": "", "disableSlashCommands": False}
MAX_INPUT = 24 * 1024
SECRET = re.compile(r"-----BEGIN [^\n]*PRIVATE KEY-----|(?:authorization\s*:\s*bearer|private-token\s*:)"
                    r"\s*\S+|(?:https?|ssh)://[^/\s:]+:[^/\s@]+@|(?:gh[pousr]_|sk-(?:proj-)?)"
                    r"[A-Za-z0-9_-]{18,}", re.I)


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


def native_model(text):
    for line in text.splitlines():
        fields = line.strip().split("\t")
        if len(fields) == 2 and re.fullmatch(r"gemini-[a-z0-9-]+", fields[0]) and fields[1].startswith("Gemini "):
            return fields[0]
    raise LocalOnly("native-gemini-not-selected")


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
    return {**env, "NO_COLOR": "1", "AGY_CLI_DISABLE_AUTO_UPDATE": "true"}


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


def isolation(binary, work):
    home = Path.home().resolve()
    if home == work or home in work.parents and sys.platform == "darwin":
        raise LocalOnly("workspace-not-isolated")
    for p in (work, *work.parents):
        if any((p / mark).exists() for mark in (".git", ".agents", "AGENTS.md", "GEMINI.md")):
            raise LocalOnly("workspace-not-isolated")
    default = empty_project(home)
    if sys.platform == "darwin":
        if not Path("/usr/bin/sandbox-exec").is_file():
            raise LocalOnly("isolation-unavailable")
        # An empty cwd alone still imports global rules, hooks, plugins and other projects.
        # Mask the home, then expose only the official CLI and its authentication/runtime.
        lit = lambda p: json.dumps(str(p), ensure_ascii=False)
        cli = home / ".gemini/antigravity-cli"
        policy = ["(version 1)(allow default)", f"(deny file-read-data file-write* (subpath {lit(home)}))",
                  f"(allow file-read-data (literal {lit(binary)}) (literal {lit(default)}))",
                  f"(allow file-read-data file-write* (subpath {lit(cli)}))"]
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


def route(prompt, probe=False):
    binary = trusted_binary()
    if not probe and (not prompt.strip() or len(prompt.encode()) > MAX_INPUT or SECRET.search(prompt)):
        raise LocalOnly("input-not-shareable")
    with tempfile.TemporaryDirectory(prefix="autocoding-agy-") as temp:
        work = Path(temp).resolve()
        client = [*isolation(binary, work), str(binary)]
        cmd = [*client, "--sandbox", "--settings",
               json.dumps(SETTINGS), "--log-file", str(work / "cli.log")]
        env = session_env()
        available = quota(call([*cmd, "-p", "/usage", "--print-timeout", "15s"], work, env))
        selection = call([*cmd, "-p", "/model", "--print-timeout", "15s"], work, env)
        try:
            model = native_model(selection)
        except LocalOnly:
            # Pick a currently advertised native model for this turn only; never switch the user's default.
            model = native_model(call([*client, "models"], work, env))
        if probe: return {"route": "agy", "quota": available, "model": model}
        # stdin only, one new turn. Never pass a repository path, a thread ID, or another CLI to the worker.
        request = {"event": "user", "message": {"content": "Use only the supplied text. Do not use tools or other agents. "
                    "Return the requested deliverable directly.\n\n" + prompt}}
        empty_project(Path.home().resolve())
        raw = call([*cmd, "--model", model, "--disable-slash-commands", "--input-format", "stream-json",
                    "--output-format", "stream-json", "--print-timeout", "90s"], work, env,
                   (json.dumps(request, ensure_ascii=False) + "\n").encode(), 100)
        return {"route": "agy", "quota": available, "model": model, **answer(raw)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--probe", action="store_true", help="account quota only; no model turn")
    group.add_argument("--share", choices=("public", "approved"), help="declare that the exact stdin is shareable")
    args = p.parse_args()
    try:
        prompt = "" if args.probe else sys.stdin.buffer.read(MAX_INPUT + 1).decode()
        result = route(prompt, args.probe)
    except LocalOnly as e:
        result = {"route": "codex", "reason": str(e)}
        if e.usage: result["usage"] = e.usage
    except (OSError, UnicodeError, ValueError, TypeError, AttributeError):
        result = {"route": "codex", "reason": "unavailable-or-unrecognized"}
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
