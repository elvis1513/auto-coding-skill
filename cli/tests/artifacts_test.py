"""Black-box fixtures for the packaged cleanup entry; no real chat or product data."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / "src/index.js"
THREAD = "019f8291-0000-7000-8000-000000000001"


class Artifacts(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="skill-artifacts-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.main, self.task = self.root / "primary", self.root / "task"
        self.home = self.root / "host"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "CODEX_"))}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", CODEX_HOME=str(self.home), CODEX_THREAD_ID=THREAD)
        self.call(self.root, "git", "init", "-b", "dev", str(self.main))
        self.call(self.main, "git", "config", "user.name", "Fixture")
        self.call(self.main, "git", "config", "user.email", "fixture@example.invalid")
        (self.main / ".gitignore").write_text(".local/\n")
        self.call(self.main, "git", "add", ".gitignore")
        self.call(self.main, "git", "commit", "-m", "test: 初始化夹具")
        self.call(self.main, "git", "worktree", "add", "-b", "codex/demo", str(self.task))
        self.scratch = self.task / ".local/demo"
        self.visual = self.home / "visualizations/2026/07/21" / THREAD
        self.scratch.mkdir(parents=True)
        self.visual.mkdir(parents=True)

    def call(self, cwd, *args, ok=True):
        p = subprocess.run(args, cwd=cwd, env=self.env, text=True, capture_output=True)
        self.assertEqual(p.returncode == 0, ok, p.stderr + p.stdout)
        return p.stdout

    def tool(self, *args, ok=True):
        return self.call(self.task, "node", str(CLI), "artifacts", *map(str, args), ok=ok)

    def test_exact_selection_receipt_deliverable_and_worktree_retirement(self):
        preview, final = self.visual / "preview.svg", self.visual / "delivered.svg"
        preview.write_text("superseded"); final.write_text("still linked")
        (self.scratch / "trace").write_text("trace")
        args = ("--scratch", "trace", "--visual", preview)
        plan = json.loads(self.tool(*args))
        self.assertTrue(preview.exists())
        result = json.loads(self.tool(*args, "--archive", plan["plan"]))
        receipt = Path(result["receipt"])
        records = json.loads(receipt.read_text())["items"]
        self.assertEqual({(receipt.parent / str(i)).read_text() for i in range(len(records))}, {"superseded", "trace"})
        self.assertEqual(receipt.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(final.read_text(), "still linked")
        self.assertFalse(preview.exists())
        self.assertTrue(self.visual.is_dir())
        tip = json.loads(self.call(self.task, "node", str(CLI), "finish"))["tip"]
        self.call(self.task, "node", str(CLI), "finish", "--apply", tip)
        self.assertFalse(self.task.exists())
        self.assertTrue(final.is_file() and receipt.is_file())

    def test_refuses_changed_files_unmerged_tip_and_different_selection(self):
        f = self.scratch / "trace"
        f.write_text("first")
        token = json.loads(self.tool("--scratch", "trace"))["plan"]
        f.write_text("second")
        self.tool("--scratch", "trace", "--archive", token, ok=False)
        self.call(self.task, "git", "commit", "--allow-empty", "-m", "test: 未合入")
        token = json.loads(self.tool("--scratch", "trace"))["plan"]
        self.tool("--scratch", "trace", "--archive", token, ok=False)
        self.tool("--archive", token, ok=False)
        self.assertEqual(f.read_text(), "second")

    def test_refuses_other_chat_links_tracked_files_directories_and_traversal(self):
        other = self.visual.parent / "019f8291-0000-7000-8000-000000000002"
        other.mkdir()
        f = other / "live.html"; f.write_text("other chat")
        (self.scratch / "link").symlink_to(f)
        (self.scratch / "outside").symlink_to(other, target_is_directory=True)
        (self.scratch / "dir").mkdir()
        os.link(f, self.scratch / "hard")
        (self.scratch / "tracked").write_text("tracked")
        self.call(self.task, "git", "add", "-f", "--", ".local/demo/tracked")
        for args in (("--visual", f), ("--scratch", "link"), ("--scratch", "hard"), ("--scratch", "outside/live.html"),
                     ("--scratch", "tracked"), ("--scratch", "dir"), ("--scratch", "../other"), ("--visual", self.visual)):
            with self.subTest(args=args):
                self.tool(*args, ok=False)
        del self.env["CODEX_THREAD_ID"]
        self.tool("--visual", self.visual / "preview.svg", ok=False)
        self.assertEqual(f.read_text(), "other chat")


if __name__ == "__main__":
    unittest.main()
