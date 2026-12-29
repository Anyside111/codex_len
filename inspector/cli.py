"""Launch a live viewer, run the controlled experiment, or replay local evidence."""
import argparse
import datetime as dt
import os
from pathlib import Path
import threading
import webbrowser

from .lab import ROOT, capture
from .store import Catalog
from .server import server, export_demo


def main():
    parser = argparse.ArgumentParser(description="Codex Len · 本地会话分析")
    parser.add_argument("mode", nargs="?", default="live", choices=["live","demo","experiment","export"])
    parser.add_argument("--sessions",type=Path,default=Path(os.environ.get("CODEX_HOME","~/.codex")).expanduser()/"sessions")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--project",type=Path,default=ROOT)
    group.add_argument("--all",action="store_true",help="包含所有本地会话，屏幕共享时慎用")
    parser.add_argument("--batch", type=Path, help="查看 runs 下之前的实验")
    parser.add_argument("--open",action="store_true")
    parser.add_argument("--port",type=int,default=8765)
    parser.add_argument("--output",type=Path,default=Path("CodexLen.html"))
    args = parser.parse_args()
    if args.mode=="export":
        export_demo(Catalog(demo=True),args.output)
        return
    batch = args.batch
    if args.mode=="experiment":
        batch = ROOT/"runs"/dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    if args.batch and (args.mode!="live" or not args.batch.is_dir()):
        parser.error("--batch 需要已有目录及 live 模式")
    cat = Catalog(args.sessions, None if args.all else args.project, batch, args.mode=="demo")
    try:
        app = server(cat,args.port)
    except OSError as exc:
        parser.error(f"无法启动本机服务 {exc}。可指定 --port 8766")
    url = f"http://127.0.0.1:{app.server_port}/"
    print("Codex Len",url," · Ctrl+C 退出",flush=True)
    if not cat.demo:
        print("日志",cat.sessions,"范围",batch or cat.project or "全部",flush=True)
    if args.mode=="experiment":
        def work():
            cat.message = "正在运行三次 Codex CLI 实验"
            try:
                capture(batch)
                cat.message = "三次 CLI 运行结束，请核对状态与用量"
            except Exception as e:
                cat.message = f"实验未完成 · {e}"
                print(cat.message, flush=True)
        threading.Thread(target=work,daemon=True).start()
    if args.open:
        webbrowser.open(url)
    try:
        app.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.server_close()
