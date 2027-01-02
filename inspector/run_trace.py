"""Build a run timeline from logged evidence. Keep all text in the source log."""
from bisect import bisect_right
from datetime import datetime
import json
import re

CALLS = {"function_call", "custom_tool_call", "local_shell_call", "web_search_call",
         "computer_call", "image_generation_call"}
RESULTS = {"function_call_output", "custom_tool_call_output", "tool_result",
           "local_shell_call_output", "computer_call_output"}
CLI_TOOLS = {"command_execution": "Run command", "mcp_tool_call": "Call MCP tool",
             "file_change": "Change files", "web_search": "Search the web",
             "collab_tool_call": "Coordinate agents", "dynamic_tool_call": "Call tool"}
NAMES = {"exec_command": "Run command", "shell": "Run command", "shell_command": "Run command",
         "apply_patch": "Apply patch", "update_plan": "Update plan", "write_stdin": "Read process output",
         "view_image": "View image", "spawn_agent": "Start subagent", "wait_agent": "Wait for subagent",
         "send_input": "Send agent input", "web_search_call": "Search the web", "local_shell_call": "Run command",
         "computer_call": "Use computer", "image_generation_call": "Generate image"}


def part(ref, ptr):
    return {"ref": ref, "ptr": ptr}


def millis(value):
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.tzinfo:
            return round(stamp.timestamp() * 1000)
    except (ValueError, OverflowError, OSError):
        pass
    return None


def classify_tool(name, value):
    # Give a useful, finite action vocabulary even with private content hidden.
    title = NAMES.get(name, CLI_TOOLS.get(name, "Call tool"))
    if title != "Run command":
        return title
    if isinstance(value, str) and value.startswith("{") and len(value) < 65536:
        try:
            value = json.loads(value)
        except (ValueError, RecursionError):
            pass
    if isinstance(value, dict):
        value = value.get("cmd", value.get("command"))
    if isinstance(value, list):
        value = " ".join(x for x in value if isinstance(x, str))
    if not isinstance(value, str):
        return title
    cmd = value.strip()[:1024]
    if re.match(r"^(?:(?:python[\d.]*|uv run python) (?:-B )?(?:-m (?:pytest|unittest)\b|\S+ --self-test\b)|(?:pytest|go test|cargo test|npm test|vitest)\b)", cmd):
        return "Run tests"
    for pattern, action in [
        (r"^(?:cat|head|tail|sed -n|less)\s", "Read file"),
        (r"^(?:rg|grep|find|git grep)\s", "Search files"),
        (r"^(?:ls|pwd|tree)\b", "Inspect directory"),
        (r"^git (?:diff|status|show)\b", "Review changes"),
        (r"^(?:npm run build|cargo build|make)\b", "Build project"),
    ]:
        if re.search(pattern, cmd):
            return action
    return title


def outcome(p):
    value = p.get("output")
    data = value if isinstance(value, dict) else {}
    code = p.get("exit_code", data.get("exit_code"))
    if type(code) is not int and isinstance(value, str):
        match = re.search(r"(?m)^(?:Process exited with code |Exit code: )(-?\d{1,8})\s*$", value[:1024])
        code = int(match[1]) if match else None
    status = str(p.get("status") or data.get("status") or "").lower()
    if status in ("failed", "error", "declined", "cancelled", "canceled") or p.get("success") is False or p.get("error") or data.get("isError") is True:
        return "Failed"
    if type(code) is int:
        return "Failed" if code else "Passed"
    if status in ("completed", "success", "succeeded") or p.get("success") is True:
        return "Completed"
    return "Returned"


def retests(steps, rows):
    """Compare exact recorded command fields privately. Do not assign a quality score."""
    previous, outcomes = {}, []
    for pos, step in enumerate(steps):
        if step["title"] != "Run tests" or step["status"] not in ("Passed", "Failed"):
            continue
        record = rows[step["index"]][0]
        obj = record.get("item") or record.get("payload") or {}
        value = obj.get("command", obj.get("arguments", obj.get("action")))
        if not value:
            continue
        key = json.dumps(value, sort_keys=True)
        if key in previous:
            earlier = previous[key]
            end = steps[earlier]["resultIndex"]
            if end < step["index"]:
                edit = next((i for i in range(earlier+1, pos) if steps[i]["title"] in
                             ("Apply patch", "Change files") and steps[i]["index"] > end
                             and steps[i].get("resultIndex", step["index"]) < step["index"]
                             and steps[i]["status"] != "Failed"), None)
                outcomes.append(dict(first=earlier, edit=edit, retry=pos))
        if step["status"] == "Failed":
            previous[key] = pos
        else:
            previous.pop(key, None)
    return outcomes


def build(rows, comparison, timeline):
    """Match results by ID in one turn. Never infer the pair from proximity."""
    turns = {t["turn"]: t for t in comparison["turns"]}
    inputs = {x["index"]: x for t in turns.values() for pair in t["pairs"]
              for x in [pair["raw"] or pair["model"]] if x}
    runs, pending, cli, notes = {}, {}, {}, {}
    # Some rollouts duplicate assistant messages as events and response items.
    native = {timeline[i]["turn"] for i, (entry, _) in enumerate(rows)
              if entry.get("type") == "response_item" and isinstance(entry.get("payload"), dict)
              and entry["payload"].get("role") == "assistant"}
    for i, (row, ref) in enumerate(rows):
        number = timeline[i]["turn"]
        run = runs.setdefault(number, dict(turn=number, steps=[], status="Open log", start=None,
                                          end=None, explicit=False))
        steps = run["steps"]
        top = row.get("type")
        p = row.get("payload") if isinstance(row.get("payload"), dict) else {}
        typ = p.get("type")
        when = millis(row.get("timestamp"))
        if when is not None:
            if run["start"] is None:
                run["start"] = when
            run["end"] = when

        def add(kind, title, ptr, status="Recorded"):
            step = dict(kind=kind, title=title, status=status, index=i, at=when, source=part(ref, ptr))
            steps.append(step)
            return step

        def finish(step, obj, ptr):
            step.update(result=part(ref, ptr), resultIndex=i, status=outcome(obj))
            if when is not None and step["at"] is not None and when >= step["at"] and i != step["index"]:
                step["durationMs"] = when - step["at"]

        def tool(title, ptr):
            step = add("tool", title, ptr, "No result")
            if number in notes:
                step["noteIndex"] = notes[number]
            return step

        if top in ("turn.started", "lab.start") or typ == "task_started":
            run.update(explicit=True, status="In progress", start=when)
        if i in inputs:
            add("input", "User prompt", inputs[i]["ptr"])
            notes.pop(number, None)
        elif top == "lab.action":
            step = tool(str(row.get("action")) if row.get("action") in
                        ("Read AGENTS.md", "Read SKILL.md", "Read main.py", "Modify main.py", "Skill metadata")
                        else classify_tool("exec_command", row.get("action")), "/action")
            finish(step, row, "/text")
        elif top == "response_item" and typ in CALLS:
            key = next((k for k in ("arguments", "input", "action") if k in p), None)
            title = classify_tool(str(p.get("name") or typ), p.get(key))
            step = tool(title, "/payload/" + key if key else "/payload")
            ident = p.get("call_id") or p.get("id")
            if isinstance(ident, str) and ident:
                slot = (number, ident)
                pending[slot] = step if slot not in pending else None
            if typ in ("web_search_call", "image_generation_call") and p.get("status") in ("completed", "failed"):
                finish(step, p, "/payload/status")
        elif top == "response_item" and typ in RESULTS:
            ident = p.get("call_id")
            step = pending.pop((number, ident), None) if isinstance(ident, str) and ident else None
            ptr = "/payload/output" if "output" in p else "/payload"
            if step is None:
                add("orphan", "Unmatched result", ptr, "Unpaired")
            else:
                finish(step, p, ptr)
        elif top == "response_item" and typ == "reasoning":
            # Only the user-facing summary_text field is eligible. Never read a private reasoning body.
            summary = p.get("summary")
            if isinstance(summary, list):
                for pos, entry in enumerate(summary):
                    if isinstance(entry, dict) and entry.get("type") == "summary_text" and isinstance(entry.get("text"), str) and entry["text"].strip():
                        notes[number] = len(steps)
                        add("summary", "Reasoning summary", f"/payload/summary/{pos}/text")
        elif top == "response_item" and typ == "message" and p.get("role") == "assistant" and p.get("channel") not in ("analysis", "private"):
            final = p.get("phase") == "final_answer"
            notes[number] = len(steps)
            add("answer" if final else "note", "Final answer" if final else "Agent message", "/payload/content")
        elif top == "event_msg" and typ == "agent_message" and number not in native and p.get("message"):
            notes[number] = len(steps)
            add("note", "Agent message", "/payload/message")
        elif top == "event_msg" and typ == "item_completed" and number not in native and isinstance(p.get("item"), dict) and p["item"].get("type") in ("AgentMessage", "agent_message", "agentMessage"):
            notes[number] = len(steps)
            key = "text" if "text" in p["item"] else "content"
            add("note", "Agent message", "/payload/item/" + key)
        elif top in ("item.started", "item.completed") and isinstance(row.get("item"), dict):
            obj = row["item"]
            kind = obj.get("type")
            if kind == "agent_message" and top == "item.completed":
                notes[number] = len(steps)
                add("note", "Agent message", "/item/text")
            elif kind in CLI_TOOLS:
                ident = obj.get("id")
                slot = (number, ident) if isinstance(ident, str) and ident else None
                step = cli.pop(slot, None) if slot and top == "item.completed" else None
                if step is None:
                    key = next((k for k in ("command", "arguments", "changes", "query", "prompt") if k in obj), None)
                    step = tool(classify_tool(kind, obj.get(key)), "/item/" + key if key else "/item")
                if top == "item.started":
                    if slot:
                        cli[slot] = step
                else:
                    key = next((k for k in ("aggregated_output", "result", "error", "changes", "status") if obj.get(k) is not None), None)
                    finish(step, obj, "/item/" + key if key else "/item")
        elif top == "compacted" or typ in ("context_compacted", "compaction"):
            summary = next((k for k in ("summary", "message") if isinstance(p.get(k), str) and p[k].strip()), None)
            add("context", "Context compacted", "/payload/"+summary if summary else "/payload/type" if typ else "/type")
            notes.pop(number, None)
        elif top in ("turn.failed", "error") or typ in ("error", "turn_aborted"):
            add("error", "Run interrupted", "/error" if "error" in row else "/payload" if p else "/", "Failed")
            run["status"] = "Interrupted"
        if top in ("lab.end", "turn.completed") or typ in ("task_complete", "turn_complete"):
            run["status"] = "Complete"
            if steps and steps[-1]["kind"] == "note" and top == "turn.completed":
                steps[-1].update(kind="answer", title="Final message")
        if top == "lab.end":
            add("answer", "Replay complete", "/status", "Completed")

    for number, run in runs.items():
        requests = turns.get(number, {}).get("requests", [])
        intervals = [(j, r) for j, r in enumerate(requests) if r.get("inferredOutput")]
        cutoffs = [r["cutoff"] for _, r in intervals]
        k = 0
        for step in run["steps"]:
            while k < len(intervals) and intervals[k][1]["index"] < step["index"]:
                k += 1
            if k < len(intervals) and step["kind"] in ("tool", "note", "summary", "answer"):
                j, request = intervals[k]
                if request["cutoff"] <= step["index"] < request["index"]:
                    step["request"] = j
            if "resultIndex" in step:
                n = bisect_right(cutoffs, step["resultIndex"])
                if n < len(intervals):
                    j, request = intervals[n]
                    if not any(step["resultIndex"] < x < request["cutoff"] for x in comparison["compactions"]):
                        step["nextRequest"] = j
        run["retests"] = retests(run["steps"], rows)
        run["requestCount"] = len(requests)
        run["tools"] = sum(step["kind"] == "tool" for step in run["steps"])
        run["failures"] = sum(step["status"] == "Failed" for step in run["steps"])
    return list(runs.values())
