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
    parser = argparse.ArgumentParser(description="Codex Len · Local session analysis")
    parser.add_argument("mode", nargs="?", default="live", choices=["live","demo","experiment","export"])
    parser.add_argument("--sessions",type=Path,default=Path(os.environ.get("CODEX_HOME","~/.codex")).expanduser()/"sessions")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--project",type=Path,help="Monitor sessions under this project directory")
    group.add_argument("--all",action="store_true",help="Monitor all local sessions (default); use care when screen sharing")
    parser.add_argument("--batch", type=Path, help="View an existing experiment under runs/")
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
        parser.error("--batch requires an existing directory and live mode")
    cat = Catalog(args.sessions, None if args.all else args.project, batch, args.mode=="demo")
    try:
        app = server(cat,args.port)
    except OSError as exc:
        parser.error(f"Could not start local server: {exc}. Try --port 8766")
    url = f"http://127.0.0.1:{app.server_port}/"
    print("Codex Len",url," · Ctrl+C to stop",flush=True)
    if not cat.demo:
        print("Logs",cat.sessions,"Scope",batch or cat.project or "All",flush=True)
    if args.mode=="experiment":
        def work():
            cat.message = "Running three Codex CLI experiments"
            try:
                capture(batch)
                cat.message = "Three CLI runs finished. Check status and usage."
            except Exception as e:
                cat.message = f"Experiment incomplete · {e}"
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
