# Codex Len

A local dashboard for Codex session logs, prompt comparison, context composition and token usage. No API key or proxy is required to monitor existing logs.
<img width="1261" height="1031" alt="Screenshot 2026-12-28 at 8 59 57 PM" src="https://github.com/user-attachments/assets/eb416e1c-4497-438d-a8c2-cec3e7903984" />
<img width="1198" height="1050" alt="Screenshot 2026-12-28 at 9 00 18 PM" src="https://github.com/user-attachments/assets/d8612717-dd1f-44a5-ab98-555276f0c578" />
<img width="1260" height="754" alt="Screenshot 2026-12-28 at 9 00 29 PM" src="https://github.com/user-attachments/assets/3f8355d4-8474-4f7f-bdb2-b27639e2a1b1" />
## Start monitoring on macOS

Requirements: Python 3.9+ and Codex Desktop or Codex CLI.

```bash
git clone https://github.com/Anyside111/codex_len.git
cd codex_len
bash start.command
```

If you already cloned the repository, run `git pull` instead of cloning again. The launcher creates `.venv`, installs the compression dependency if needed, and opens [http://127.0.0.1:8765](http://127.0.0.1:8765).

1. Keep this terminal running.
2. Use Codex normally in Desktop or CLI. Send a message in any local project.
3. Open the dashboard and select the session. New local log entries appear on the one-second refresh cycle.
4. Press **Ctrl+C** in the terminal to stop the server.

## Commands

| Command | Purpose |
|---|---|
| `bash start.command` | Monitor all recent local sessions (default) |
| `bash start.command live --project ../Ray_tracer_bull` | Restrict monitoring to one project |
| `bash start.command live --port 8766` | Use an alternative port |
| `bash start.command live --sessions /path/to/sessions` | Watch a custom log directory |
| `bash start.command demo` | Offline Python replay; no model usage |
| `bash start.command experiment` | Run three real Codex CLI experiments (consumes usage) |
| `bash start.command live --batch runs/<batch-name>` | Inspect a previous experiment |

The experiment requires a signed-in Codex CLI (`codex login status`, then `codex login` if needed). If Codex is not on your PATH, set `CODEX_BIN` to its executable. The three runs read `main.py`, use `test-skill`, and modify and test `main.py` in separate copies. Raw CLI output stays in `runs/`.

## Inspect prompts and tokens

- **Context Inspector:** estimated composition of visible logged text.
- **Prompt Comparison:** select a turn and request; reveal the original user-input field and the recorded Codex user-role message side by side. Expand logged context records to inspect instructions, tool definitions, environment, prior messages and tool results. Use **Reveal context JSON** for a paged, structured view of the exact logged fields. Each field links to its JSONL object.
- **Usage records:** select a row to inspect provider-reported usage, then use **Compare prompt for this request** in the source drawer.
- **Source Inspector:** shows the exact JSON field, full source object, file, line, digest and copyable source link. Plain JSONL also supports opening in VS Code.

A rollout is not a capture of the outbound HTTP request. Prompt Comparison shows actual logged fields and a best-effort pre-response history, not a complete or exact model input. Request boundaries are inferred from log order. Context compaction, unlogged instructions and tools can change the active input. An exact text match does not mean identical structured messages. Token estimates are character-based; measured usage is read directly from logs. Cached input is included in input, and reasoning is included in output.

## Troubleshooting

- No sessions: check `~/.codex/sessions` (or `$CODEX_HOME/sessions`). Desktop/CLI sessions appear only if Codex writes local logs. Cloud-only conversations are not captured.
- Compressed logs: run `.venv/bin/python -m pip install -r requirements.txt`.
- Port occupied: add `--port 8766`.
- Keep original content hidden when screen sharing. The server binds to loopback, reads logs without modifying them, and does not send them anywhere. Do not expose it publicly.

## Tests

```bash
.venv/bin/python -m unittest discover -s tests -v
```
