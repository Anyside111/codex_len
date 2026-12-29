"""Parse visible evidence separately from provider-reported usage."""
import json
import math
import re
from collections import defaultdict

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
        if top in ("turn.started", "lab.start", "capture.start") or typ=="task_started":
            turn += 1
            status = "进行中"
        if top in ("lab.start", "capture.start"):
            piece("prompt", r.get("prompt"), "/prompt", "任务输入")
        elif top=="lab.action":
            label = str(r.get("action", label))
            piece(r.get("category"), r.get("text"), "/text", label)
            calls.append(ref)
        elif top=="lab.end":
            status = "本地完成"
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
                  "/payload/base_instructions" + ("/text" if is_dict else ""), "基础指令")
            for k in ("dynamic_tools", "tools"):
                if p.get(k):
                    piece("tools", json.dumps(p[k], ensure_ascii=False, separators=(",", ":")),
                          "/payload/"+k, "已记录工具定义")
                    break
        elif top=="turn_context":
            model = str(p.get("model") or model)
        elif top=="token_usage_record":
            model = str(p.get("model") or model)
            usage = p.get("usage")
            key = p.get("response_id") or str(ref)
            if isinstance(usage,dict) and type(usage.get("input_tokens")) is int:
                requests[key] = measure(usage,"/payload/usage","单次请求")
            if isinstance(p.get("turn_token_usage"),dict):
                by_turn[p.get("turn_id") or turn] = measure(p["turn_token_usage"],"/payload/turn_token_usage","整轮用量")
            if isinstance(p.get("thread_token_usage"),dict) and type(p["thread_token_usage"].get("input_tokens")) is int:
                threads.append(measure(p["thread_token_usage"],"/payload/thread_token_usage","会话累计"))
        elif top=="event_msg":
            if user_item(p):
                label = "UserMessage"
                piece("prompt",p["item"].get("content"),"/payload/item/content","用户原文")
            elif typ=="user_message" and not has_item:
                piece("prompt", p.get("message"), "/payload/message", "用户原文")
            elif typ=="token_count":
                info = p.get("info") or {}
                if isinstance(info, dict):
                    total, last = info.get("total_token_usage"), info.get("last_token_usage")
                    if isinstance(total, dict) and total.get("input_tokens") is not None:
                        m = measure(total, "/payload/info/total_token_usage", "累计快照")
                        duplicate = snapshots and all(snapshots[-1][k]==m[k] for k in SHORT)
                        if not duplicate:
                            snapshots.append(m)
                            if isinstance(last, dict) and last.get("input_tokens") is not None:
                                measures.append(measure(last, "/payload/info/last_token_usage", "单次请求"))
                    elif isinstance(last, dict) and last.get("input_tokens") is not None:
                        last_only.append(measure(last, "/payload/info/last_token_usage", "单次请求"))
            elif typ in ("task_complete","turn_complete"):
                status = "已完成"
            elif typ in ("turn_aborted","error"):
                status = "中断"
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
                    if cat=="prompt" and (user_events or has_item):
                        continue
                    if cat=="prompt" and agent:
                        piece("history",text,ptr,"子任务上下文")
                        continue
                    piece(cat, text, ptr, label)
            elif typ in ("function_call", "custom_tool_call", "local_shell_call", "web_search_call"):
                calls.append(ref)
                key = next((k for k in ("arguments","input","action") if k in p), "arguments")
                args = flatten(p.get(key))
                tool_kinds[p.get("call_id")] = "SKILL.md" in args
                piece("history", args, "/payload/"+key, "工具调用")
            elif typ in ("function_call_output", "custom_tool_call_output", "tool_result"):
                output = flatten(p.get("output"))
                skill = tool_kinds.get(p.get("call_id")) and ("name:" in output or "<skill>" in output)
                piece("skill" if skill else "results", output, "/payload/output", "工具返回")
        elif top=="item.completed":
            kind = item.get("type")
            if kind=="agent_message":
                piece("history", item.get("text"), "/item/text", "模型消息")
            elif kind in ("command_execution", "mcp_tool_call", "file_change", "web_search"):
                calls.append(ref)
                for k in ("command", "arguments", "changes", "query"):
                    if k in item:
                        piece("history", item[k] if k!="changes" else json.dumps(item[k],ensure_ascii=False),
                              "/item/"+k, "工具调用")
                for k in ("aggregated_output","result"):
                    piece("results", item.get(k), "/item/"+k, "工具返回")
        elif top=="turn.completed":
            if isinstance(r.get("usage"), dict):
                m = measure(r["usage"], "/usage", "整轮用量")
                cli_totals.append(m)
                measures.append(m)
            status = "已完成"
        elif top in ("turn.failed","error"):
            status = "失败"
        elif top=="compacted" or typ=="context_compacted":
            warnings.append("有上下文压缩。可见文本包含压缩前的内容。")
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
        warnings.append("缺少累计快照，按日志内可识别请求汇总。")
    elif cli_totals:
        basis = cli_totals
    elif last_only:
        # No total, no reliable de-duplication across rate-limit events.
        basis = []
        measures = last_only
        warnings.append("只有单次用量，无法确认会话累计值。")
    else:
        basis = []
    buckets = defaultdict(list)
    for v in pieces:
        if v["key"]=="prompt" and prompts and v["ref"]!=prompts[-1]["ref"]:
            v = dict(v, key="history")
        buckets[v["key"]].append(v)
    categories = [dict(key=k, label=name, size=sum(x["size"] for x in buckets[k]) if buckets[k] else None,
                       parts=buckets[k]) for k, name in CATEGORIES.items() if k in ("tools","base","history","results","agents","skills","prompt") or buckets[k]]
    return dict(mode=mode, origin=origin, agent=agent, turns=list(by_turn.values()), model=model, status=status, usage=summarize(basis),
                basis=basis, measures=measures, timeline=timeline, prompts=prompts, categories=categories,
                estimate=sum(v["size"] for v in pieces), calls=len(calls), warnings=list(dict.fromkeys(warnings)))
