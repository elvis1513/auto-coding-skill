"""Hermetic coverage: the test suite never invokes a real provider or reads a login."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

module = Path(__file__).resolve().parents[2] / "src/auto-coding-skill/scripts/agy.py"
spec = importlib.util.spec_from_file_location("optional_agy", module)
a = importlib.util.module_from_spec(spec)
spec.loader.exec_module(a)
QUOTA = "Gemini Models\tWeekly Limit Remaining\t98%\tdate\nGemini Models\tFive Hour Limit Remaining\t50%\tdate"
MODEL = "gemini-fixture\tGemini Fixture"
RESULT = json.dumps({"event": "result", "result": {"num_turns": 1, "status": "SUCCESS", "response": "fixture",
                     "usage": {"input_tokens": 17, "output_tokens": 4, "unexpected": "private"}}})


class Routing(unittest.TestCase):
    def route_with(self, replies, prompt="synthetic task", probe=False):
        calls = []
        def invoke(argv, where, env, data=None, timeout=None):
            self.assertTrue(Path(where).is_dir())
            self.assertNotEqual(Path(where), Path.cwd())
            self.assertNotIn("SSH_AUTH_SOCK", env)
            self.assertNotIn("GEMINI_API_KEY", env)
            self.assertNotIn("OPENAI_API_KEY", env)
            self.assertNotIn("CODEX_THREAD_ID", env)
            if argv[-1:] == ["models"]:
                self.assertIsNone(data)
                calls.append((argv,data))
                return replies[len(calls)-1]
            opts=json.loads(argv[argv.index("--settings")+1])
            self.assertIs(opts["useG1Credits"], False)
            self.assertEqual(opts["toolPermission"], "strict")
            self.assertIn("mcp(*)", opts["permissions"]["deny"])
            self.assertEqual(opts["modelProvider"], "")
            self.assertNotIn(prompt, argv)
            calls.append((argv,data))
            return replies[len(calls)-1]
        self.calls = calls
        with patch.object(a.shutil, "which", return_value="/fixture/agy"), patch.object(a, "isolation", return_value=[]), \
             patch.object(a, "empty_project"), patch.object(a,"call",side_effect=invoke):
            return a.route(prompt,probe)

    def test_empty_windows_never_send_a_task_to_either_model(self):
        for q in [QUOTA.replace("98%","0%"), QUOTA.replace("50%","0%"), QUOTA.splitlines()[0],
                  QUOTA.replace("98%","101%"), QUOTA+"\n"+QUOTA.splitlines()[1],
                  QUOTA.replace("Gemini Models","Another group")]:
            with self.assertRaises(a.LocalOnly):self.route_with([q])
            self.assertEqual(len(self.calls),1)
            self.assertIsNone(self.calls[0][1])

    def test_probe_never_sends_prompt_and_private_provider_is_not_used(self):
        report=self.route_with([QUOTA,MODEL],probe=True)
        self.assertEqual(report["quota"],{"weekly":98,"five_hour":50})
        self.assertTrue(all(data is None for _,data in self.calls))
        for wrong in ("anything else","custom-api://endpoint\tGemini Fixture","claude-fixture\tClaude"):
            with self.assertRaises(a.LocalOnly):self.route_with([QUOTA,wrong,wrong])
            self.assertTrue(all(data is None for _,data in self.calls))
        self.assertEqual(self.route_with([QUOTA,"a different group",MODEL,RESULT])["model"],"gemini-fixture")

    def test_exactly_one_turn_stdin_only_with_no_recursive_or_privileged_tools(self):
        with patch.dict(os.environ,{"GEMINI_API_KEY":"dummy","OPENAI_API_KEY":"dummy","SSH_AUTH_SOCK":"dummy","CODEX_THREAD_ID":"dummy"}):
            r=self.route_with([QUOTA,MODEL,RESULT])
        self.assertEqual(r["answer"],"fixture")
        self.assertEqual(r["usage"],{"input_tokens":17,"output_tokens":4})
        traffic=[(cmd,data) for cmd,data in self.calls if data]
        self.assertEqual(len(traffic),1)
        cmd,data=traffic[0]
        self.assertIn("synthetic task",json.loads(data)["message"]["content"])
        self.assertIn("--disable-slash-commands",cmd)
        self.assertIn("--sandbox",cmd)
        self.assertTrue(all(flag not in cmd for flag in ("--continue","--remote-agent","--add-dir","--dangerously-skip-permissions")))

    def test_empty_failed_multiple_or_tool_using_responses_do_not_become_answers(self):
        tool=json.dumps({"event":"step_update","step_update":{"step_type":"tool","tool_name":"run_command"}})
        for stream in ("", RESULT+"\n"+RESULT,tool+"\n"+RESULT,RESULT.replace("SUCCESS","ERROR"),
                       RESULT.replace('"num_turns": 1','"num_turns": 3'),RESULT.replace('"response": "fixture"','"response": ""')):
            with self.assertRaises(a.LocalOnly):self.route_with([QUOTA,MODEL,stream])
            self.assertEqual(len(self.calls),3)

    def test_refuse_empty_oversize_or_clear_credentials_before_any_call(self):
        for bad in ("", "authorization: bearer fake-fixture-only", "-----BEGIN RSA PRIVATE KEY-----","x"*(a.MAX_INPUT+1)):
            with self.assertRaises(a.LocalOnly):self.route_with([],bad)
            self.assertFalse(self.calls)

    def test_default_project_must_be_the_empty_builtin_not_a_link_or_multi_root(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d).resolve(); f=root/".gemini/config/projects/default-cli-project.json";f.parent.mkdir(parents=True)
            valid={"id":"default-cli-project","name":"CLI Project","projectResources":{}}
            for res in ({},[]):
                f.write_text(json.dumps(dict(valid,projectResources=res)));self.assertEqual(a.empty_project(root),f)
            for item in (dict(valid,projectResources={"folder":"private"}),dict(valid,name="private project"),dict(valid,extra="private"),{}):
                f.write_text(json.dumps(item))
                with self.assertRaises(a.LocalOnly):a.empty_project(root)
            if os.name=="posix":
                alt=root/"other";f.rename(alt);f.symlink_to(alt)
                with self.assertRaises(a.LocalOnly):a.empty_project(root)

    def test_missing_client_is_an_ordinary_fallback(self):
        with patch.object(a.shutil,"which",return_value=None),self.assertRaisesRegex(a.LocalOnly,"not-installed"):
            a.route("public")

    def test_repo_executable_cannot_receive_a_brief(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d).resolve();(root/".git").mkdir();exe=root/"agy";exe.touch()
            with patch.object(Path,"cwd",return_value=root),patch.object(a.shutil,"which",return_value=str(exe)),self.assertRaisesRegex(a.LocalOnly,"project-local"):
                a.trusted_binary()

    @unittest.skipUnless(sys.platform=="darwin","requires macOS sandbox")
    def test_outer_sandbox_blocks_a_real_synthetic_home_rule(self):
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            base=Path(d).resolve();h=base/"profile";wk=base/"empty";wk.mkdir()
            f=h/".gemini/config/projects/default-cli-project.json";f.parent.mkdir(parents=True)
            f.write_text('{"id":"default-cli-project","name":"CLI Project","projectResources":{}}')
            rule=h/".gemini/GEMINI.md";rule.write_text("synthetic marker")
            with patch.object(Path,"home",return_value=h):cmd=a.isolation(Path("/bin/cat"),wk)
            self.assertNotEqual(subprocess.run(cmd+["/bin/cat",str(rule)],capture_output=True).returncode,0)
            self.assertEqual(subprocess.run(cmd+["/bin/cat",str(f)],capture_output=True).returncode,0)


if __name__=="__main__": unittest.main()
