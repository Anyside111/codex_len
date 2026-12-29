"""Three isolated, reproducible runs. Never fabricate provider usage."""
import datetime as dt
import difflib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SKILL = Path(".agents/skills/test-skill/SKILL.md")
STEPS = [
    ("01-read", "Read main.py. Summarize the geometry functions. Do not edit files."),
    ("02-skill", "Use $test-skill. Read .agents/skills/test-skill/SKILL.md, execute its checks and report the observed result. Do not edit files."),
    ("03-modify", "Modify main.py and test it. Add include_point(box, point) returning the smallest enclosing pair of tuples, using union. Add tests for an inside and an outside point. Run python3 -B main.py --self-test. Edit only main.py."),
]


def blueprint(path):
    path.mkdir(parents=True, exist_ok=True)
    (path / SKILL.parent).mkdir(parents=True, exist_ok=True)
    for name in ["AGENTS.md", SKILL, "README.md", "main.py"]:
        src = ROOT / ("lab" if name in ("README.md", "main.py") else "") / name
        shutil.copyfile(src, path / name)


def write_event(stream, kind, **data):
    stamp = dt.datetime.now(dt.timezone.utc).isoformat()
    print(json.dumps(dict(timestamp=stamp, type=kind, **data), ensure_ascii=False), file=stream, flush=True)


def replay(folder):
    """Record our own local actions. These logs never impersonate Codex events."""
    folder.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        cwd = Path(tmp)
        blueprint(cwd)
        for index, (name, prompt) in enumerate(STEPS):
            with (folder / (name + ".jsonl")).open("w", encoding="utf8") as log:
                write_event(log, "lab.start", name=name, prompt=prompt, origin="local-python")
                def record(category, action, text):
                    write_event(log, "lab.action", category=category, action=action, text=text)
                def run(*args):
                    cmd = [sys.executable, "-B", *args]
                    result = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE,
                                            stderr=subprocess.STDOUT, text=True, check=True)
                    record("results", "python3 " + ("--skill-checks" if "-c" in args else " ".join(args)), result.stdout)
                record("agents", "Read AGENTS.md", (cwd / "AGENTS.md").read_text())
                skill = (cwd / SKILL).read_text()
                record("skills", "Skill metadata", skill.split("---", 2)[1].strip())
                src = (cwd / "main.py").read_text()
                record("results", "Read main.py", src)
                if index == 1:
                    record("skill", "Read SKILL.md", skill)
                    run("main.py", "--self-test")
                    # Execute only the explicitly authored, trusted local fixture.
                    checks = re.search(r"```python\n(.*?)```", skill, re.S).group(1)
                    run("-c", checks)
                if index == 2:
                    after = (ROOT / "main.py").read_text().split('if __name__')[0] + 'if __name__' + src.split('if __name__')[1]
                    (cwd / "main.py").write_text(after)
                    diff = "".join(difflib.unified_diff(src.splitlines(True), after.splitlines(True),
                                                        fromfile="a/main.py", tofile="b/main.py"))
                    record("history", "Modify main.py", diff)
                    run("main.py", "--self-test")
                write_event(log, "lab.end", status="ok")


def find_cli():
    configured = os.environ.get("CODEX_BIN")
    paths = [configured] if configured else [
        shutil.which("codex"), "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex",
        "/Applications/Codex.app/Contents/Resources/codex"]
    for p in paths:
        if p and os.path.isfile(p) and os.access(p, os.X_OK):
            return str(Path(p).absolute())
    raise RuntimeError("Codex CLI not found. Install it or set CODEX_BIN.")


def evidence(path, work, i):
    """Check observable CLI command results, never user prompts or assistant claims."""
    commands = []
    for line in path.read_bytes().splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row,dict) or row.get("type") != "item.completed":
            continue
        item = row.get("item") or {}
        if item.get("type") == "command_execution" and item.get("exit_code") == 0:
            commands.append((str(item.get("command","")),str(item.get("aggregated_output",""))))
    target = work / "main.py"
    if not target.is_file() or target.is_symlink():
        return False
    code = target.read_text()
    if i < 2 and code != (ROOT/"lab/main.py").read_text():
        return False
    if i == 0:
        return any("main.py" in cmd and "def intersects(" in out for cmd,out in commands)
    ran_tests = any("--self-test" in cmd and "OK" in out.splitlines() for cmd,out in commands)
    if i == 1:
        return ran_tests and any("BOX_SKILL_OK 5/5" in out.splitlines() for _,out in commands)
    # Do not execute generated code outside Codex's workspace sandbox.
    return ran_tests and "def include_point(" in code and code.count("def test_") >= 5


def capture(folder):
    """Preserve codex exec stdout byte for byte. Keep prompts and checks separate."""
    cli = find_cli()
    if subprocess.run([cli, "login", "status"], capture_output=True).returncode:
        raise RuntimeError("Codex CLI is not signed in. Run codex login first.")
    help_text = subprocess.check_output([cli, "exec", "--help"], text=True)
    flags = [v for v in ["--no-read-memories", "--no-subagents"] if v in help_text]
    folder.mkdir(parents=True, exist_ok=False, mode=0o700)
    print("Experiment directory",folder,flush=True)
    for i, (name, prompt) in enumerate(STEPS):
        work = folder / name / "project"
        blueprint(work)
        print("Starting", name, flush=True)
        meta = folder / (name + ".prompt.jsonl")
        with meta.open("w", encoding="utf8") as log:
            write_event(log, "capture.start", name=name, prompt=prompt, cwd=str(work))
        sandbox = "workspace-write" if i == 2 else "read-only"
        command = [cli, "exec", "--json", "--skip-git-repo-check", "--sandbox", sandbox, *flags, prompt]
        stdout = folder / (name + ".events.jsonl")
        with stdout.open("wb") as out, (folder / (name + ".stderr")).open("wb") as err:
            proc = subprocess.run(command, cwd=work, stdout=out, stderr=err, stdin=subprocess.DEVNULL)
        check = proc.returncode == 0 and evidence(stdout,work,i)
        with meta.open("a", encoding="utf8") as log:
            write_event(log, "capture.end", returncode=proc.returncode, verified=check)
        print(name, "Verified" if check else "Check original events", flush=True)
        if proc.returncode:
            raise RuntimeError(f"{name} exit code {proc.returncode}. See {folder / (name + '.stderr')}")
    print("Saved three original CLI streams to", folder, flush=True)
