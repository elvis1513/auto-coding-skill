"""Hermetic coverage: the test suite never invokes a real provider or reads a login."""
import importlib.util
import io
from contextlib import nullcontext
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

module = Path(__file__).resolve().parents[2] / "src/auto-coding-skill/scripts/agy.py"
spec = importlib.util.spec_from_file_location("optional_agy", module)
a = importlib.util.module_from_spec(spec)
spec.loader.exec_module(a)
QUOTA = "Gemini Models\tWeekly Limit Remaining\t98%\tdate\nGemini Models\tFive Hour Limit Remaining\t50%\tdate"
MODEL = "gemini-fixture-light"
LEVEL = "light"
ROW = MODEL+"\tGemini Fixture (Light)"
ALT = "gemini-9.2-example-deep"
CAT = "claude-fixture\tClaude Fixture\n"+ALT+"\tGemini Example (Deep)\n"+ROW+"\ngemini-pro-orchestrator\tOrchestrator (Fixture)"
RESULT = json.dumps({"event": "result", "result": {"num_turns": 1, "status": "SUCCESS", "response": "fixture",
                     "usage": {"input_tokens": 17, "output_tokens": 4, "unexpected": "private"}}})


def effort_reply(current=LEVEL, adjustable=True):
    return json.dumps({"status":"SUCCESS","num_turns":0,"command":{"name":"effort","data":{
        "adjustable":adjustable,"current":current,"available":[LEVEL,"deep"] if adjustable else []}}})


class Routing(unittest.TestCase):
    def route_with(self, prompt="synthetic task", probe=False, model=MODEL, effort=LEVEL, **replies):
        self.calls = []
        self.hints = Mock()
        self.hints.get.side_effect = lambda name, _: replies.get("cache",{}).get(name)
        def invoke(argv, where, env, data=None, timeout=None):
            self.assertTrue(Path(where).is_dir()); self.assertNotEqual(Path(where),Path.cwd())
            self.assertEqual(env["AUTOCODING_AGY_WORKER"],"1")
            for key in ("SSH_AUTH_SOCK","GEMINI_API_KEY","OPENAI_API_KEY","CODEX_THREAD_ID"):
                self.assertNotIn(key,env)
            self.calls.append((argv,data))
            if argv[-1:] == ["models"]:
                self.assertIsNone(data); return replies.get("catalog",CAT)
            settings=json.loads(argv[argv.index("--settings")+1])
            self.assertIs(settings["useG1Credits"],False); self.assertEqual(settings["toolPermission"],"strict")
            self.assertIn("mcp(*)",settings["permissions"]["deny"]); self.assertEqual(settings["modelProvider"],"")
            self.assertNotIn(prompt,argv)
            if data is not None:
                reply=replies.get("result",RESULT)
                if isinstance(reply,Exception):raise reply
                return reply
            command=argv[argv.index("-p")+1]
            if command=="/usage":
                again=sum("/usage" in c for c,_ in self.calls)>1
                return replies.get("last_quota",replies.get("quota",QUOTA)) if again else replies.get("quota",QUOTA)
            if command=="/model":return replies.get("selected",ROW)
            if command=="/effort":return replies.get("levels",effort_reply())
            self.fail("unexpected command "+command)
        with patch.object(a.shutil,"which",return_value="/fixture/agy"), patch.object(a,"isolation",return_value=[]), \
             patch.object(a,"empty_project"), patch.object(a,"worker_project",return_value=nullcontext(Path("/fixture/unique.json"))) as project, \
             patch.object(a,"Hints",return_value=self.hints), patch.object(a,"call",side_effect=invoke):
            self.project=project
            return a.route(prompt,probe,model,effort)

    def no_payload(self):
        self.assertFalse(any(data for _,data in self.calls)); self.project.assert_not_called()

    def test_worker_cannot_reenter_even_to_probe(self):
        with patch.dict(os.environ,{"AUTOCODING_AGY_WORKER":"1"}), patch.object(a,"trusted_binary") as lookup:
            for probe in (True, False):
                with self.assertRaisesRegex(a.LocalOnly,"nested-worker"):a.route("public",probe,MODEL,LEVEL)
            lookup.assert_not_called()

    def test_unavailable_windows_never_send_even_when_a_partner_has_quota(self):
        for q in (QUOTA.replace("98%","0%"),QUOTA.replace("50%","0%"),QUOTA.splitlines()[0],
                  QUOTA.replace("98%","101%"),QUOTA+"\n"+QUOTA.splitlines()[1],QUOTA.replace("Gemini Models","Other Models")):
            with self.assertRaises(a.LocalOnly):self.route_with(quota=q+"\nPartner Models\tWeekly Limit Remaining\t100%")
            self.assertEqual(len(self.calls),1);self.no_payload()

    def test_public_percentage_fixtures(self):
        cases=[("0%",True),("42%",True),("100%",True),("00%",False),("101%",False),("-1%",False),("50.5%",False),("50%%",False)]
        for text,valid in cases:
            with self.subTest(text=text):
                try:a.quota(QUOTA.replace("98%",text));parsed=True
                except a.LocalOnly as error:parsed=str(error)=="quota-exhausted"
                self.assertEqual(valid,parsed)

    def test_probe_exposes_only_direct_native_catalog_and_no_task(self):
        result=self.route_with(probe=True,model=None,effort=None)
        self.assertEqual(result["quota"],{"weekly":98,"five_hour":50})
        self.assertEqual(set(result["models"]),{MODEL,ALT});self.assertFalse(result["dispatched"]);self.no_payload()
        for bad in ("custom-provider\tGemini Fixture","claude-a\tClaude","gemini-orchestrator\tGemini Planner"):
            with self.assertRaises(a.LocalOnly):self.route_with(catalog=bad)
            self.no_payload()

    def test_no_implicit_default_or_first_row(self):
        for model,effort in ((None,None),(MODEL,None),(None,LEVEL)):
            with self.assertRaisesRegex(a.LocalOnly,"select-model-and-effort"):self.route_with(model=model,effort=effort)
            self.assertEqual(self.calls,[])
        for model,label,level in ((ALT,"Gemini Example (Deep)","deep"),(MODEL,"Gemini Fixture (Light)",LEVEL)):
            r=self.route_with(model=model,effort=level,selected=model+"\t"+label,levels=effort_reply(level))
            self.assertEqual((r["model"],r["effort"]),(model,level))
            flags=[c for c,d in self.calls if d][0]
            self.assertEqual(flags[flags.index("--model")+1],model);self.assertEqual(flags[flags.index("--effort")+1],level)

    def test_unlisted_or_silently_changed_selection_never_dispatches(self):
        for kwargs in ({"model":"claude-fixture"},{"model":"unknown"},{"catalog":ROW+"\n"+MODEL+"\tGemini Other"},
                       {"selected":ALT+"\tGemini Example"},{"levels":effort_reply("deep")},
                       {"levels":effort_reply().replace('"num_turns": 0','"num_turns": 1')},
                       {"levels":effort_reply("unsupported")},{"effort":"--override"}):
            with self.subTest(kwargs=kwargs),self.assertRaises(a.LocalOnly):self.route_with(**kwargs)
            self.no_payload()

    def test_inspect_efforts_and_fixed_model_without_setting_global_defaults(self):
        r=self.route_with(probe=True,effort=None)
        self.assertEqual(r["efforts"]["available"],[LEVEL,"deep"]);self.no_payload()
        r=self.route_with(effort="fixed",levels=effort_reply(None,False))
        self.assertTrue(r["dispatched"]);self.assertNotIn("--effort",[c for c,d in self.calls if d][0])
        with self.assertRaisesRegex(a.LocalOnly,"effort-mismatch"):self.route_with(effort="fixed")
        self.no_payload()

    def test_concurrent_spend_at_dispatch(self):
        with self.assertRaisesRegex(a.LocalOnly,"quota-exhausted"):self.route_with(last_quota=QUOTA.replace("50%","0%"))
        self.no_payload();self.hints.put.assert_any_call("limit",True)

    def test_cache_is_never_authority_to_send(self):
        r=self.route_with(probe=True,model=None,effort=None,cache={"catalog":ROW})
        self.assertEqual(list(r["models"]),[MODEL]);self.assertFalse(any(c[-1]=="models" for c,_ in self.calls))
        with self.assertRaisesRegex(a.LocalOnly,"model-not-advertised"):
            self.route_with(cache={"catalog":ROW},catalog=ALT+"\tGemini New")
        self.no_payload()
        with self.assertRaisesRegex(a.LocalOnly,"quota-exhausted"):self.route_with(cache={"limit":True})
        self.assertEqual(self.calls,[])

    def test_exactly_one_turn_stdin_only_no_privileged_tools(self):
        with patch.dict(os.environ,{k:"synthetic" for k in ("GEMINI_API_KEY","OPENAI_API_KEY","SSH_AUTH_SOCK","CODEX_THREAD_ID")}):
            r=self.route_with()
        self.assertEqual(r["answer"],"fixture");self.assertEqual(r["usage"],{"input_tokens":17,"output_tokens":4})
        [(cmd,body)]=[(cmd,data) for cmd,data in self.calls if data]
        self.project.assert_called_once();self.assertEqual(cmd[cmd.index("--project")+1],"unique")
        self.assertIn("synthetic task",json.loads(body)["message"]["content"]);self.assertIn("--disable-slash-commands",cmd)
        self.assertIn("--sandbox",cmd)
        self.assertTrue(all(f not in cmd for f in ("--continue","--remote-agent","--add-dir","--dangerously-skip-permissions")))

    def test_unsuccessful_or_uncertain_delivery_never_retries(self):
        tool=json.dumps({"event":"step_update","step_update":{"step_type":"tool","tool_name":"read_file"}})
        for result in ("",RESULT+"\n"+RESULT,tool+"\n"+RESULT,RESULT.replace("SUCCESS","ERROR"),
                       RESULT.replace('"num_turns": 1','"num_turns": 3'),RESULT.replace('"response": "fixture"','"response": ""'),
                       a.LocalOnly("timed-out"),a.LocalOnly("cli-unavailable-or-limited"),ValueError("invalid"),"{broken"):
            with self.assertRaises(a.LocalOnly) as e:self.route_with(result=result)
            self.assertTrue(e.exception.attempt["dispatched"]);self.assertEqual(sum(bool(d) for _,d in self.calls),1)

    def test_refuse_empty_oversize_or_clear_secrets_before_any_call(self):
        for bad in ("","authorization: bearer fake-fixture-only","-----BEGIN RSA PRIVATE KEY-----","x"*(a.MAX_INPUT+1)):
            with self.assertRaises(a.LocalOnly):self.route_with(prompt=bad)
            self.assertFalse(self.calls)

    def test_both_share_modes_refuse_private_inputs_before_cli_discovery_without_echo(self):
        samples = [
            "Review https://10.23.45.67:9999/path", "部署在172.18.0.1，检查接口", "192.168.22.9/24",
            "ssh://git@127.0.0.1:2222/repo", "http://169.254.1.1", "http://[::1]:1234/",
            "fd01:2::ab", "https://[fe80::1%25en0]/", "[::ffff:10.8.5.7]:80",
            "https://build-host/jobs", "http://localhost:5000/", "git@source.internal:org/repo",
            "//db.corp/api", "service.cluster.local", "https://ci.lan./job", "https%3A%2F%2Fsvc.internal",
            "postgresql://reader:synthetic@example.invalid/db", "https://synthetic@example.invalid/resource",
            "https://reader:%23placeholder@example.invalid/path",
            "Authorization: Basic Zml4dHVyZQ==", "X-API-Key: synthetic-value", "DEPLOY_TOKEN=synthetic",
            '{"password": "fixture-only"}', "https://example.invalid/file?access_token=fixture-only",
            "github_pat_" + "z"*35, "glpat-" + "z"*20, "npm_" + "z"*36,
        ]
        for mode in ("public", "approved"):
            for i, sample in enumerate(samples):
                stdin = io.TextIOWrapper(io.BytesIO(sample.encode()))
                with self.subTest(mode=mode, case=i), patch.object(a, "trusted_binary") as lookup, \
                     patch.object(a, "call") as call, patch.object(a.sys, "stdin", stdin), \
                     patch.object(a.sys, "argv", ["agy.py", "--share", mode, "--model", MODEL, "--effort", LEVEL]), \
                     patch.object(a.sys, "stdout", io.StringIO()) as out, patch.object(a.sys, "stderr", io.StringIO()) as err:
                    a.main()
                    lookup.assert_not_called()
                    call.assert_not_called()
                    self.assertEqual(err.getvalue(), "")
                    self.assertEqual(json.loads(out.getvalue()),
                                     {"route": "codex", "reason": "input-not-shareable", "dispatched": False})
                stdin.close()

    def test_public_examples_and_engineering_text_remain_shareable(self):
        for text in ("Compare https://docs.example.invalid:8443/api/v1 with https://example.org/docs",
                     "TEST-NET: https://192.0.2.14/ and https://[2001:db8::1]/ or [::ffff:192.0.2.14]",
                     "Review v1.2.3.4, foo::bar, .local/task/, //comment, IPv6 and DNS.",
                     "Explain token counts, password hashing, API_KEY lookup and an empty token = ''.",
                     "type Input = {password: string}; if (token == null) token = response.token;",
                     "const apiKey = process.env.API_KEY; const token = getToken();",
                     "Review npm_config_build_from_source and the branch task-long-synthetic-test-name.",
                     "Explain why this long hex string isn't a network address: " + "a"*16000,
                     "Compare 172.15.2.3, 172.32.0.1 and 192.169.0.1"):
            result = self.route_with(prompt=text)
            self.assertEqual(result["answer"], "fixture")
            self.assertEqual(sum(bool(data) for _, data in self.calls), 1)

    @unittest.skipUnless(hasattr(os,"getuid"),"requires a POSIX private cache")
    def test_metadata_cache_bounded_scoped_and_safe_under_links(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d).resolve();home=base/"home";marker=home/".gemini/google_accounts.json"
            marker.parent.mkdir(parents=True);marker.write_text("fixture");binary=base/"binary";binary.touch()
            with patch.object(Path,"home",return_value=home),patch.object(a.tempfile,"gettempdir",return_value=str(base)):
                h=a.Hints(binary);self.assertIsNotNone(h.root);h.put("catalog",ROW);self.assertEqual(h.get("catalog",120),ROW)
                with patch.object(a.time,"time",return_value=a.time.time()+121):self.assertIsNone(h.get("catalog",120))
                marker.write_text("different fixture account");self.assertIsNone(a.Hints(binary).get("catalog",120))
                path=h.root/"catalog";path.unlink();path.symlink_to(binary)
                self.assertIsNone(h.get("catalog",120));h.put("catalog",ROW);self.assertEqual(binary.read_bytes(),b"")
                os.chmod(h.root,0o755);self.assertIsNone(a.Hints(binary).root)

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
    def test_absent_project_stays_masked_if_another_session_creates_it(self):
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            base=Path(d).resolve();h=base/"profile";wk=base/"empty";wk.mkdir()
            default=h/".gemini/config/projects/default-cli-project.json";default.parent.mkdir(parents=True)
            with patch.object(Path,"home",return_value=h):cmd=a.isolation(Path("/bin/cat"),wk)
            default.write_text('{"projectResources":["other session"]}')
            r=subprocess.run(cmd+["/bin/cat",str(default)],capture_output=True)
            self.assertNotEqual(r.returncode,0);self.assertFalse(r.stdout)

    @unittest.skipUnless(sys.platform=="darwin","requires macOS project isolation")
    def test_private_project_is_exclusive_and_only_unchanged_own_records_retire(self):
        with tempfile.TemporaryDirectory() as d, patch.object(Path,"home",return_value=Path(d).resolve()):
            root=Path.home()/".gemini/config/projects";root.mkdir(parents=True)
            default=root/"default-cli-project.json";default.write_text("another session")
            with a.worker_project() as p:
                self.assertEqual(json.loads(p.read_bytes())["projectResources"],{});self.assertEqual(p.stat().st_mode & 0o777,0o600)
                with a.worker_project() as other:self.assertNotEqual(p,other);self.assertTrue(p.exists())
                self.assertFalse(other.exists())
            self.assertFalse(p.exists());self.assertEqual(default.read_text(),"another session")
            with self.assertRaises(ValueError):
                with a.worker_project() as failed:raise ValueError("test")
            self.assertFalse(failed.exists())
            with a.worker_project() as changed:changed.write_text("adopted by another session")
            with a.worker_project() as replaced:
                contents=replaced.read_bytes();replaced.unlink();replaced.write_bytes(contents)
            self.assertTrue(changed.exists());self.assertTrue(replaced.exists())

    @unittest.skipUnless(sys.platform=="darwin","requires macOS sandbox")
    def test_outer_sandbox_blocks_a_real_synthetic_home_rule(self):
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            base=Path(d).resolve();h=base/"profile";wk=base/"empty";wk.mkdir()
            f=h/".gemini/config/projects/default-cli-project.json";f.parent.mkdir(parents=True)
            f.write_text('{"id":"default-cli-project","name":"CLI Project","projectResources":{}}')
            rule=h/".gemini/GEMINI.md";rule.write_text("synthetic marker")
            with patch.object(Path,"home",return_value=h),a.worker_project() as project:
                cmd=a.isolation(Path("/bin/cat"),wk,project)
                for masked in (rule,f):
                    self.assertNotEqual(subprocess.run(cmd+["/bin/cat",str(masked)],capture_output=True).returncode,0)
                self.assertEqual(subprocess.run(cmd+["/bin/cat",str(project)],capture_output=True).returncode,0)


if __name__=="__main__": unittest.main()
