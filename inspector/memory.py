"""Usage observations, not a model of server KV state or live context contents."""
from bisect import bisect_left


def observed(value):
    return value if type(value) is int and value >= 0 else None


def study(rows, comparison):
    requests = [(r, turn["turn"], j) for turn in comparison["turns"]
                for j, r in enumerate(turn["requests"], 1)]
    requests.sort(key=lambda it: it[0]["index"])
    positions = [r["index"] for r, _, _ in requests]
    by_index = {n: j for j, n in enumerate(positions)}
    samples, markers = [], []
    window, model = None, None
    for i, (row, ref) in enumerate(rows):
        top = row.get("type")
        p = row.get("payload") if isinstance(row.get("payload"), dict) else {}
        typ = p.get("type")
        if top in ("session_meta", "turn_context", "token_usage_record") or typ == "token_count":
            if isinstance(p.get("model"), str) and p["model"] != model:
                if model is not None:
                    window = None
                model = p["model"]
            info = p.get("info") if isinstance(p.get("info"), dict) else {}
            for source, prefix in [(p, "/payload/"), (info, "/payload/info/")]:
                size = observed(source.get("model_context_window"))
                if size:
                    window = dict(value=size, ref=ref, ptr=prefix+"model_context_window")
        if top == "compacted" or typ in ("context_compacted", "compaction"):
            j = bisect_left(positions, i)
            prior = j-1 if j else None
            after = next((k for k in range(j, len(requests)) if requests[k][0]["inferredOutput"]
                          and requests[k][0]["cutoff"] > i), None)
            history = p.get("replacement_history")
            summary = next((key for key in ("summary", "message") if isinstance(p.get(key), str)
                            and p.get(key).strip()), None)
            markers.append(dict(index=i, ref=ref, ptr="/payload/"+summary if summary else "/type",
                                before=prior, after=after, summaryField=summary,
                                replacements=len(history) if isinstance(history, list) else None,
                                opaque=bool(p.get("encrypted_content"))))
        if i not in by_index:
            continue
        r, turn, ordinal = requests[by_index[i]]
        usage = r["usage"]
        total, cached = usage.get("input"), usage.get("cached")
        valid = cached is not None and total is not None and 0 <= cached <= total
        source = p.get("usage") if top == "token_usage_record" else info.get("last_token_usage") if typ == "token_count" else None
        details = source.get("input_tokens_details") if isinstance(source, dict) else None
        writes = observed(details.get("cache_write_tokens")) if isinstance(details, dict) else None
        samples.append(dict(turn=turn, number=ordinal, window=window, cacheWrites=writes,
                            uncached=total-cached if valid else None,
                            valid=valid, invalid=cached is not None and not valid))
    return dict(samples=samples, markers=markers)
