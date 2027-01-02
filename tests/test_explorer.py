"""Regression checks for the trace, privacy, cache split and demo."""
import json
import tempfile
from pathlib import Path
import unittest

from inspector.analyze import analyze
from inspector.server import export_demo, state
from inspector.store import Catalog


def parse(*objects):
    return analyze([(obj, {"f":"f", "n":n, "h":str(n)}) for n, obj in enumerate(objects,1)], "test")


def item(kind, **data):
    return {"type":"response_item", "payload":{"type":kind, **data}}


def event(name, **data):
    return {"type":"event_msg", "payload":{"type":name, **data}}


def reading(key, i, c=None):
    usage = {"input_tokens":i, "output_tokens":12}
    if c is not None:
        usage["input_tokens_details"] = {"cached_tokens":c, "cache_write_tokens":45}
    return {"type":"token_usage_record", "payload":{"response_id":key, "usage":usage}}


class Traces(unittest.TestCase):
    def test_overlapping_calls_and_reversed_returns(self):
        d = parse(event("task_started"), item("message",role="assistant",content="Public note"),
                  item("function_call",name="exec_command",arguments='{"cmd":"cat private.txt"}',call_id="a"),
                  item("function_call",name="exec_command",arguments='{"cmd":"pytest"}',call_id="b"),
                  reading("r1",2200,900),
                  item("function_call_output",call_id="b",output="Process exited with code 1\nfailed"),
                  item("function_call_output",call_id="a",output="private source"),
                  item("message",role="assistant",phase="final_answer",content="Done"),
                  reading("r2",2450,1500),event("task_complete"))
        run=d["runs"][0]
        note,a,b,answer=run["steps"]
        self.assertEqual((a["result"]["ref"]["n"],b["result"]["ref"]["n"]),(7,6))
        self.assertEqual((a["request"],a["nextRequest"],b["noteIndex"]),(0,1,0))
        self.assertEqual((a["title"],b["title"],b["status"]),("Read file","Run tests","Failed"))
        self.assertEqual((run["tools"],run["failures"],run["status"]),(2,1,"Complete"))
        self.assertNotIn("private",json.dumps(run))
        self.assertEqual(answer["kind"],"answer")

    def test_no_id_and_separate_turns(self):
        d=parse(event("task_started"),item("function_call",call_id="s",name="exec_command"),
                item("function_call_output",output="unidentified"),event("task_started"),
                item("function_call_output",call_id="s",output="wrong turn"))
        self.assertEqual(d["runs"][0]["steps"][0]["status"],"No result")
        self.assertTrue(all(r["steps"][-1]["kind"]=="orphan" for r in d["runs"]))

    def test_public_summaries_only(self):
        d=parse(item("reasoning",encrypted_content="private",content="private"),
                item("reasoning",summary=[{"type":"text","text":"private"},{"type":"summary_text","text":"public note"}]),
                item("function_call",name="apply_patch",call_id="edit",arguments="private"))
        run=d["runs"][0]
        self.assertEqual(len(run["steps"]),2)
        self.assertEqual(run["steps"][0]["source"]["ptr"],"/payload/summary/1/text")
        self.assertEqual(run["steps"][1]["noteIndex"],0)
        self.assertNotIn("private",json.dumps(run))

    def test_cli_pairing_timing_and_retest_identity(self):
        def cmd(name,code):
            return {"type":"item.completed","item":{"type":"command_execution","id":name,"exit_code":code,
                    "aggregated_output":"output","command":"pytest "+name}}
        a=cmd("a",1)
        a["timestamp"]="2026-12-29T17:00:01.250Z"
        d=parse({"type":"turn.started"},dict(a,type="item.started",timestamp="2026-12-29T17:00:00Z"),
                a,cmd("b",0),cmd("a",0),{"type":"turn.completed","usage":{"input_tokens":100}})
        run=d["runs"][0]
        self.assertEqual(run["tools"],3)
        self.assertEqual(run["retests"],[dict(first=0,edit=None,retry=2)])
        self.assertEqual(run["steps"][0]["durationMs"],1250)
        self.assertEqual(d["memory"]["samples"],[])

    def test_compaction_boundaries_and_missing_usage(self):
        d=parse(event("task_started"),{"type":"turn_context","payload":{"model_context_window":4096}},
                item("function_call",name="exec_command",call_id="id"),reading("a",3300,2400),
                item("function_call_output",call_id="id",output="ok"),
                {"type":"compacted","payload":{"summary":"private summary","replacement_history":[{"text":"private"}]}},
                item("message",role="assistant",content="ok"),reading("b",1600),
                reading("c",900,950))
        m=d["memory"];a,b,c=m["samples"]
        self.assertEqual((a["uncached"],a["cacheWrites"],b["window"]["value"]),(900,45,4096))
        self.assertFalse(b["valid"]);self.assertIsNone(b["uncached"]);self.assertTrue(c["invalid"])
        self.assertNotIn("nextRequest",d["runs"][0]["steps"][0])
        self.assertNotIn("private",json.dumps(m))
        mark=m["markers"][0]
        self.assertEqual((mark["before"],mark["after"],mark["replacements"]),(0,1,1))
        self.assertEqual(mark["ptr"],"/payload/summary")
        self.assertEqual(d["measures"][0]["cached"],2400)
        self.assertNotIn("request",d["runs"][0]["steps"][1])

    def test_duplicate_usage_markers_and_observed_window(self):
        v={"input_tokens":3000,"cached_input_tokens":0}
        e=event("token_count",info={"last_token_usage":v,"total_token_usage":v,"model_context_window":8192})
        d=parse(event("task_started"),item("message",role="assistant",content="test"),e,e,
                event("context_compacted"))
        self.assertEqual(len(d["memory"]["samples"]),1)
        self.assertEqual(d["memory"]["samples"][0]["window"]["value"],8192)
        self.assertEqual(d["memory"]["samples"][0]["uncached"],3000)
        self.assertIsNone(d["memory"]["markers"][0]["after"])

    def test_rescan_recovers_missing_result_privately(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"rollout.jsonl"
            def append(obj):
                with p.open("a") as f:
                    f.write(json.dumps(obj)+"\n")
            cat=Catalog(tmp)
            append(event("task_started"));append(event("user_message",message="secret-input"))
            append(item("function_call",name="exec_command",arguments="secret-cmd",call_id="id"))
            a=state(cat,False)
            self.assertEqual(a["sessions"][0]["runs"][0]["steps"][-1]["status"],"No result")
            append(item("function_call_output",call_id="id",output="secret-result"))
            b=state(cat,False)
            self.assertEqual(b["sessions"][0]["runs"][0]["steps"][-1]["status"],"Returned")
            self.assertNotIn("secret-",json.dumps(b))
            self.assertNotEqual(a["version"],b["version"])

    def test_example_export_and_corrective_sequence(self):
        cat=Catalog(demo=True)
        s=cat.snapshot()["sessions"][0]
        self.assertEqual(s["runs"][0]["retests"],[dict(first=3,edit=5,retry=7)])
        self.assertEqual(len(s["memory"]["samples"]),4)
        self.assertEqual(s["usage"]["input"],sum(m["input"] for m in s["measures"]))
        self.assertEqual(s["usage"]["cached"],sum(m["cached"] for m in s["measures"]))
        with tempfile.TemporaryDirectory() as tmp:
            dest=Path(tmp)/"example.html"
            export_demo(cat,dest)
            html=dest.read_text()
            self.assertIn("const explorer =",html)
            self.assertNotIn('src="/',html)
            self.assertNotIn('href="/',html)
            self.assertIn("SYNTHETIC EXAMPLE",html)
