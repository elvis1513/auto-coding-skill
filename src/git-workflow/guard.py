#!/usr/bin/env python3
"""Local Git policy: isolated codex worktrees, verified integration into dev.

Explicit opt-in per clone; never installed by CI. This is an accident guard,
not a security boundary against an owner disabling or rewriting local hooks.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

VERSION = 3
STATE_FILE = "state.json"
TASK_REF_PREFIX = "refs/heads/codex/"
DEV_REF = "refs/heads/dev"
REMOTE_DEV_REF = "refs/remotes/origin/dev"
HOOKS_PATH_KEY = "core.hooksPath"
HOOKS = {
    "pre-commit", "pre-applypatch", "pre-rebase", "prepare-commit-msg", "post-commit",
    "post-applypatch", "post-merge", "post-rewrite", "pre-push", "reference-transaction",
}
OID = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
TASK_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
TITLE = re.compile(r"(?:feat|fix|docs|refactor|perf|test|build|ci|chore|style|revert)"
                   r"(?:\([^()\s]+\))?!?: (?P<summary>[^\s].*)")
HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af]")


class Rejected(Exception):
    pass


def git(*args, check=True, cwd=None):
    result = subprocess.run(["git", *args], cwd=cwd, text=True, capture_output=True)
    if check and result.returncode:
        raise Rejected("Git inspection failed: " + " ".join(args[:2]))
    return result


def value(*args, **kwargs):
    return git(*args, **kwargs).stdout.strip()


def common_dir():
    return Path(value("rev-parse", "--git-common-dir")).resolve()


def state_dir():
    return common_dir() / "codex-workflow-guard"


def atomic_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(data, stream, indent=2)
            stream.write("\n")
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def config():
    return json.loads((state_dir() / STATE_FILE).read_text())


def origin_destination():
    urls = value("remote", "get-url", "--push", "--all", "origin").splitlines()
    if len(urls) != 1 or not urls[0]:
        raise Rejected("A single approved origin push destination is required.")
    return urls[0]


def repository_binding():
    # Never infer ownership from the last author, a login, or global Git config.
    pair = []
    for key in ("user.name", "user.email"):
        values = value("config", "--local", "--get-all", key, check=False).splitlines()
        if len(values) != 1 or not values[0]:
            raise Rejected("Confirm this repository's identity and configure one clone-local " + key + ".")
        pair.append(values[0])
    if not re.fullmatch(r"[^@\s<>]+@[^@\s<>]+", pair[1]):
        raise Rejected("Configure a valid clone-local author email.")
    # The state needs neither an email nor a potentially credential-bearing URL.
    digest = hashlib.sha256(json.dumps([*pair, origin_destination()]).encode()).hexdigest()
    return pair, digest


def approved_identity():
    pair, binding = repository_binding()
    if binding != config().get("identity_binding"):
        raise Rejected("Clone identity or origin changed. Restore the approved repository settings; "
                       "review ownership before explicitly re-enrolling a different identity.")
    return pair


def check_task_spelling(ref):
    if not TASK_SLUG.fullmatch(ref[len(TASK_REF_PREFIX):]):
        raise Rejected("Name a new task branch codex/<lowercase-kebab-topic>, e.g. codex/fix-upload-retry.")


def published_or_certified(sha):
    return certified(sha) or ancestor(sha, REMOTE_DEV_REF)


def verified_source_author(sha, author, authored_at, message):
    # Only retain third-party attribution from an identifiable original in the
    # clone's accepted history. Never 'fix' imported authors with --reset-author.
    directory = Path(value("rev-parse", "--absolute-git-dir"))
    sources = []
    markers = ["CHERRY_PICK_HEAD", "rebase-merge/stopped-sha", "rebase-merge/amend", "rebase-apply/original-commit"]
    if (directory / "rebase-merge").is_dir() or (directory / "rebase-apply").is_dir():
        markers.append("REBASE_HEAD")
    for name in markers:
        marker = directory / name
        if marker.is_file():
            sources.append(marker.read_text().strip())
    trailer = re.search(r"^\(cherry picked from commit ([0-9a-f]+)\)$", message, re.M)
    if trailer:
        sources.append(trailer[1])
    for source in sources:
        if not OID.fullmatch(source) or source == sha:
            continue
        trusted = published_or_certified(source) or value(
            "for-each-ref", "--count=1", "--format=%(refname)", "--contains", source,
            "refs/remotes/origin/", check=False)
        if trusted and value("show", "-s", "--no-show-signature", "--format=%an%x00%ae%x00%at",
                             source).split("\0") == [*author, authored_at]:
            return True
    return False


def machine_trailer(key, value):
    if re.fullmatch(r".+ <[^<>\s]+@[^<>\s]+>|https?://\S+|I?[0-9a-f]{7,64}", value):
        return True
    if key.lower() in {"req", "sr", "fp", "ri", "fb", "refs", "fixes", "closes"}:
        return all(re.fullmatch(r"(?=[\w./#-]*\d)[\w./#-]+", t) for t in re.split(r"[, ]+", value))
    return False


def check_message(message):
    first, _, rest = message.partition("\n")
    title = TITLE.fullmatch(first)
    if not title or not HAN.search(title["summary"]):
        raise Rejected("Use type(scope): 中文摘要 or type: 中文摘要, e.g. fix(upload): 修复分片重试。")
    # Only actual trailing Git trailers are metadata. English prose before
    # them is not exempt, and a Chinese trailer must not mask an English body.
    trailers = subprocess.run(["git", "interpret-trailers", "--parse"], input=message,
                              text=True, capture_output=True, check=True).stdout.splitlines()
    lines = rest.rstrip().splitlines()
    residual = []
    for trailer in reversed(trailers):
        if not lines or lines[-1].strip() != trailer.strip():
            break
        line = lines.pop()
        key, _, val = trailer.partition(":")
        # Ticket IDs, hashes, URLs and identity trailers are data. A free-form
        # "Reason: English prose" or "BREAKING CHANGE: ..." is still prose.
        if not machine_trailer(key, val.strip()):
            residual.insert(0, line)
    if residual:
        lines.extend(["", *residual])
    prose = []
    fence = None
    for line in lines:
        stripped = line.strip()
        if fence:
            if stripped.startswith(fence):
                fence = None
        elif stripped.startswith(("\x60\x60\x60", "~~~")):
            fence = stripped[:3]
        elif re.fullmatch(r"\(cherry picked from commit [0-9a-f]+\)|This reverts commit [0-9a-f]+\.?|https?://\S+", stripped):
            continue
        else:
            prose.append(line)
    for paragraph in re.split(r"\n\s*\n", "\n".join(prose)):
        if re.search(r"[^\W\d_]", paragraph) and not HAN.search(paragraph):
            raise Rejected("Write each explanatory paragraph in Chinese; retain technical identifiers and genuine Git trailers.")


def prepare_generated_message(args):
    # Preserve normal Git merge/revert commands without changing a hand-written
    # subject, project trailers or historical commit objects.
    if len(args) < 2 or args[1] not in {"merge", "message"}:
        return
    path = Path(args[0])
    original = path.read_bytes()
    subject, sep, body = original.partition(b"\n")
    merge = re.fullmatch(rb"Merge (?:branch|remote-tracking branch|commit|tag) '([^']+)'(?: into [^\r\n]+)?", subject)
    if args[1] == "merge" and merge:
        title = "chore(merge): 合并 " + merge[1].decode("utf-8", "replace")
    elif subject.startswith(b'Revert "') and (match := re.search(rb"^This reverts commit ([0-9a-f]{40,64})\.", body, re.M)):
        title = "revert: 撤销提交 " + match[1][:12].decode()
    else:
        return
    path.write_bytes(title.encode() + sep + body)


def check_commit_metadata(sha):
    if published_or_certified(sha):
        return  # No retroactive lint of accepted work, imports or v2 receipts.
    inspect_commit(sha, approved_identity())


def inspect_commit(sha, pair):
    raw = git("show", "-s", "--no-show-signature", "--format=%an%x00%ae%x00%at%x00%cn%x00%ce%x00%B", sha).stdout
    an, ae, authored_at, cn, ce, body = raw.split("\0", 5)
    if [cn, ce] != pair:
        raise Rejected("Committer does not match the approved repository identity.")
    imported = [an, ae] != pair
    if imported and not verified_source_author(sha, [an, ae], authored_at, body):
        raise Rejected("Author does not match the approved repository identity or a verified original. "
                       "Preserve genuine authorship; use a verified source rather than re-attributing it.")
    check_message(body)


def ancestor(old, new):
    return bool(old and new) and git("merge-base", "--is-ancestor", old, new,
                                    check=False).returncode == 0


def task_context():
    directory = Path(value("rev-parse", "--absolute-git-dir")).resolve()
    if directory == common_dir():
        return None
    branch = value("symbolic-ref", "--quiet", "HEAD", check=False)
    if not branch:
        for folder in ("rebase-merge", "rebase-apply"):
            head_name = directory / folder / "head-name"
            if head_name.is_file():
                branch = head_name.read_text().strip()
                break
    if not branch.startswith(TASK_REF_PREFIX) or branch == TASK_REF_PREFIX:
        return None
    return {"branch": branch, "git_dir": str(directory),
            "worktree": value("rev-parse", "--show-toplevel")}


def require_task():
    task = task_context()
    if not task:
        raise Rejected("Develop in a linked worktree on codex/<task>, not dev or "
                       "the primary checkout. Create an independent worktree from "
                       "current dev; do not switch/stash another conversation's files.")
    return task


def receipt_path(sha):
    if not OID.fullmatch(sha):
        raise Rejected("Invalid commit identity")
    return state_dir() / "commits" / (sha + ".json")


def record(sha, context, kind="task"):
    atomic_json(receipt_path(sha), {"commit": sha, "kind": kind, **context})


def certified(sha):
    path = receipt_path(sha)
    if not path.is_file():
        return False
    data = json.loads(path.read_text())
    return data.get("commit") == sha and data.get("kind") in {
        "task", "integration", "existing-isolated-task", "rewrite",
    }


def verify_commits(tip, base, include_remote=False):
    exclusions = [config()["baseline"]]
    if base and set(base) != {"0"}:
        exclusions.append(base)
    if include_remote:
        remote = value("rev-parse", "--verify", REMOTE_DEV_REF, check=False)
        if remote:
            exclusions.append(remote)
    commits = value("rev-list", tip, *("^" + x for x in exclusions)).splitlines()
    missing = [sha for sha in commits if not certified(sha)]
    if missing:
        raise Rejected("Unverified commit origin: " + ", ".join(x[:12] for x in missing[:4])
                       + ". Commit/reconcile in the task's codex worktree first.")


def merge_tree(left, right):
    result = git("merge-tree", "--write-tree", left, right, check=False)
    if result.returncode or not result.stdout.splitlines():
        raise Rejected("Resolve merge conflicts in the independent codex worktree, "
                       "not in the shared dev checkout.")
    return result.stdout.splitlines()[0]


def safe_merge_commit(old, new):
    parents = value("show", "-s", "--format=%P", new).split()
    if len(parents) != 2 or parents[0] != old:
        return False
    try:
        verify_commits(parents[1], old, include_remote=True)
        if not certified(parents[1]):
            return False
        if value("show", "-s", "--format=%T", new) != merge_tree(*parents):
            return False
    except Rejected:
        return False
    check_commit_metadata(new)
    record(new, {"parents": parents}, "integration")
    return True


def commit_check():
    if task_context():
        return
    # A pure integration commit is not development on dev. Any manual content
    # change or conflicted merge must instead be resolved in the task worktree.
    if value("symbolic-ref", "--quiet", "HEAD", check=False) == DEV_REF:
        merge_head = Path(value("rev-parse", "--git-path", "MERGE_HEAD"))
        if merge_head.is_file():
            parents = merge_head.read_text().split()
            if len(parents) == 1 and certified(parents[0]):
                old = value("rev-parse", "HEAD")
                verify_commits(parents[0], old, include_remote=True)
                if value("write-tree") == merge_tree(old, parents[0]):
                    return
    require_task()


def prunes_only_loose(old, ref):
    """In the files backend a real packed deletion must lock packed-refs.

    At 'prepared', pack-refs has already committed the identical packed value
    and holds only the loose ref lock. Unknown layouts or zero OIDs fail closed.
    """
    if not OID.fullmatch(old) or set(old) == {"0"}:
        return False
    root = common_dir()
    loose = root / ref
    if (root / "packed-refs.lock").exists() or not Path(str(loose) + ".lock").is_file():
        return False
    try:
        if loose.is_symlink() or loose.read_bytes().strip() != old.encode():
            return False
        entry = (old + " " + ref).encode()
        with (root / "packed-refs").open("rb") as refs:
            return any(line.rstrip(b"\n") == entry for line in refs)
    except OSError:
        return False


def check_dev_reference(old, new, ref):
    if set(new) == {"0"} and prunes_only_loose(old, ref):
        return
    current = value("rev-parse", "--verify", ref, check=False)
    before = current if set(old) == {"0"} else old
    if set(new) == {"0"} or (before and not ancestor(before, new)):
        raise Rejected("dev deletion/history rewriting is blocked; integrate without force.")
    remote = value("rev-parse", "--verify", REMOTE_DEV_REF, check=False)
    if remote and ancestor(new, remote):
        return  # A clean fetch/fast-forward from the integration remote.
    if certified(new):
        verify_commits(new, before, include_remote=True)
        return
    if before and safe_merge_commit(before, new):
        return
    raise Rejected("Direct development on dev is blocked. Complete the codex worktree "
                   "change, reconcile latest dev, then fast-forward or make a pure merge.")


def reference_check(data):
    task = task_context()
    for line in data.splitlines():
        old, new, ref = line.split()
        if ref == "HEAD" and task and set(new) != {"0"} and old != new and OID.fullmatch(new):
            check_commit_metadata(new)
        if not ref.startswith("refs/heads/") or (old == new and set(new) != {"0"}):
            continue
        if ref == DEV_REF:
            check_dev_reference(old, new, ref)
        elif ref.startswith(TASK_REF_PREFIX) and set(new) == {"0"}:
            if prunes_only_loose(old, ref):
                continue
            tip = value("rev-parse", "--verify", ref, check=False)
            if tip and (any(w.get("branch") == ref for w in worktrees()) or not ancestor(tip, DEV_REF)):
                raise Rejected("Task branch still checked out or not integrated into local dev; keep it.")
        elif ref.startswith(TASK_REF_PREFIX) and set(old) == {"0"} and not value("rev-parse", "--verify", ref, check=False):
            check_task_spelling(ref)  # Existing task names can finish without being renamed.
        elif set(old) != {"0"} and set(new) != {"0"} and (not task or task["branch"] != ref):
            raise Rejected("Branch updates require that branch's independent codex worktree.")
        elif task and task["branch"] == ref and set(new) != {"0"}:
            check_commit_metadata(new)


def push_check(data, remote_name, url):
    for line in data.splitlines():
        _, tip, target, remote = line.split()
        if target != DEV_REF and not target.startswith(TASK_REF_PREFIX):
            continue
        approved_identity()
        if remote_name != "origin" or url != origin_destination():
            raise Rejected("Protected delivery requires the approved origin destination.")
        if set(tip) == {"0"}:
            if target == DEV_REF:
                raise Rejected("Deleting remote dev is blocked.")
            task = require_task()
            if target != task["branch"] or remote != value("rev-parse", "HEAD"):
                raise Rejected("Delete only this worktree's own remote task branch at its verified tip.")
            ready_worktree(task)
            remote_cleanup_state(target, remote)
            continue
        if target.startswith(TASK_REF_PREFIX) and set(remote) == {"0"}:
            check_task_spelling(target)
        if target.startswith(TASK_REF_PREFIX) and require_task()["branch"] != target:
            raise Rejected("Publish only this worktree's own task branch.")
        if set(remote) != {"0"} and not ancestor(remote, tip):
            raise Rejected("Fetch and reconcile the latest remote branch in the task "
                           "worktree before pushing; non-fast-forward updates are blocked.")
        # For task pushes to the integration remote, its fetched dev history
        # was already accepted there. No such exemption for dev or other remotes.
        verify_commits(tip, remote, include_remote=remote_name == "origin"
                       and target.startswith(TASK_REF_PREFIX))


def previous_hook(name, args, data):
    saved = config()["previous_hooks"]
    hook = Path(saved) / name
    if not hook.is_absolute():
        hook = Path(value("rev-parse", "--show-toplevel")) / hook
    if hook.is_file() and os.access(hook, os.X_OK):
        return subprocess.run([str(hook), *args], input=data, text=True).returncode
    return 0


def record_rewritten_commits(data):
    task = require_task()
    for line in data.splitlines():
        old, new = line.split()[:2]
        if not certified(old) and not ancestor(old, config()["baseline"]):
            raise Rejected("Rewritten commit lacks isolated-worktree provenance.")
        check_commit_metadata(new)
        record(new, task, "rewrite")


def dispatch(name, args):
    data = sys.stdin.read() if name in {"pre-push", "post-rewrite", "reference-transaction"} else ""
    if name in {"pre-commit", "pre-applypatch"}:
        commit_check()
    elif name == "prepare-commit-msg":
        prepare_generated_message(args)
    elif name == "pre-rebase":
        task = require_task()
        if len(args) > 1 and args[1] not in {task["branch"], task["branch"].removeprefix("refs/heads/")}:
            raise Rejected("Rebase only the branch owned by this worktree.")
    elif name == "reference-transaction" and args == ["prepared"]:
        reference_check(data)
    elif name == "pre-push":
        push_check(data, *args)
    elif name in {"post-commit", "post-applypatch", "post-merge"} and task_context():
        sha = value("rev-parse", "HEAD")
        check_commit_metadata(sha)
        record(sha, require_task())
    elif name == "post-rewrite":
        record_rewritten_commits(data)
    return previous_hook(name, args, data)


def worktree_fields(entry):
    pairs = (line.split(" ", 1) for line in entry.splitlines() if " " in line)
    return dict(pairs)


def worktrees():
    # -z preserves literal paths, including whitespace and non-ASCII characters.
    entries = git("worktree", "list", "--porcelain", "-z").stdout.split("\0\0")
    return [{k: v for k, _, v in (field.partition(" ") for field in entry.split("\0"))}
            for entry in entries if entry]


def owned_worktree(task):
    rows = worktrees()
    owners = [w for w in rows if w.get("branch") == task["branch"]]
    if (len(owners) != 1 or Path(owners[0]["worktree"]).resolve() != Path(task["worktree"]).resolve()
            or "locked" in owners[0] or "prunable" in owners[0] or "bare" in rows[0]):
        raise Rejected("Worktree is locked, shared, missing or not a uniquely attached task checkout.")
    directory = Path(task["git_dir"])
    if any((directory / name).exists() for name in (
            "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-apply", "rebase-merge", "sequencer", "BISECT_START")):
        raise Rejected("An unfinished Git operation still uses the task worktree.")
    return rows[0]["worktree"]


def empty_local_dirs(root):
    # Git reports an ignored .local/ even when only empty test directories remain.
    # Never follow links/mounts, and never exempt other ignored roots or actual data.
    remaining = [root]
    inspected = 0
    while remaining:
        directory = remaining.pop()
        inspected += 1
        if directory.is_symlink() or directory.is_mount() or not directory.is_dir():
            return False
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    if not entry.is_dir(follow_symlinks=False) or inspected + len(remaining) >= 1024:
                        return False
                    remaining.append(Path(entry.path))
        except OSError:
            return False
    return True


def ready_worktree(task):
    primary = owned_worktree(task)
    items = git("--no-optional-locks", "status", "--porcelain=v1", "-z", "--untracked-files=normal",
                "--ignored=matching", "--ignore-submodules=none", cwd=task["worktree"]).stdout.split("\0")
    for item in filter(None, items):
        if item == "!! .local/" and empty_local_dirs(Path(task["worktree"]) / ".local"):
            continue
        raise Rejected("Preserve tracked, untracked and ignored files first; "
                       "preview explicitly disposable files with autocoding artifacts.")
    return primary


def remote_cleanup_state(ref, tip):
    # Query the push endpoint, not a potentially stale (or differently routed) tracking ref.
    lines = value("ls-remote", "--refs", "--", origin_destination(), DEV_REF, ref).splitlines()
    refs = {name: sha for sha, name in (line.split("\t") for line in lines)}
    if ref in refs and refs[ref] != tip:
        raise Rejected("Remote task tip differs; another contributor may own it. Nothing will be deleted.")
    if not refs.get(DEV_REF) or not ancestor(tip, refs[DEV_REF]):
        raise Rejected("Cannot prove the exact task tip is in live remote dev. Fetch/review, then retry.")
    return "merged" if ref in refs else "absent"


def retire_local(task, primary, ref, tip):
    if require_task()["branch"] != ref or value("rev-parse", "HEAD") != tip or ready_worktree(task) != primary:
        raise Rejected("Task changed before worktree removal.")
    if not ancestor(tip, DEV_REF):
        raise Rejected("Local dev changed; keeping the task worktree.")
    os.chdir(primary)
    git("worktree", "remove", "--", task["worktree"])
    if any(w.get("branch") == ref for w in worktrees()) or not ancestor(tip, DEV_REF):
        raise Rejected("Worktree was removed; keeping the local ref because ownership or dev changed.")
    if git("update-ref", "-d", ref, tip, check=False).returncode:
        raise Rejected("Worktree was removed; exact local ref deletion refused. Inspect its new value.")
    if git("show-ref", "--verify", "--quiet", ref, check=False).returncode != 1:
        raise Rejected("Local branch absence not confirmed. Inspect the exact ref; do not retry broadly.")


def finish(argv):
    parser = argparse.ArgumentParser(prog="autocoding finish", description="Preview retirement of the current task worktree.")
    parser.add_argument("--remote", action="store_true", help="also verify and, only on apply, retire the exact origin task ref")
    parser.add_argument("--apply", metavar="FULL_TIP", help="confirm exclusive ownership, no pending MR/handoff and the previewed tip")
    args = parser.parse_args(argv)
    task = require_task()
    ref = task["branch"]
    tip = value("rev-parse", "--verify", ref)
    if args.apply is not None and (not OID.fullmatch(args.apply) or args.apply != tip):
        raise Rejected("Expected the exact full task tip from the preview; the task may have advanced.")
    primary = ready_worktree(task)
    if not ancestor(tip, DEV_REF):
        raise Rejected("Task tip is not in local dev. Keep this worktree and branch; do not force a cleanup.")
    remote = "not-checked"
    if args.remote:
        if value("config", "--bool", "--get", "remote.origin.mirror", check=False) == "true":
            raise Rejected("Do not retire a task ref through a mirror remote.")
        if (state_dir() / STATE_FILE).is_file() and config().get("identity_binding"):
            approved_identity()
        else:
            repository_binding()  # Never rely on a global identity, even without installed hooks.
            if value("remote", "get-url", "--all", "origin").splitlines() != [origin_destination()]:
                raise Rejected("Unpinned origin fetch and push destinations differ. Keep the remote branch for review.")
        remote = remote_cleanup_state(ref, tip)
    plan = {"worktree": task["worktree"], "branch": ref, "tip": tip, "local_dev_contains_tip": True,
            "remote": remote, "applied": False}
    if args.apply is None:
        print(json.dumps(plan))
        return
    if remote == "merged":
        # This lease is ONLY a compare-and-delete for a temporary name, never a forced update.
        try:
            git("push", "--no-follow-tags", "--force-with-lease=" + ref + ":" + tip, "origin", ":" + ref)
            if remote_cleanup_state(ref, tip) != "absent":
                raise Rejected("Remote ref still exists.")
        except Rejected as error:
            raise Rejected("Remote deletion not confirmed. Local worktree and ref kept; inspect the exact remote ref.") from error
        plan["remote"] = "deleted"
    # No checkout, stash, recursive deletion, force or branch scan. Repeat local
    # evidence before each mutation; Git refuses removal of a dirty/locked tree.
    try:
        retire_local(task, primary, ref, tip)
    except (Rejected, OSError) as error:
        raise Rejected("Remote: " + plan["remote"] + "; local cleanup incomplete: " + str(error)) from error
    print(json.dumps({**plan, "applied": True}))


def check_worktree_overrides():
    # A per-worktree override would silently defeat shared activation.
    for entry in value("worktree", "list", "--porcelain").split("\n\n"):
        path = worktree_fields(entry).get("worktree", "")
        if not path or not Path(path).is_dir():
            continue
        directory = Path(value("rev-parse", "--absolute-git-dir", cwd=path))
        cfg = directory / "config.worktree"
        if cfg.is_file() and value("config", "--file", str(cfg), "--get", HOOKS_PATH_KEY, check=False):
            raise Rejected("Existing worktree-specific hooksPath requires manual review.")


def replace_bytes(target, data, mode):
    if target.is_file() and target.read_bytes() == data and target.stat().st_mode & 0o777 == mode:
        return
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".pending-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            os.fchmod(stream.fileno(), mode)
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def hook_script(interpreter, name):
    # Preserve the selected interpreter; a package-manager upgrade can remove
    # its versioned path. A missing fallback still fails the Git operation.
    return ("#!/bin/sh\npy=" + shlex.quote(interpreter) + '\n[ -x "$py" ] || py=python3\n'
            'exec "$py" "${0%/*}/../guard.py" hook ' + name + ' "$@"\n').encode()


def install_hooks(root, state):
    payload = Path(__file__).read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    runtime = root / ("runtime-" + digest[:16])
    hooks = runtime / "hooks"
    hooks.mkdir(parents=True, exist_ok=True, mode=0o700)
    replace_bytes(runtime / "guard.py", payload, 0o600)
    old_dir = Path(state["previous_hooks"])
    if not old_dir.is_absolute():
        old_dir = Path(value("rev-parse", "--show-toplevel")) / old_dir
    names = HOOKS | ({path.name for path in old_dir.iterdir() if path.is_file()
                      and os.access(path, os.X_OK) and not path.name.endswith(".sample")}
                     if old_dir.is_dir() else set())
    for name in names:
        if not re.fullmatch(r"[a-z][a-z-]*", name):
            raise Rejected("Unexpected existing hook name; manual chaining required")
        replace_bytes(hooks / name, hook_script(sys.executable, name), 0o700)
    state.update(hooks_path=str(hooks), source_sha256=digest, version=VERSION,
                 interpreter=sys.executable, hook_names=sorted(names))
    atomic_json(root / STATE_FILE, state)
    return hooks


def record_existing_tasks(common, baseline):
    # Preserve already-running isolated tasks without rewriting their commits.
    for entry in value("worktree", "list", "--porcelain").split("\n\n"):
        fields = worktree_fields(entry)
        branch, path = fields.get("branch", ""), fields.get("worktree", "")
        if not branch.startswith(TASK_REF_PREFIX) or not Path(path).is_dir():
            continue
        directory = Path(value("rev-parse", "--absolute-git-dir", cwd=path)).resolve()
        if directory == common:
            continue
        for sha in value("rev-list", fields["HEAD"], "^" + baseline).splitlines():
            record(sha, {"branch": branch, "worktree": path, "git_dir": str(directory)},
                   "existing-isolated-task")


def install():
    version = re.match(r"git version (\d+)\.(\d+)", value("--version"))
    if not version or tuple(map(int, version.groups())) < (2, 38):
        raise Rejected("Git 2.38+ is required for reference checks and safe merge verification")
    if sys.version_info < (3, 9):
        raise Rejected("Python 3.9+ is required")
    root = state_dir()
    common = common_dir()
    check_worktree_overrides()
    effective = value("config", "--get", HOOKS_PATH_KEY, check=False)
    local = git("config", "--local", "--get", HOOKS_PATH_KEY, check=False)
    prior = config() if (root / STATE_FILE).is_file() else None
    if prior and effective != prior["hooks_path"]:
        raise Rejected("hooksPath changed since installation; preserve it and review before updating.")
    _, binding = repository_binding()
    if prior and prior.get("identity_binding", binding) != binding:
        raise Rejected("Refusing to repin a changed identity or origin during install.")
    if prior:
        state = prior
    else:
        state = {"version": VERSION, "baseline": value("rev-parse", REMOTE_DEV_REF),
                 "previous_local": local.stdout.strip() if local.returncode == 0 else None,
                 "previous_hooks": effective or str(common / "hooks")}
    state["identity_binding"] = binding
    hooks = install_hooks(root, state)
    if not prior:
        record_existing_tasks(common, state["baseline"])
    git("config", "--local", HOOKS_PATH_KEY, str(hooks))
    print(json.dumps({"installed": True, "version": VERSION, "hooks_path": str(hooks),
                      "chained_hooks": state["previous_hooks"]}))


def status():
    state = config()
    actual = value("config", "--get", HOOKS_PATH_KEY, check=False)
    runtime = Path(state["hooks_path"]).parent / "guard.py"
    version_ok = state["version"] == VERSION
    source_ok = hashlib.sha256(Path(__file__).read_bytes()).hexdigest() == state["source_sha256"]
    runtime_ok = runtime.is_file() and hashlib.sha256(runtime.read_bytes()).hexdigest() == state["source_sha256"]
    pinned = state.get("interpreter", "")
    interpreter = "pinned" if pinned and os.access(pinned, os.X_OK) else (
        "path-fallback" if version_ok and shutil.which("python3") else "unknown-or-missing")
    hooks_ok = version_ok and all(
        re.fullmatch(r"[a-z][a-z-]*", h) and (Path(actual) / h).is_file()
        and os.access(Path(actual) / h, os.X_OK)
        and (Path(actual) / h).read_bytes() == hook_script(pinned, h)
        for h in HOOKS | set(state.get("hook_names", [])))
    try:
        identity_ok = repository_binding()[1] == state.get("identity_binding")
    except Rejected:
        identity_ok = False
    ok = (actual == state["hooks_path"] and version_ok and source_ok and runtime_ok
          and hooks_ok and identity_ok and interpreter != "unknown-or-missing")
    print(json.dumps({"ok": ok, "version": state["version"], "hooks_path": actual,
                      "expected_version": VERSION, "source_matches": source_ok,
                      "runtime_matches": runtime_ok, "hooks_match": hooks_ok, "identity_matches": identity_ok,
                      "interpreter": interpreter,
                      "chained_hooks": state["previous_hooks"]}))
    return 0 if ok else 1


def uninstall():
    state = config()
    if value("config", "--get", HOOKS_PATH_KEY, check=False) != state["hooks_path"]:
        raise Rejected("hooksPath changed; refusing to overwrite another configuration")
    if state["previous_local"] is None:
        git("config", "--local", "--unset", HOOKS_PATH_KEY)
    else:
        git("config", "--local", HOOKS_PATH_KEY, state["previous_local"])
    # Keep receipts/runtime available for recovery; no files or branches removed.
    (state_dir() / STATE_FILE).rename(state_dir() / "uninstalled-state.json")
    print("Previous hooks configuration restored; recovery data retained.")


def main():
    try:
        command = sys.argv[1] if len(sys.argv) > 1 else "status"
        if command == "hook":
            return dispatch(sys.argv[2], sys.argv[3:])
        if command == "install":
            install()
        elif command == "status":
            return status()
        elif command == "uninstall":
            uninstall()
        elif command == "check":
            commit_check()
        elif command == "finish":
            finish(sys.argv[2:])
        elif command == "check-commit":
            if len(sys.argv) > 3:
                raise Rejected("Use check-commit [REV] on one actual task commit.")
            rev = sys.argv[2] if len(sys.argv) == 3 else "HEAD"
            sha = value("rev-parse", "--verify", "--end-of-options", rev + "^{commit}")
            pinned = (state_dir() / STATE_FILE).is_file() and config().get("identity_binding")
            inspect_commit(sha, approved_identity() if pinned else repository_binding()[0])
            print(json.dumps({"ok": True, "commit": sha, "identity": "pinned" if pinned else "clone-local"}))
        else:
            raise Rejected("Use install, status, check, finish or uninstall")
        return 0
    except (Rejected, OSError, ValueError, KeyError) as error:
        print("[codex-workflow-guard] " + str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
