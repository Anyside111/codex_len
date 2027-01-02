# Codex Len · Run explorer

## Quick start

Run `bash start.command demo --port 8766` to open the interactive example. The default example is **synthetic**. It includes reverse-order tool returns, a failing test, a patch, a successful rerun, and a compaction marker. Its usage and timings are illustrative. The other three examples are Python-only replays. No live model call is necessary.

Run `bash start.command live --project "$PWD"` from the repository for local sessions under this directory. Use `--all` to include other local projects. A cloud conversation will appear only if a matching log exists. Live Monitor Status shows the directory, scope, last poll and file writes. Pause stops log polling. The player only steps through existing events and never reruns commands.

## Read a trace

- One chapter list covers one logged turn. Without explicit turn events the grouping is provisional. A subagent with a separate log appears as its own session.
- Select a tool to compare its arguments and result. Call IDs are scoped to one turn. Missing IDs, missing outputs and ambiguous overlapping IDs do not trigger positional pairing. An exit code of zero means the command exited successfully. Check the result before treating this as proof of correctness.
- A prior public message or a recorded summary may supply useful context. It is not guaranteed to explain that particular call. Private reasoning is not reconstructed.
- Approximate request links use the first logged output and a per-request usage record. They are not proof of the bytes transmitted to a model. Concurrent tools can share a request. The output link points to a subsequent inferred boundary and is omitted across compaction.
- The player uses a fixed interval per step. Timings are differences of recorded timestamps. Focus the playback area for Space and arrow shortcuts. The source buttons link to JSONL records. Private content is hidden by default for live data.
- A retest label requires the same recorded test arguments after a failure in the same turn. An intervening edit is linked only when its return was observed before the retry. Inspect the command, directory and assertions to assess the result.

## Study a prompt

1. In Prompts, inspect the original input and the recorded user-role item. Walk through the input groups. Fields before the most recent recorded compaction are separated. Full history remains accessible for auditing.
2. In Cache & memory, pick a request. The share is the sum of cached input divided by the sum of input over valid request splits. A missing split is unknown. Turn and thread totals do not create individual measurements. Cache writes are shown only when recorded.
3. The input/window percentage compares a single request with a reported capacity. It does not measure exact free space, server cache occupancy, expiration or a compaction threshold. Inspect the adjacent request measurements around each marker. A change includes all differences between those inputs. An opaque retained item cannot be rendered as a human-readable summary.
4. In Agent behavior, inspect the evidence for failure, changes, retry and verification. For quality comparisons, hold the task and test suite fixed. Record the outcome first, then compare requests, uncached input, latency and repeated failures. Reasoning token count alone cannot measure quality.

## Optional input comparison

Open Request JSON and follow the macOS command there. Only use a private project you control. `codex debug prompt-input` renders input for a new CLI invocation. It does not recover a past outgoing request. Open two exports in sequence to compare the initial items and the first difference. The comparison uses parsed JSON with key order preserved. It does not measure cache hits. A separate request-shaped JSON file can include settings. Its provenance cannot be authenticated by this viewer.

The input viewer works offline, accepts a single JSON document up to 8 MiB, and does not upload it. Do not import credentials or complete network archives. Some credential fields are omitted during display, but arbitrary prompt text, paths and tool output may contain secrets. Use Clear or close the tab after inspection. Remove local exports when no longer needed.

For an A/B experiment, keep the model, tools, repository and task fixed. Compare a repeat, a change at the end, and a change to an early instruction. Repeat trials rather than treating a single miss as proof. Compare the exported input structure with independently recorded per-request usage. A prefix match makes reuse possible but does not guarantee it. The dashboard does not configure or run a proxy.

## Verify

Run `.venv/bin/python -B -m unittest discover -s tests -v`. For a portable interactive demo, run `.venv/bin/python -B main.py export --output /path/to/demo.html`. With Node.js installed, run `node tests/test_ui.cjs /path/to/demo.html` to check the exported scripts against simulated UI elements. This last check does not test browser layout.
