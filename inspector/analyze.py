"""Parse visible evidence separately from provider-reported usage."""
import json
import math
import re
from collections import defaultdict

from .prompt_compare import build as build_comparison
from .run_trace import build as build_runs
from .memory import study

CATEGORIES = {
    "base": "Base instructions", "tools": "Tool schemas", "history": "Conversation history",
    "results": "Tool results", "agents": "AGENTS.md", "skills": "Skills metadata",
    "skill": "Skill content", "env": "Environment", "prompt": "User prompt",
}
METRICS = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens")
SHORT = ("input", "cached", "output", "reasoning")


def count(text):
    """Transparent offline heuristic, not a model tokenizer."""
    ascii_n = len(text.encode("ascii", "ignore"))
    return math.ceil(ascii_n / 4 + len(text) - ascii_n)


def flatten(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "\n".join(x if isinstance(x, str) else str(x.get("text", ""))
                         for x in value if isinstance(x, (str, dict))).strip()
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def numbers(data):
    out = {}
    for name, key in zip(SHORT, METRICS):
        n = data.get(key)
        if name == "cached" and n is None:
            n = data.get("cached_tokens")
        if name == "cached" and n is None and isinstance(data.get("input_tokens_details"), dict):
            n = data["input_tokens_details"].get("cached_tokens")
        if name == "reasoning" and n is None and isinstance(data.get("output_tokens_details"), dict):
            n = data["output_tokens_details"].get("reasoning_tokens")
        out[name] = n if type(n) is int and n >= 0 else None
    return out


def summarize(readings):
    if not readings:
        return {**numbers({}), "uncached": None, "total": None}
    def add(k):
        values = [v[k] for v in readings]
        return None if None in values else sum(values)
    result = {k: add(k) for k in SHORT}
    i, c, o = (result[k] for k in ("input", "cached", "output"))
    result["total"] = i + o if i is not None and o is not None else None
    result["uncached"] = i - c if i is not None and c is not None and i >= c else None
    return result


def classify(text, role="user"):
    low = text.lstrip().lower()
    if low.startswith(("# agents.md instructions", "<instructions>", "<agents_md")):
        return "agents"
    if low.startswith(("<skills_instructions", "## skills", "# skills", "<available_skills")):
        return "skills"
    if low.startswith(("<environment_context", "<permissions instructions", "<environment_details")):
        return "env"
    if low.startswith(("<skill>", "<skill ", "<skill_content")):
        return "skill"
    return "base" if role in ("system", "developer") else "prompt"


def analyze(rows, mode):
    """Rows are (parsed object, immutable source reference) pairs, in file order."""
    pieces, timeline, prompts, calls, measures, warnings = [], [], [], [], [], []
    cli_totals, snapshots, last_only = [], [], []
    requests, by_turn, threads = {}, {}, []
    agent = False
    seen_meta = False
    def user_item(payload):
        it = payload.get("item") or {}
        return payload.get("type")=="item_completed" and isinstance(it,dict) and it.get("type") in ("UserMessage", "user_message", "userMessage")
    has_item = any(user_item(r["payload"]) for r,_ in rows if isinstance(r.get("payload"),dict))
    turn, model, origin, status = 0, "", "", ""
    explicit_turn = any(r.get("type") == "turn.started" or
                        (isinstance(r.get("payload"), dict) and r["payload"].get("type") == "task_started")
                        for r, _ in rows)
    captured_input = any(r.get("type") == "capture.start" for r, _ in rows)
    tool_kinds = {}
    user_events = any(r.get("type")=="event_msg" and (r.get("payload") or {}).get("type")=="user_message"
                      for r, _ in rows if isinstance(r.get("payload"), dict))
    def piece(cat, value, ptr, label):
        text = flatten(value)
        if not text or cat not in CATEGORIES:
            return
        part = dict(key=cat, size=count(text), ref=ref, ptr=ptr, label=label)
        pieces.append(part)
        if cat == "prompt":
            prompts.append(dict(**part, text=text))
    def measure(v, ptr, name):
        return dict(**numbers(v), ref=ref, ptr=ptr, label=name, turn=turn or 1)

    for r, ref in rows:
        top = r.get("type", "")
        p = r.get("payload") if isinstance(r.get("payload"), dict) else {}
        typ = p.get("type", "") if p else ""
        item = r.get("item") if isinstance(r.get("item"), dict) else {}
        label = str(typ or item.get("type") or top or "JSON")
        if top in ("turn.started", "lab.start") or typ=="task_started" or (top=="capture.start" and not explicit_turn):
            turn += 1
            status = "In progress"
        if top in ("lab.start", "capture.start"):
            piece("prompt", r.get("prompt"), "/prompt", "Task input")
        elif top=="lab.action":
            label = str(r.get("action", label))
            piece(r.get("category"), r.get("text"), "/text", label)
            calls.append(ref)
        elif top=="lab.end":
            status = "Local replay complete"
        elif top=="session_meta":
            if seen_meta:
                timeline.append(dict(label="Inherited session_meta", ref=ref, time=str(r.get("timestamp") or ""), turn=turn or 1))
                continue
            seen_meta = True
            source = p.get("source")
            agent = isinstance(source,dict) and "subagent" in source
            origin = str(p.get("originator") or (source if isinstance(source, str) else "Codex"))
            model = str(p.get("model") or "")
            base = p.get("base_instructions")
            is_dict = isinstance(base, dict)
            piece("base", base.get("text") if is_dict else base,
                  "/payload/base_instructions" + ("/text" if is_dict else ""), "Base instructions")
            for k in ("dynamic_tools", "tools"):
                if p.get(k):
                    piece("tools", json.dumps(p[k], ensure_ascii=False, separators=(",", ":")),
                          "/payload/"+k, "Recorded tool schemas")
                    break
        elif top=="turn_context":
            model = str(p.get("model") or model)
        elif top=="token_usage_record":
            model = str(p.get("model") or model)
            usage = p.get("usage")
            key = p.get("response_id") or str(ref)
            if isinstance(usage,dict) and type(usage.get("input_tokens")) is int:
                requests[key] = measure(usage,"/payload/usage","Single request")
            if isinstance(p.get("turn_token_usage"),dict):
                by_turn[p.get("turn_id") or turn] = measure(p["turn_token_usage"],"/payload/turn_token_usage","Turn total")
            if isinstance(p.get("thread_token_usage"),dict) and type(p["thread_token_usage"].get("input_tokens")) is int:
                threads.append(measure(p["thread_token_usage"],"/payload/thread_token_usage","Session total"))
        elif top=="event_msg":
            if user_item(p):
                label = "UserMessage"
                piece("prompt",p["item"].get("content"),"/payload/item/content","Original user input")
            elif typ=="user_message" and not has_item:
                piece("prompt", p.get("message"), "/payload/message", "Original user input")
            elif typ=="token_count":
                info = p.get("info") or {}
                if isinstance(info, dict):
                    total, last = info.get("total_token_usage"), info.get("last_token_usage")
                    if isinstance(total, dict) and total.get("input_tokens") is not None:
                        m = measure(total, "/payload/info/total_token_usage", "Cumulative snapshot")
                        duplicate = snapshots and all(snapshots[-1][k]==m[k] for k in SHORT)
                        if not duplicate:
                            snapshots.append(m)
                            if isinstance(last, dict) and last.get("input_tokens") is not None:
                                measures.append(measure(last, "/payload/info/last_token_usage", "Single request"))
                    elif isinstance(last, dict) and last.get("input_tokens") is not None:
                        last_only.append(measure(last, "/payload/info/last_token_usage", "Single request"))
            elif typ=="context_compacted":
                warnings.append("Context was compacted. Visible text includes pre-compaction records.")
            elif typ in ("task_complete","turn_complete"):
                status = "Complete"
            elif typ in ("turn_aborted","error"):
                status = "Interrupted"
        elif top=="response_item":
            if typ=="message":
                role = p.get("role")
                label = "message · " + str(role)
                content = p.get("content")
                for i, node in enumerate(content if isinstance(content, list) else [content]):
                    text = node.get("text") if isinstance(node, dict) else node
                    if not isinstance(text,str):
                        continue
                    ptr = "/payload/content"
                    if isinstance(content, list):
                        ptr += f"/{i}"
                    if isinstance(node, dict):
                        ptr += "/text"
                    cat = "history" if role=="assistant" else classify(text,role)
                    if cat=="prompt" and (user_events or has_item or captured_input):
                        continue
                    if cat=="prompt" and agent:
                        piece("history",text,ptr,"Subagent context")
                        continue
                    piece(cat, text, ptr, label)
            elif typ=="additional_tools" and p.get("tools"):
                piece("tools", json.dumps(p["tools"], ensure_ascii=False, separators=(",", ":")),
                      "/payload/tools", "Additional tool schemas")
            elif typ in ("function_call", "custom_tool_call", "local_shell_call", "web_search_call"):
                calls.append(ref)
                key = next((k for k in ("arguments","input","action") if k in p), "arguments")
                args = flatten(p.get(key))
                tool_kinds[p.get("call_id")] = "SKILL.md" in args
                piece("history", args, "/payload/"+key, "Tool call")
            elif typ in ("function_call_output", "custom_tool_call_output", "tool_result"):
                output = flatten(p.get("output"))
                skill = tool_kinds.get(p.get("call_id")) and ("name:" in output or "<skill>" in output)
                piece("skill" if skill else "results", output, "/payload/output", "Tool result")
        elif top=="item.completed":
            kind = item.get("type")
            if kind=="agent_message":
                piece("history", item.get("text"), "/item/text", "Model message")
            elif kind in ("command_execution", "mcp_tool_call", "file_change", "web_search"):
                calls.append(ref)
                for k in ("command", "arguments", "changes", "query"):
                    if k in item:
                        piece("history", item[k] if k!="changes" else json.dumps(item[k],ensure_ascii=False),
                              "/item/"+k, "Tool call")
                for k in ("aggregated_output","result"):
                    piece("results", item.get(k), "/item/"+k, "Tool result")
        elif top=="turn.completed":
            if isinstance(r.get("usage"), dict):
                m = measure(r["usage"], "/usage", "Turn total")
                cli_totals.append(m)
                measures.append(m)
            status = "Complete"
        elif top in ("turn.failed","error"):
            status = "Failed"
        elif top=="compacted" or typ in ("context_compacted", "compaction"):
            warnings.append("Context was compacted. Visible text includes pre-compaction records.")
        timeline.append(dict(label=label, ref=ref, time=str(r.get("timestamp") or ""), turn=turn or 1))

    if requests:
        measures = list(requests.values())
    if threads:
        basis = [threads[-1]]
    elif snapshots:
        basis = [snapshots[-1]]
        if not measures:
            measures = snapshots
    elif requests:
        basis = measures
        warnings.append("No cumulative snapshot; summed identifiable requests.")
    elif cli_totals:
        basis = cli_totals
    elif last_only:
        # No total, no reliable de-duplication across rate-limit events.
        basis = []
        measures = last_only
        warnings.append("Only individual usage records are available; session totals cannot be verified.")
    else:
        basis = []
    buckets = defaultdict(list)
    for v in pieces:
        if v["key"]=="prompt" and prompts and v["ref"]!=prompts[-1]["ref"]:
            v = dict(v, key="history")
        buckets[v["key"]].append(v)
    categories = [dict(key=k, label=name, size=sum(x["size"] for x in buckets[k]) if buckets[k] else None,
                       parts=buckets[k]) for k, name in CATEGORIES.items() if k in ("tools","base","history","results","agents","skills","prompt") or buckets[k]]
    comparison = build_comparison(rows, measures, classify, count)
    return dict(mode=mode, origin=origin, agent=agent, turns=list(by_turn.values()), model=model, status=status, usage=summarize(basis),
                basis=basis, measures=measures, timeline=timeline, prompts=prompts, categories=categories,
                promptComparison=comparison, runs=build_runs(rows, comparison, timeline), memory=study(rows, comparison),
                estimate=sum(v["size"] for v in pieces), calls=len(calls), warnings=list(dict.fromkeys(warnings)))
