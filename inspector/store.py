"""Bounded, read-only catalog. UI references never contain a user-supplied file path."""
from contextlib import contextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import threading
from urllib.parse import quote

from .analyze import analyze
from .prompt_compare import evidence_page
from .lab import ROOT


def digest(b):
    return hashlib.sha256(b).hexdigest()[:20]


def safe_path(path, root):
    try:
        return path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root.resolve())
    except (OSError, RuntimeError):
        return False


@contextmanager
def opened(path):
    with path.open("rb") as f:
        if path.suffix != ".zst":
            yield f
        else:
            try:
                import zstandard
            except ImportError:
                raise RuntimeError("Compressed logs require zstandard. Install requirements.txt.") from None
            try:
                with zstandard.ZstdDecompressor().stream_reader(f, read_across_frames=True) as z:
                    with io.BufferedReader(z) as buf:
                        yield buf
            except zstandard.ZstdError as e:
                raise RuntimeError("Zstandard data is temporarily unreadable") from e


def signature(path):
    s = path.stat()
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns


class Log:
    def __init__(self, path):
        self.path = path
        # Keep links valid if the CLI compresses a rollout without changing its contents.
        self.key = digest(str(path).removesuffix(".zst").encode())
        self.sig = None
        self.offset = self.lines = self.bad = 0
        self.data = {}
        self.rows = []
        self.pending = False
        self.tail = b""

    def refresh(self):
        sig = signature(self.path)
        if sig == self.sig:
            return
        with opened(self.path) as f:
            append = (self.path.suffix != ".zst" and self.sig and sig[:2]==self.sig[:2]
                      and sig[2] > self.sig[2] and self.offset > 0)
            if append:
                f.seek(self.offset - len(self.tail))
                append = f.read(len(self.tail)) == self.tail
            if not append:
                if self.path.suffix != ".zst":
                    f.seek(0)
                self.__init__(self.path)
            self.pending = False
            while True:
                line = f.readline()
                if not line:
                    break
                if not line.endswith(b"\n"):
                    self.pending = True
                    break
                self.lines += 1
                self.offset += len(line)
                self.tail = line[-128:]
                try:
                    raw = line.rstrip(b"\r\n")
                    item = json.loads(raw)
                    if not isinstance(item, dict):
                        raise ValueError()
                except (ValueError, UnicodeError, RecursionError):
                    self.bad += 1
                    continue
                ref = dict(f=self.key, n=self.lines, h=digest(raw))
                self.rows.append((item, ref))
                self.data[self.lines] = (raw, ref)
        self.sig = sig

    def source(self, n, h):
        raw, ref = self.data[n]
        if ref["h"] != h:
            raise LookupError("Content has changed")
        compressed = self.path.suffix==".zst"
        path = self.path
        return dict(path=str(path.relative_to(ROOT)) if path.is_relative_to(ROOT / "examples") else str(path),
                    line=n, raw=raw.decode("utf8"), digest=h, compressed=compressed,
                    editor=None if compressed or path.is_relative_to(ROOT / "examples")
                    else "vscode://file" + quote(str(path)) + f":{n}:1")


def first_meta(path):
    with opened(path) as src:
        for _ in range(6):
            line = src.readline(8 * 1024 * 1024)
            if not line:
                break
            try:
                event = json.loads(line)
                if isinstance(event, dict) and event.get("type")=="session_meta":
                    p = event.get("payload")
                    if isinstance(p, dict):
                        return str(p.get("cwd") or ""), str(p.get("id") or "")
                if isinstance(event, dict) and event.get("type")=="thread.started":
                    return "", str(event.get("thread_id") or "")
            except (ValueError, UnicodeError):
                continue
    return "", ""


class Catalog:
    def __init__(self, sessions=None, project=None, batch=None, demo=False, limit=32):
        self.sessions = Path(sessions).expanduser().resolve() if sessions else None
        self.project = Path(project).expanduser().resolve() if project else None
        self.batch = Path(batch).resolve() if batch else None
        self.demo = demo
        self.limit = limit
        self.lock = threading.RLock()
        self.logs, self.headers, self.cache, self.allowed = {}, {}, {}, {}
        self.message = ""
        self.version = ""
        self.scan_meta = {}

    def load(self, p):
        if p not in self.logs:
            self.logs[p] = Log(p)
        log = self.logs[p]
        log.refresh()
        return log

    def scan(self):
        found, notices = [], []
        meta = self.scan_meta = dict(
            mode="demo" if self.demo else "batch" if self.batch else "project" if self.project else "all",
            logDirectory=None if self.demo or not self.sessions else str(self.sessions),
            projectPath=None if not self.project else str(self.project),
            batchPath=None if not self.batch else str(self.batch),
            directory="not applicable" if self.demo else "missing", candidateFiles=0,
            examinedFiles=0, outsideProject=0, unknownCwd=0, unreadableFiles=0,
            scanErrors=0, duplicateFiles=0, limit=self.limit, limitReached=False,
            selectedSessions=0, latestFileWrite=None)
        if self.demo:
            found = [(p, None, None, p.stem) for p in sorted((ROOT / "examples").glob("*.jsonl"),reverse=True)
                     if safe_path(p,ROOT / "examples")]
            meta.update(candidateFiles=len(found), examinedFiles=len(found), selectedSessions=len(found))
            return found, notices
        experiments = {}
        if self.batch:
            for p in sorted(self.batch.glob("*.events.jsonl"), reverse=True):
                if not safe_path(p, self.batch):
                    continue
                side = p.with_name(p.name.replace(".events.", ".prompt."))
                if safe_path(side,self.batch):
                    with p.open("rb") as src:
                        try:
                            x = json.loads(src.readline())
                            sid = x.get("thread_id")
                        except (ValueError, AttributeError):
                            sid = None
                    experiments[sid or p.stem] = (p, side, p.name.split(".")[0])
        matched, chosen = set(), set()
        paths = []
        def scan_error(_):
            meta["scanErrors"] += 1
        if self.sessions:
            try:
                meta["directory"] = "available" if stat.S_ISDIR(self.sessions.stat().st_mode) else "not a directory"
            except FileNotFoundError:
                pass
            except OSError:
                meta["directory"] = "unreadable"
                scan_error(None)
        if meta["directory"] == "available":
            for folder, _, files in os.walk(self.sessions, onerror=scan_error, followlinks=False):
                for name in files:
                    p = Path(folder) / name
                    if not name.endswith((".jsonl", ".jsonl.zst")) or not safe_path(p,self.sessions):
                        continue
                    try:
                        paths.append((p.stat().st_mtime_ns, p))
                    except OSError:
                        scan_error(None)
        meta["candidateFiles"] = len(paths)
        if paths:
            meta["latestFileWrite"] = max(t for t, _ in paths) // 1000000
        for _, path in sorted(paths, reverse=True):
            if len(found) >= self.limit:
                meta["limitReached"] = True
                break
            meta["examinedFiles"] += 1
            if self.batch and not any(path.name.endswith("-"+str(sid)+suffix) for sid in experiments
                                      for suffix in (".jsonl", ".jsonl.zst")):
                continue
            try:
                sig = signature(path)
                if path not in self.headers or self.headers[path][0]!=sig:
                    self.headers[path] = (sig, first_meta(path))
                cwd, sid = self.headers[path][1]
                if self.batch:
                    if not sid or sid not in experiments:
                        continue
                    cli, side, name = experiments[sid]
                    matched.add(sid)
                else:
                    valid_cwd = bool(cwd and Path(cwd).is_absolute())
                    if not valid_cwd:
                        meta["unknownCwd"] += 1
                    if self.project:
                        if not valid_cwd:
                            continue
                        if not Path(cwd).resolve().is_relative_to(self.project):
                            meta["outsideProject"] += 1
                            continue
                    cli, side, name = None, None, ""
                identity = sid or str(path).removesuffix(".zst")
                if identity in chosen:
                    meta["duplicateFiles"] += 1
                    continue
                chosen.add(identity)
                found.append((path, cli, side, name))
            except (OSError, RuntimeError, ValueError) as e:
                meta["unreadableFiles"] += 1
                notices.append(str(e) if isinstance(e,RuntimeError) else "Some logs are temporarily unreadable")
        for sid,(p, side, name) in experiments.items():
            if sid not in matched:
                found.append((p, None, side, name))
        if self.batch:
            found.sort(key=lambda v:v[-1], reverse=True)
        meta["selectedSessions"] = len(found)
        return found, list(dict.fromkeys(notices))

    def snapshot(self):
        with self.lock:
            selected, notices = self.scan()
            monitor = dict(self.scan_meta)
            monitor["loadErrors"] = 0
            allowed, cache, summaries, paths = {}, {}, [], set()
            for path, cli, side, name in selected:
                try:
                    logs = [self.load(p) for p in [path, cli, side] if p]
                    main = logs[0]
                    source = "Local replay" if self.demo else ("CLI events" if side and not cli or
                                any(r.get("type")=="thread.started" for r,_ in main.rows[:3]) else "Session JSONL")
                    key = digest(str(side).encode()) if side else main.key
                    sig = tuple((log.key,log.sig) for log in logs)
                    cached = self.cache.get(key)
                    if cached and cached[0]==sig:
                        d = cached[1]
                    else:
                        rows = main.rows
                        if side:
                            has_raw = any(r.get("type") == "event_msg" and isinstance(r.get("payload"), dict) and
                                          (r["payload"].get("type") == "user_message" or
                                           (r["payload"].get("type") == "item_completed" and
                                            isinstance(r["payload"].get("item"), dict) and
                                            r["payload"]["item"].get("type") in ("UserMessage", "user_message", "userMessage")))
                                          for r, _ in rows)
                            if not has_raw:
                                rows = logs[-1].rows[:1] + rows
                        d = analyze(rows, source)
                        if cli:
                            alternative = analyze(logs[1].rows, "CLI events")
                            if not d["basis"] and alternative["basis"]:
                                for k in ("basis","measures","usage"):
                                    d[k] = alternative[k]
                                d["warnings"].append("Session usage unavailable; using linked CLI output.")
                            d["cliEvents"] = alternative["timeline"]
                        if side:
                            checks = logs[-1].rows
                            if not d["prompts"] and checks:
                                d["prompts"] = analyze(checks[:1],source)["prompts"]
                            if checks and checks[-1][0].get("type")=="capture.end":
                                d["status"] = "Verified" if checks[-1][0].get("verified") else "Needs review"
                                d["check"] = checks[-1][1]
                        d.update(id=key, title=name or ("Session · "+key[:7]),
                                 modified=max(log.sig[3] for log in logs)//1000000,
                                 compressed=main.path.suffix==".zst",
                                 pending=any(log.pending for log in logs), bad=sum(log.bad for log in logs))
                    cache[key] = sig, d
                    for log in logs:
                        paths.add(log.path)
                        allowed[log.key] = log
                    summaries.append(d)
                except (OSError, RuntimeError, ValueError, TypeError, AttributeError, RecursionError):
                    monitor["loadErrors"] += 1
                    notices.append("A log is malformed or being updated; retrying.")
            self.allowed, self.cache = allowed, cache
            self.logs = {p:log for p,log in self.logs.items() if p in paths}
            banner = ("Local replay" if self.demo else "CLI experiment" if self.batch else
                      "Project monitor" if self.project else "All local sessions")
            monitor.update(loadedSessions=len(summaries),
                           latestLoadedWrite=max((d["modified"] for d in summaries), default=None))
            if self.demo:
                monitor["state"] = "replay"
            elif self.batch:
                monitor["state"] = "batch" if summaries else "batch_waiting"
            elif monitor["directory"] != "available":
                monitor["state"] = "directory_unavailable"
            elif summaries:
                monitor["state"] = "reading_logs"
            elif any(monitor[k] for k in ("scanErrors", "unreadableFiles", "loadErrors")):
                monitor["state"] = "read_error"
            elif not monitor["candidateFiles"]:
                monitor["state"] = "no_files"
            elif self.project:
                monitor["state"] = "no_project_match"
            else:
                monitor["state"] = "no_readable_sessions"
            # A new out-of-scope log can change diagnostics even when the selected sessions do not change.
            version = digest(repr(([(k,v[0]) for k,v in cache.items()],notices,self.message,monitor)).encode())
            return dict(sessions=summaries, version=version, banner=banner, demo=self.demo,
                        message=self.message, notices=list(dict.fromkeys(notices)), monitor=monitor)

    def context_page(self, session, turn, request, offset):
        with self.lock:
            view = next((s for s in self.snapshot()["sessions"] if s["id"] == session), None)
            if not view or offset < 0:
                raise LookupError("Invalid session or offset")
            pc = view["promptComparison"]
            t = next((t for t in pc["turns"] if t["turn"] == turn), None)
            if not t:
                raise LookupError("Turn not found")
            if request:
                def key(r):
                    ref = r["ref"]
                    return f'{ref["f"]}-{ref["n"]}-{ref["h"]}'
                req = next((r for r in t["requests"] if key(r) == request), None)
                if not req:
                    raise LookupError("Request not found")
            else:
                req = None
            cutoff = req["cutoff"] if req else t["cutoff"]
            context = [c for c in pc["context"] if c["index"] < cutoff]
            if offset > len(context):
                raise LookupError("Invalid context page")

            def lookup(ref):
                raw, actual = self.allowed[ref["f"]].data[ref["n"]]
                if actual["h"] != ref["h"]:
                    raise LookupError("Source changed")
                return json.loads(raw)

            return evidence_page(context, lookup, offset)

    def source(self, f, n, h):
        with self.lock:
            log = self.allowed[f]
            root = ROOT / "examples" if self.demo else (self.batch if self.batch and
                    log.path.is_relative_to(self.batch) else self.sessions)
            if not root or not safe_path(log.path,root) or signature(log.path)!=log.sig:
                self.snapshot()
                log = self.allowed[f]
            return log.source(n,h)
