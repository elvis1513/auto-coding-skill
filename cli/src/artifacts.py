"""Preview or recoverably archive exact disposable files; never sweep a directory."""
import argparse
import contextlib
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src/git-workflow"))
from guard import DEV_REF, TASK_REF_PREFIX, TASK_SLUG, Rejected, ancestor, atomic_json, common_dir, git, owned_worktree, require_task, value


def relparts(name):
    parts = name.split("/")
    if not parts or any(p in {"", ".", "..", ".git"} or "\0" in p for p in parts):
        raise Rejected("Select exact regular files, not roots, traversal or Git metadata.")
    return parts


def visual_root(name, thread):
    if not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", thread):
        raise Rejected("A host-provided CODEX_THREAD_ID is required for visualization cleanup.")
    home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    base = home / "visualizations"
    if not home.is_absolute() or not name.startswith(str(base) + "/"):
        raise Rejected("Visualization is outside the host's current chat layout.")
    parts = relparts(name[len(str(base)) + 1:])
    if len(parts) < 5 or parts[3] != thread or not re.fullmatch(r"\d{4}/\d{2}/\d{2}", "/".join(parts[:3])):
        raise Rejected("Select a file under this chat's dated visualization root only.")
    datetime.date(*(int(p) for p in parts[:3]))
    return base.joinpath(*parts)


def snapshot(fd):
    s = os.fstat(fd)
    if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
        raise Rejected("Only individual, non-linked regular files may be archived.")
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def open_item(stack, path):
    # Pin each parent directory without following symlinks or changing mounts
    # through a symlink race. Only an explicitly selected leaf may be moved.
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(path.anchor, flags)
    stack.callback(os.close, parent)
    for part in path.parts[1:-1]:
        parent = os.open(part, flags, dir_fd=parent)
        stack.callback(os.close, parent)
    entry = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
    if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
        raise Rejected("Directories, links and special files cannot be archived.")
    fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    stack.callback(os.close, fd)
    before = snapshot(fd)
    digest = hashlib.sha256()
    while block := os.read(fd, 1024 * 1024):
        digest.update(block)
    if before != snapshot(fd):
        raise Rejected("Selected file changed while reading; preview again.")
    return parent, fd, before, digest.hexdigest()


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, prog="autocoding artifacts", allow_abbrev=False)
    ap.add_argument("--scratch", action="append", default=[], metavar="FILE", help="relative to .local/<branch-topic>/")
    ap.add_argument("--visual", action="append", default=[], metavar="ABS_FILE", help="exact disposable file in this chat's host visualization directory")
    ap.add_argument("--archive", metavar="PLAN", help="confirm ownership, no live use/handoff, and apply exactly this preview")
    args = ap.parse_args(argv)
    task = require_task()
    owned_worktree(task)
    slug = task["branch"][len(TASK_REF_PREFIX):]
    if not TASK_SLUG.fullmatch(slug):
        raise Rejected("Nonstandard legacy branch: review its scratch paths manually; nothing archived.")
    root = Path(task["worktree"])
    scratch = root / ".local" / slug
    thread = os.environ.get("CODEX_THREAD_ID", "")
    tip = value("rev-parse", "HEAD")
    chosen = []
    for name in args.scratch:
        path = scratch.joinpath(*relparts(name))
        if git("--literal-pathspecs", "ls-files", "--cached", "--", str(path), cwd=root).stdout:
            raise Rejected("Never archive tracked files, including project documents.")
        chosen.append(("scratch", path))
    chosen.extend(("visual", visual_root(n, thread)) for n in args.visual)
    if len({p for _, p in chosen}) != len(chosen):
        raise Rejected("Do not select a file more than once.")
    if not chosen:
        if args.archive is not None:
            raise Rejected("No files selected; nothing archived.")
        print(json.dumps({"scratch_root": str(scratch), "visual_thread_available": bool(thread),
                          "selected": [], "archived": False, "next": "Keep delivered/shared files; select known disposable files individually."}))
        return
    with contextlib.ExitStack() as stack:
        items, handles = [], []
        for kind, path in sorted(chosen):
            parent, fd, info, digest = open_item(stack, path)
            items.append({"kind": kind, "path": str(path), "fingerprint": info, "sha256": digest})
            handles.append((parent, fd, path))
        spec = {"branch": task["branch"], "worktree": str(root), "tip": tip, "thread": thread, "items": items}
        token = hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()
        if args.archive is None:
            print(json.dumps({"plan": token, "selected": items, "archived": False}))
            return
        if args.archive != token or not ancestor(tip, DEV_REF):
            raise Rejected("Changed plan or task tip not integrated into local dev; nothing archived.")
        recovery = common_dir() / "autocoding-recovery"
        recovery.mkdir(mode=0o700, exist_ok=True)
        s = recovery.lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid != os.getuid() or s.st_mode & 0o077:
            raise Rejected("Recovery directory is not private and owned by the current user.")
        if any(item["fingerprint"][0] != s.st_dev for item in items):
            raise Rejected("Cross-device move is not atomic; keep the files and use a reviewed host archive.")
        archive = Path(tempfile.mkdtemp(prefix="task-", dir=recovery))
        # The initial receipt makes even interrupted moves recoverable by slot.
        atomic_json(archive / "receipt.json", {**spec, "plan": token})
        try:
            for i, (parent, fd, path) in enumerate(handles):
                if value("rev-parse", "HEAD") != tip or require_task()["branch"] != task["branch"]:
                    raise Rejected("Task ownership or tip changed.")
                if items[i]["kind"] == "scratch" and git("--literal-pathspecs", "ls-files", "--cached", "--", str(path), cwd=root).stdout:
                    raise Rejected("File became tracked.")
                before = snapshot(fd)
                current = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
                if before != items[i]["fingerprint"] or (current.st_dev, current.st_ino) != before[:2]:
                    raise Rejected("A selected file changed before archival.")
                dest = archive / str(i)
                os.rename(path.name, dest, src_dir_fd=parent)
                moved = dest.lstat()
                if (moved.st_dev, moved.st_ino, moved.st_size, moved.st_mtime_ns) != before[:4]:
                    raise Rejected("File changed during its move; preserved for manual recovery.")
        except (Rejected, OSError) as error:
            raise Rejected(f"Stopped; all moved items retained at {archive}. {error}") from error
        print(json.dumps({"archived": True, "count": len(items), "receipt": str(archive / "receipt.json")}))


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (Rejected, OSError, ValueError, KeyError) as exc:
        print("[autocoding artifacts] " + str(exc), file=sys.stderr)
        sys.exit(1)
