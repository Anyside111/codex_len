import ast
from http.client import HTTPConnection
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.parse import urlencode
from unittest.mock import patch

from inspector.lab import ROOT, SKILL, capture, replay
from inspector.server import server, export_demo
from inspector.store import Catalog
from inspector.analyze import analyze, count
from inspector.prompt_compare import pointer_value, evidence_page
from main import BoxTests

try:
    import zstandard as zstd
except ImportError:
    zstd = None


def encoded(*data):
    return b"".join((json.dumps(x, ensure_ascii=False)+"\n").encode() for x in data)


def evt(kind, **p):
    return dict(type="event_msg",payload=dict(type=kind,**p))


def item(kind, **p):
    return dict(type="response_item",payload=dict(type=kind,**p))


def usage(i=100,c=60,o=20,r=8):
    return dict(input_tokens=i,cached_input_tokens=c,output_tokens=o,reasoning_output_tokens=r)


def token(total, last):
    return evt("token_count",info=dict(total_token_usage=total,last_token_usage=last))


def parsed(*rows):
    return analyze([(row,dict(f="f",n=i,h="h")) for i,row in enumerate(rows,1)],"test")


class Analytics(unittest.TestCase):
    def test_snapshot_and_cache(self):
        a=parsed(evt("token_count",info=None),token(usage(),usage()),token(usage(),usage()),
                 token(usage(230,130,35,15),usage(130,70,15,7)))
        self.assertEqual(a["usage"],dict(input=230,cached=130,uncached=100,output=35,reasoning=15,total=265))
        self.assertEqual(len(a["measures"]),2)
        self.assertEqual(a["basis"][0]["ref"]["n"],4)

    def test_no_totals(self):
        a=parsed(token(None,usage()))
        self.assertIsNone(a["usage"]["input"])
        self.assertEqual(a["measures"][0]["input"],100)

    def test_cli_missing_fields(self):
        a=parsed({"type":"turn.completed","usage":usage()},{"type":"turn.completed","usage":{"input_tokens":9,"output_tokens":1}})
        self.assertEqual(a["usage"]["input"],109)
        self.assertEqual(a["usage"]["total"],130)
        self.assertIsNone(a["usage"]["cached"])
        self.assertIsNone(a["usage"]["uncached"])

    def test_roles_and_dedup(self):
        a=parsed(dict(type="session_meta",payload={"base_instructions":{"text":"act"},"dynamic_tools":[{"name":"x"}]}),
                 item("message",role="user",content=[{"text":"# AGENTS.md instructions\nhi"}]),
                 item("message",role="user",content=[{"text":"<environment_context>"}]),
                 item("message",role="user",content=[{"text":"你好"}]),evt("user_message",message="你好"),
                 item("message",role="assistant",content=[{"text":"Done"}]),
                 evt("user_message",message="Next"),item("function_call",call_id="1",arguments="cat SKILL.md"),
                 item("function_call_output",call_id="1",output="name: test-skill"),dict(type="compacted"))
        self.assertEqual([p["text"] for p in a["prompts"]],["你好","Next"])
        cats={c["key"]:c["size"] for c in a["categories"]}
        self.assertEqual(cats["history"],count("你好")+count("Done")+count("cat SKILL.md"))
        self.assertTrue(all(cats[k] for k in ("tools","base","agents","env","skill","prompt")))
        self.assertEqual(len(a["warnings"]),1)

    def test_desktop_v2(self):
        record = dict(type="token_usage_record",payload=dict(response_id="r1",turn_id="t1",
                      usage=usage(),turn_token_usage=usage(),thread_token_usage=usage()))
        view = parsed(evt("task_started"),item("message",role="user",content=[{"text":"hey"}]),
                      evt("item_completed",item={"type":"UserMessage","content":[{"type":"text","text":"hey"}]}),
                      record,record,token(usage(),usage()))
        self.assertEqual(view["usage"]["input"],100)
        self.assertEqual(len(view["measures"]),1)
        self.assertEqual(len(view["turns"]),1)
        self.assertEqual(len(view["prompts"]),1)
        self.assertEqual(view["prompts"][0]["ref"]["n"],3)
        self.assertEqual(view["basis"][0]["ptr"],"/payload/thread_token_usage")

    def test_prompt_comparison_desktop_boundaries(self):
        def rec(response_id, turn_id, u):
            return dict(type="token_usage_record", payload=dict(response_id=response_id, turn_id=turn_id,
                        usage=u, turn_token_usage=u, thread_token_usage=u))
        view = parsed(
            dict(type="session_meta", payload={"base_instructions":{"text":"private base"}}),
            evt("task_started"),
            item("additional_tools", role="developer", tools=[{"name":"private tool"}]),
            item("message", role="developer", content=[{"text":"private developer"}]),
            item("message", role="user", content=[{"text":"<environment_context>private env"}]),
            item("message", role="user", content=[{"type":"input_text","text":"private prompt"}]),
            evt("item_completed", item={"type":"UserMessage","content":[{"type":"text","text":"private prompt"}]}),
            item("message",role="assistant",content=[{"text":"private first reply"}]),
            item("function_call",call_id="1",arguments="{}"),
            rec("r1","t1",usage()),
            item("function_call_output",call_id="1",output="private tool output"),
            evt("token_count",info=None),
            item("message",role="assistant",content=[{"text":"private second reply"}]),
            rec("r2","t1",usage(120)),
            evt("context_compacted"),
            evt("task_started"),
            evt("user_message", message="second turn"),
            item("message",role="user",content=[{"text":"second turn"}]),
            item("message",role="assistant",content=[{"text":"second turn reply"}]),
            rec("r3","t2",usage(80)))
        pc = view["promptComparison"]
        first, second = pc["turns"]
        pair = first["pairs"][0]
        self.assertEqual(pair["status"], "Text matches")
        self.assertEqual((pair["raw"]["ref"]["n"], pair["model"]["ref"]["n"]), (7,6))
        self.assertEqual(pair["raw"]["ptr"], "/payload/item/content")
        self.assertEqual(pair["model"]["ptr"], "/payload")
        self.assertEqual(first["requests"][0]["usage"]["input"], 100)
        self.assertEqual(first["requests"][0]["cutoff"], 7)
        self.assertEqual(first["requests"][1]["cutoff"], 12)
        labels = [c["label"] for c in pc["context"] if c["index"] < first["requests"][0]["cutoff"]]
        self.assertEqual(labels, ["Base instructions", "Additional tool schemas", "Developer message",
                                  "Environment (user-role context)", "Recorded user message"])
        self.assertEqual(pc["compactions"], [14])
        self.assertEqual(second["pairs"][0]["status"], "Text matches")
        self.assertEqual(second["requests"][0]["cutoff"], 18)
        self.assertNotIn("private", json.dumps(pc))
        self.assertGreater(view["categories"][1]["size"],0)

    def test_prompt_comparison_unmatched_and_capture(self):
        view = parsed(evt("task_started"),
                      item("message",role="user",content=[{"text":"<environment_context>auto"}]),
                      evt("user_message",message="actual"),
                      item("message",role="assistant",content=[{"text":"reply"}]),
                      token(usage(),usage()))
        pair = view["promptComparison"]["turns"][0]["pairs"][0]
        self.assertIsNone(pair["model"])
        self.assertEqual(pair["status"],"Model message not matched")
        view = parsed(dict(type="capture.start",prompt="captured"),
                      dict(type="turn.started"),
                      dict(type="turn.completed",usage=usage()))
        self.assertEqual(len(view["promptComparison"]["turns"]),1)
        t = view["promptComparison"]["turns"][0]
        self.assertEqual(t["pairs"][0]["raw"]["ptr"],"/prompt")
        self.assertFalse(t["requests"])
        self.assertIsNone(t["pairs"][0]["model"])

    def test_prompt_comparison_adjacent_candidate(self):
        view = parsed(evt("task_started"), item("message",role="user",content=[{"text":"wrapped actual"}]),
                      evt("user_message",message="actual"))
        pair=view["promptComparison"]["turns"][0]["pairs"][0]
        self.assertEqual(pair["status"],"Adjacent candidate; text differs")
        self.assertEqual(pair["model"]["ref"]["n"],2)

    def test_context_page_exact_pointer_and_limits(self):
        obj={"a/b":{"~key":[{"text":"long long long"},{"text":"short"}]}}
        self.assertEqual(pointer_value(obj,"/a~1b/~0key/1/text"),"short")
        fields=[dict(label="field",ref={"n":i},ptr=f"/a~1b/~0key/{i}/text") for i in range(2)]
        page=evidence_page(fields,lambda ref:obj,byte_limit=10)
        self.assertIn("value_omitted",page["records"][0])
        self.assertEqual(page["records"][1]["value"],"short")
        self.assertIsNone(page["next_offset"])
        page=evidence_page(fields,lambda ref:obj,limit=1)
        self.assertEqual(page["next_offset"],1)
        self.assertEqual(page["records"][0]["value"],"long long long")

    def test_english_dashboard_and_readme(self):
        import re
        files = list((ROOT/"inspector").glob("*.py")) + list((ROOT/"inspector/web").glob("*")) + [ROOT/"README.md", ROOT/"start.command"]
        for p in files:
            self.assertIsNone(re.search(r"[\u3400-\u9fff\uf900-\ufaff\u3000-\u303f]",p.read_text()),str(p))

    def test_inherited_metadata_preserves_subagent(self):
        agent = {"type":"session_meta","payload":{"source":{"subagent":{"thread_spawn":{}}},"base_instructions":"1234"}}
        parent = {"type":"session_meta","payload":{"source":"vscode","base_instructions":"1234"}}
        view = parsed(agent,parent,item("message",role="user",content=[{"text":"inherited task"}]))
        self.assertTrue(view["agent"])
        self.assertFalse(view["prompts"])
        self.assertEqual(view["categories"][0]["size"],1)

    def test_heuristic(self):
        self.assertEqual(count("国abcde"),3)
        self.assertIsNone(parsed()["usage"]["total"])

    def test_py39(self):
        for p in list((ROOT/"inspector").glob("*.py"))+[ROOT/"main.py"]:
            ast.parse(p.read_text(),feature_version=(3,9))


class Files(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name)
        self.logs=self.home/"logs"
        self.logs.mkdir()
        self.file=self.logs/"rollout-example.jsonl"
        self.work=self.home/"work"
        self.meta=dict(type="session_meta",payload=dict(id="example",cwd=str(self.work),originator="codex_work_desktop"))
        self.cat=Catalog(self.logs,self.work)

    def snapshot(self):
        return self.cat.snapshot()["sessions"][0]

    def test_monitor_status_without_sessions_and_scope_diagnostics(self):
        empty=self.cat.snapshot()
        self.assertEqual(empty["monitor"]["state"],"no_files")
        self.assertEqual(empty["monitor"]["projectPath"],str(self.work))
        self.assertEqual(empty["monitor"]["candidateFiles"],0)
        self.assertEqual(empty["monitor"]["loadedSessions"],0)
        other=self.logs/"outside.jsonl"
        other.write_bytes(encoded(dict(type="session_meta",payload={"cwd":str(self.home/"other"),"id":"other"})))
        self.file.write_bytes(encoded(dict(type="session_meta",payload={"id":"unknown"})))
        no_match=self.cat.snapshot()
        m=no_match["monitor"]
        self.assertEqual(m["state"],"no_project_match")
        self.assertEqual((m["candidateFiles"],m["outsideProject"],m["unknownCwd"]),(2,1,1))
        self.assertEqual(m["selectedSessions"],0)
        self.assertIsNotNone(m["latestFileWrite"])
        self.assertIsNone(m["latestLoadedWrite"])
        self.assertNotEqual(no_match["version"],empty["version"])
        self.assertEqual(self.cat.snapshot()["version"],no_match["version"])
        self.assertNotIn(str(self.home/"other"),json.dumps(m))
        self.file.write_bytes(encoded(self.meta,evt("user_message",message="hello")))
        matching=self.cat.snapshot()
        m=matching["monitor"]
        self.assertEqual(m["state"],"reading_logs")
        self.assertEqual((m["selectedSessions"],m["loadedSessions"],m["outsideProject"]),(1,1,1))
        self.assertEqual(m["latestLoadedWrite"],matching["sessions"][0]["modified"])
        self.assertEqual(Catalog(self.logs).snapshot()["monitor"]["loadedSessions"],2)

    def test_monitor_missing_directory_and_unreadable_log(self):
        missing=Catalog(self.home/"missing",self.work).snapshot()["monitor"]
        self.assertEqual(missing["state"],"directory_unavailable")
        self.assertEqual(missing["directory"],"missing")
        self.file.write_bytes(encoded(self.meta))
        with patch("inspector.store.first_meta",side_effect=RuntimeError("unreadable test log")):
            m=self.cat.snapshot()["monitor"]
        self.assertEqual(m["state"],"read_error")
        self.assertEqual(m["unreadableFiles"],1)
        self.assertEqual(m["loadedSessions"],0)

    def test_monitor_scope_limit_is_explicit(self):
        self.file.write_bytes(encoded(self.meta))
        (self.logs/"second.jsonl").write_bytes(encoded(dict(type="session_meta",payload={"id":"two","cwd":str(self.work)})))
        m=Catalog(self.logs,self.work,limit=1).snapshot()["monitor"]
        self.assertTrue(m["limitReached"])
        self.assertEqual((m["candidateFiles"],m["examinedFiles"],m["loadedSessions"]),(2,1,1))

    def test_live_and_partial_utf8(self):
        self.assertFalse(self.cat.snapshot()["sessions"])
        data=encoded(evt("user_message",message="图形"))
        self.file.write_bytes(encoded(self.meta)+b"bad\n"+data[:-5])
        a=self.snapshot()
        self.assertTrue(a["pending"])
        self.assertEqual(a["bad"],1)
        self.assertFalse(a["prompts"])
        with self.file.open("ab") as f:
            f.write(data[-5:]+encoded(token(usage(),usage())))
        b=self.snapshot()
        self.assertFalse(b["pending"])
        self.assertEqual(b["usage"]["cached"],60)
        p=b["prompts"][0]
        self.assertEqual(p["text"],"图形")
        self.assertEqual(p["ref"]["n"],3)
        source=self.cat.source(**p["ref"])
        self.assertEqual(source["raw"].encode(),data[:-1])
        self.assertTrue(source["editor"].endswith(":3:1"))
        self.assertEqual(b["timeline"],self.snapshot()["timeline"])

    def test_rotation_and_stale(self):
        self.file.write_bytes(encoded(self.meta,evt("user_message",message="first")))
        ref=self.snapshot()["prompts"][0]["ref"]
        self.file.write_bytes(encoded(self.meta,evt("user_message",message="second plus more")))
        with self.assertRaises(LookupError):
            self.cat.source(**ref)
        self.assertEqual(self.snapshot()["prompts"][0]["text"],"second plus more")
        self.file.unlink()
        with self.assertRaises(LookupError):
            self.cat.source(**ref)

    def test_project_filter_symlink(self):
        other=Path(str(self.work)+"_other")
        self.file.write_bytes(encoded(dict(type="session_meta",payload={"cwd":str(other)})))
        outside=self.home/"secret.jsonl"
        outside.write_bytes(encoded(self.meta))
        (self.logs/"symlink.jsonl").symlink_to(outside)
        self.assertFalse(self.cat.snapshot()["sessions"])

    @unittest.skipUnless(zstd,"zstandard not installed")
    def test_zst_concat_and_plain_permalinks(self):
        c=zstd.ZstdCompressor()
        a,b=encoded(self.meta),encoded(evt("user_message",message="one"))
        self.file.write_bytes(a+b)
        ref=self.snapshot()["prompts"][0]["ref"]
        self.file.unlink()
        Path(str(self.file)+".zst").write_bytes(c.compress(a)+c.compress(b))
        d=self.snapshot()
        self.assertEqual(ref,d["prompts"][0]["ref"])
        src=self.cat.source(**ref)
        self.assertIsNone(src["editor"])
        self.assertTrue(src["compressed"])
        self.assertEqual(src["raw"].encode(),b.rstrip())

    def test_mapped_cli_session(self):
        batch=self.home/"batch"
        batch.mkdir()
        (batch/"01-read.events.jsonl").write_bytes(encoded({"type":"thread.started","thread_id":"example"},
             {"type":"turn.completed","usage":usage(99)}))
        (batch/"01-read.prompt.jsonl").write_bytes(encoded({"type":"capture.start","prompt":"run it"}))
        self.cat=Catalog(self.logs,batch=batch)
        a=self.snapshot()
        self.assertEqual(a["usage"]["input"],99)
        self.assertEqual(a["prompts"][0]["text"],"run it")
        self.file.write_bytes(encoded(self.meta,evt("user_message",message="run it"),token(usage(),usage())))
        b=self.snapshot()
        self.assertEqual(len(self.cat.snapshot()["sessions"]),1)
        self.assertEqual(b["id"],a["id"])
        self.assertEqual(b["usage"]["input"],100)
        self.assertEqual(self.cat.source(**b["basis"][0]["ref"])["path"],str(self.file))

    def test_server_live_source_privacy_and_guards(self):
        app=server(self.cat,0)
        t=threading.Thread(target=app.serve_forever,daemon=True)
        t.start()
        self.addCleanup(app.server_close)
        self.addCleanup(app.shutdown)
        def req(path,headers=None):
            c=HTTPConnection("127.0.0.1",app.server_port,timeout=3)
            c.request("GET",path,headers={"X-Codex-Len":"local",**(headers or {})})
            r=c.getresponse()
            data=r.read()
            c.close()
            return r.status, data
        for uri in ("/","/ui.css","/ui.js","/explorer.css","/explorer.js"):
            self.assertEqual(req(uri)[0],200)
        self.assertEqual(req("/api/state",{"Host":"bad.example"})[0],403)
        self.assertEqual(req("/api/state",{"Origin":"https://bad.example"})[0],403)
        self.assertEqual(req("/../../etc/passwd")[0],404)
        first=json.loads(req("/api/state")[1])
        self.assertEqual(first["sessions"],[])
        self.assertEqual(first["monitor"]["state"],"no_files")
        self.file.write_bytes(encoded(self.meta,evt("user_message",message="private sentinel")))
        second=req("/api/state?v="+first["version"])[1]
        self.assertNotIn(b"private sentinel",second)
        obj=json.loads(second)
        self.assertEqual(obj["monitor"]["state"],"reading_logs")
        self.assertEqual(json.loads(req("/api/state?v="+obj["version"])[1]),{"unchanged":True})
        ref=obj["sessions"][0]["prompts"][0]["ref"]
        url="/api/source?"+urlencode(ref)
        self.assertEqual(req(url)[0],403)
        self.assertIn(b"private sentinel",req(url+"&reveal=1")[1])
        self.assertEqual(req("/api/source?reveal=1&f=../../secret&n=1&h=x")[0],409)
        self.file.write_bytes(encoded(self.meta,evt("task_started"),
            item("message",role="developer",content=[{"text":"private developer sentinel"}]),
            item("message",role="user",content=[{"text":"private sentinel"}]),
            evt("user_message",message="private sentinel"),
            item("message",role="assistant",content=[{"text":"private current response"}]),
            token(usage(),usage())))
        obj=json.loads(req("/api/state")[1])
        session=obj["sessions"][0]
        selected=session["promptComparison"]["turns"][0]["requests"][0]["ref"]
        key=f'{selected["f"]}-{selected["n"]}-{selected["h"]}'
        context_url="/api/context?"+urlencode(dict(session=session["id"],turn=1,request=key))
        self.assertEqual(req(context_url)[0],403)
        code,data=req(context_url+"&reveal=1")
        self.assertEqual(code,200)
        self.assertIn(b"private developer sentinel",data)
        self.assertNotIn(b"private current response",data)
        self.assertNotIn(b"private developer sentinel",req("/api/state")[1])
        page=json.loads(data)
        self.assertEqual(page["kind"],"logged_context_evidence")
        self.assertEqual(page["records"][1]["value"]["content"][0]["text"],"private sentinel")
        self.assertEqual(page["records"][1]["json_pointer"],"/payload")
        self.assertEqual(page["records"][1]["source"]["n"],4)
        self.assertEqual(req(context_url+"&reveal=1&offset=999")[0],409)
        self.file.write_bytes(encoded(self.meta,evt("user_message",message="private sentinel")))
        with self.file.open("ab") as f:
            f.write(encoded(token(usage(),usage())))
        self.assertEqual(json.loads(req("/api/state?v="+obj["version"])[1])["sessions"][0]["usage"]["input"],100)

    def test_replay_and_export(self):
        dest=self.home/"demo"
        replay(dest)
        self.assertEqual(len(list(dest.glob("*.jsonl"))),3)
        self.assertIn("BOX_SKILL_OK 5/5", (dest/"02-skill.jsonl").read_text())
        self.assertIn("Ran 5 tests", (dest/"03-modify.jsonl").read_text())
        with self.assertRaises(ValueError):
            export_demo(self.cat, self.home/"private.html")
        page=self.home/"ok.html"
        export_demo(Catalog(demo=True),page)
        self.assertIn("const embedded",page.read_text())
        self.assertNotIn('src="/ui.js"',page.read_text())

    def test_capture_harness(self):
        from types import SimpleNamespace
        seen=[]
        def mock_run(args,**kw):
            if args[1]=="login":
                return SimpleNamespace(returncode=0)
            work=kw["cwd"]
            self.assertEqual({str(x.relative_to(work)) for x in work.rglob("*") if x.is_file()},
                             {"main.py","README.md","AGENTS.md",str(SKILL)})
            seen.append(args[args.index("--sandbox")+1])
            if len(seen)==3:
                (work/"main.py").write_bytes((ROOT/"main.py").read_bytes())
            kw["stdout"].write(encoded({"type":"thread.started","thread_id":"abc"+str(len(seen))},
                                       {"type":"item.completed","item":{"type":"command_execution",
                                        "command":"python3 main.py --self-test","exit_code":0,
                                        "aggregated_output":"def intersects(box, origin, direction):\nBOX_SKILL_OK 5/5\nOK"}},
                                       {"type":"turn.completed","usage":usage()}))
            return SimpleNamespace(returncode=0)
        with patch("inspector.lab.find_cli",return_value="codex"),patch("subprocess.run",side_effect=mock_run),patch("subprocess.check_output",return_value=""):
            capture(self.home/"batch")
        self.assertEqual(seen,["read-only","read-only","workspace-write"])
        views=Catalog(self.logs,batch=self.home/"batch").snapshot()["sessions"]
        self.assertEqual(len(views),3)
        self.assertTrue(all(v["status"]=="Verified" for v in views))

if __name__=="__main__":
    unittest.main()
