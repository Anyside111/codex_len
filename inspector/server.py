"""Loopback-only UI. No filesystem paths are accepted from HTTP clients."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs

from .lab import ROOT

WEB = ROOT / "inspector/web"


def as_json(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False)


def state(catalog, reveal):
    snapshot = catalog.snapshot()
    if reveal or catalog.demo:
        return snapshot
    return dict(snapshot, sessions=[
        dict(session, prompts=[dict(p, text="••••  演示保护已开启") for p in session["prompts"]])
        for session in snapshot["sessions"]])


def export_demo(catalog, destination):
    if not catalog.demo:
        raise ValueError("只允许导出内置演示")
    report = catalog.snapshot()
    entries = {f"{log.key}-{n}":log.source(n,ref["h"]) for log in catalog.allowed.values()
               for n,(_,ref) in log.data.items()}
    encoded = as_json(dict(report=report, entries=entries)).replace("<", "\\u003c")
    page = (WEB/"index.html").read_text()
    page = page.replace('<link rel="stylesheet" href="/ui.css">', '<style>'+(WEB/"ui.css").read_text()+'</style>')
    tag = '<script>const embedded = '+encoded+';\n'+(WEB/"ui.js").read_text()+'</script>'
    destination.write_text(page.replace('<script src="/ui.js" defer></script>',tag),encoding="utf8")


def server(catalog, port=8765):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, code, body, mime="application/json"):
            if not isinstance(body, bytes):
                body = as_json(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", mime+"; charset=utf-8")
            self.send_header("Content-Length",str(len(body)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("Content-Security-Policy","default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            hosts = {f"{name}:{self.server.server_port}" for name in ("localhost","127.0.0.1")}
            if self.headers.get("Host") not in hosts or self.headers.get("Sec-Fetch-Site")=="cross-site":
                return self.send(403, {})
            origin = self.headers.get("Origin")
            if origin and origin not in {"http://"+s for s in hosts}:
                return self.send(403, {})
            u = urlsplit(self.path)
            params = parse_qs(u.query)
            if u.path in ("/","/ui.css","/ui.js"):
                file, mime = {"/":("index.html","text/html"),"/ui.js":("ui.js","text/javascript"),
                              "/ui.css":("ui.css","text/css")}[u.path]
                return self.send(200, (WEB/file).read_bytes(), mime)
            if self.headers.get("X-Codex-Len")!="local":
                return self.send(403, {})
            if u.path=="/api/state":
                reveal = params.get("reveal")==["1"]
                result = state(catalog,reveal)
                if params.get("v")==[result["version"]]:
                    return self.send(200, {"unchanged":True})
                return self.send(200,result)
            if u.path=="/api/source":
                if not catalog.demo and params.get("reveal")!=["1"]:
                    return self.send(403,{})
                try:
                    entry = catalog.source(params["f"][0], int(params["n"][0]), params["h"][0])
                    return self.send(200,entry)
                except (LookupError, OSError, RuntimeError, ValueError):
                    return self.send(409,{"error":"原始对象已变化或不在当前监听范围，请重新选择。"})
            return self.send(404,{})
    return ThreadingHTTPServer(("127.0.0.1",port),Handler)
