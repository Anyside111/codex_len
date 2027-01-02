"""Index logged fields without copying prompt text into the public state.

A rollout is evidence, not a wire capture. The inferred request boundary is
the first recorded model-output event since the preceding usage record.
"""
from collections import defaultdict


def ref_key(ref):
    return ref["f"], ref["n"]


def text_content(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(x.get("text", "") for x in value
                       if isinstance(x, dict) and isinstance(x.get("text"), str))
    return ""


def build(rows, measures, classify, count):
    turns = defaultdict(lambda: {"raw": [], "messages": [], "start": 0, "end": 0})
    context, outputs, compactions = [], [], []
    row_index = {ref_key(ref): i for i, (_, ref) in enumerate(rows)}
    turn = 0
    seen_meta = False
    explicit_turn = any(r.get("type") == "turn.started" or
                        (isinstance(r.get("payload"), dict) and r["payload"].get("type") == "task_started")
                        for r, _ in rows)
    tool_calls = {"function_call", "custom_tool_call", "local_shell_call", "web_search_call",
                  "computer_call", "image_generation_call"}
    tool_results = {"function_call_output", "custom_tool_call_output", "tool_result",
                    "local_shell_call_output", "computer_call_output"}

    def part(ref, ptr, label, value, i):
        return dict(ref=ref, ptr=ptr, label=label, chars=len(text_content(value)),
                    size=count(text_content(value)), index=i)

    def add(ref, ptr, label, i):
        context.append(dict(ref=ref, ptr=ptr, label=label, index=i, turn=turn or 1))

    for i, (row, ref) in enumerate(rows):
        top = row.get("type")
        p = row.get("payload") if isinstance(row.get("payload"), dict) else {}
        typ = p.get("type")
        if top in ("turn.started", "lab.start") or typ == "task_started" or (top == "capture.start" and not explicit_turn):
            turn += 1
            turns[turn]["start"] = i
        t = turns[turn or 1]
        t["end"] = i + 1
        if top in ("lab.start", "capture.start") and isinstance(row.get("prompt"), str):
            x = part(ref, "/prompt", "Captured user input", row["prompt"], i)
            t["raw"].append((x, row["prompt"], "capture"))
        elif top == "session_meta" and not seen_meta:
            seen_meta = True
            if p.get("base_instructions"):
                add(ref, "/payload/base_instructions", "Base instructions", i)
            for key in ("dynamic_tools", "tools"):
                if p.get(key):
                    add(ref, "/payload/" + key, "Tool schemas", i)
        elif top == "compacted" or typ in ("context_compacted", "compaction"):
            compactions.append(i)
        elif top == "event_msg":
            item = p.get("item") if isinstance(p.get("item"), dict) else {}
            if typ == "item_completed" and item.get("type") in ("UserMessage", "user_message", "userMessage"):
                value = item.get("content")
                x = part(ref, "/payload/item/content", "UserMessage content", value, i)
                t["raw"].append((x, text_content(value), "modern"))
            elif typ == "user_message" and "message" in p:
                x = part(ref, "/payload/message", "User message", p["message"], i)
                t["raw"].append((x, text_content(p["message"]), "legacy"))
            elif typ == "item_completed" and item.get("type") in ("AgentMessage", "Reasoning"):
                outputs.append(i)
        elif top == "response_item":
            role = p.get("role")
            if typ == "additional_tools" and "tools" in p:
                add(ref, "/payload/tools", "Additional tool schemas", i)
            elif typ == "message":
                value = p.get("content")
                name = text_content(value)
                if role == "user":
                    x = part(ref, "/payload", "Recorded user-role message", value, i)
                    t["messages"].append((x, name, classify(name, role)))
                    add(ref, "/payload", "User-role message (unclassified)", i)
                elif role in ("system", "developer"):
                    kind = classify(name, role)
                    label = {"agents": "AGENTS.md", "skills": "Skills metadata",
                             "env": "Environment", "skill": "Skill content"}.get(kind, role.title() + " message")
                    add(ref, "/payload", label, i)
                elif role == "assistant":
                    outputs.append(i)
                    add(ref, "/payload", "Assistant history", i)
            elif typ in tool_calls:
                outputs.append(i)
                add(ref, "/payload", "Tool call history", i)
            elif typ in tool_results:
                add(ref, "/payload", "Tool result", i)
            elif typ == "reasoning":
                outputs.append(i)  # Boundary marker only; do not extract reasoning.
            elif typ == "configuration_update":
                add(ref, "/payload", "Configuration update (runtime metadata)", i)
        elif top == "turn_context":
            add(ref, "/payload", "Turn settings (runtime metadata)", i)
        elif top == "lab.action":
            add(ref, "/text", "Local replay: " + str(row.get("category", "action")), i)

    user_labels = {}
    comparisons = []
    for num, t in sorted(turns.items()):
        raw = t["raw"]
        if any(kind == "modern" for _, _, kind in raw):
            modern_texts = {text for _, text, kind in raw if kind == "modern"}
            raw = [x for x in raw if x[2] != "legacy" or x[1] not in modern_texts]
        used = set()
        pairs = []
        for source, text, _ in raw:
            # Both log orders occur. Match exact text nearest to the original
            # event; never silently pair injected user-role context as input.
            possible = [(m, content, kind) for m, content, kind in t["messages"]
                        if m["index"] not in used and text and content == text]
            match = min(possible, key=lambda x: abs(x[0]["index"] - source["index"]), default=None)
            status = "Text matches" if match else "Model message not matched"
            if not match:
                # A directly adjacent non-injected record is a candidate,
                # not proof of an exact association or a server-side payload.
                possible = [(m, content, kind) for m, content, kind in t["messages"]
                            if m["index"] not in used and kind == "prompt"
                            and abs(m["index"] - source["index"]) == 1]
                match = possible[0] if len(possible) == 1 else None
                if match:
                    status = "Adjacent candidate; text differs"
            model = match[0] if match else None
            if model:
                used.add(model["index"])
                user_labels[model["index"]] = "Recorded user message" if status == "Text matches" else "User-role candidate"
            pairs.append(dict(raw=source, model=model, status=status))
        for m, _, kind in t["messages"]:
            if m["index"] in used:
                continue
            label = {"agents": "AGENTS.md", "skills": "Skills metadata", "env": "Environment",
                     "skill": "Skill content"}.get(kind)
            if label:
                user_labels[m["index"]] = label + " (user-role context)"
            elif not raw:
                pairs.append(dict(raw=None, model=m, status="No independent user input recorded"))
        first = next((i for i in outputs if t["start"] <= i < t["end"]), None)
        cutoff = first if first is not None else t["end"]
        comparisons.append(dict(turn=num, pairs=pairs, cutoff=cutoff,
                                boundary="First recorded model output" if first is not None else "No model-output boundary recorded",
                                requests=[]))

    for entry in context:
        if entry["index"] in user_labels:
            entry["label"] = user_labels[entry["index"]]

    # Only single-request measurements are eligible. A turn total cannot
    # identify the model request that produced it.
    previous = -1
    by_turn = {t["turn"]: t for t in comparisons}
    singles = [(row_index[ref_key(m["ref"])], m) for m in measures
               if m.get("label") == "Single request" and ref_key(m["ref"]) in row_index]
    for i, m in sorted(singles, key=lambda x: x[0]):
        t = by_turn.get(m["turn"])
        if not t:
            continue
        start = max(previous + 1, turns[m["turn"]]["start"])
        first = next((k for k in outputs if start <= k < i), None)
        # Without an output marker, the request's exact start is unknown.
        # Show the turn's initial input evidence at most, rather than treating
        # every record before a usage event as model input.
        cutoff = first if first is not None else min(i, t["cutoff"])
        t["requests"].append(dict(ref=m["ref"], ptr=m["ptr"], index=i, cutoff=cutoff, inferredOutput=first is not None,
                                  boundary="Inferred from first recorded model output" if first is not None
                                  else "No request boundary recorded; showing initial turn context",
                                  usage={k:m.get(k) for k in ("input", "cached", "output", "reasoning")}))
        previous = i
    return dict(turns=comparisons, context=context, compactions=compactions)


def pointer_value(value, pointer):
    """Resolve the exact RFC 6901 field, including array indices."""
    for token in pointer[1:].split("/") if pointer and pointer != "/" else ():
        key = token.replace("~1", "/").replace("~0", "~")
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


def evidence_page(context, lookup, offset=0, limit=25, byte_limit=2_000_000):
    """Page actual values, not a fabricated outbound API request."""
    import json

    records = []
    size = 0
    for entry in context[offset:offset + limit]:
        record = dict(label=entry["label"], json_pointer=entry["ptr"], source=entry["ref"])
        value = pointer_value(lookup(entry["ref"]), entry["ptr"])
        try:
            length = len(json.dumps(value, ensure_ascii=True, allow_nan=False).encode())
        except (ValueError, RecursionError):
            length = byte_limit + 1
        if length > byte_limit:
            record["value_omitted"] = "Field exceeds page size or is not valid JSON; inspect its source."
        elif size + length > byte_limit:
            break
        else:
            size += length
            record["value"] = value
        records.append(record)
    next_offset = offset + len(records)
    return dict(kind="logged_context_evidence", offset=offset, total=len(context),
                next_offset=next_offset if next_offset < len(context) else None,
                records=records)
