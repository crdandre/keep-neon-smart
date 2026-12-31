# keep-neon-smart

`keep-neon-smart` is a local Antigravity hook that monitors Gemini Neon sessions for context and routing conditions that reduce response quality. It runs before and after each turn, produces no output while a session is within normal limits, and inserts a one-line warning when a configured limit is exceeded.

## Why use it

Response quality in long Antigravity chats with Gemini Neon can drop without raising an error. After an idle break, the prompt cache can expire and force Antigravity to resend tens or hundreds of thousands of uncached tokens on the next turn. Antigravity can also route a turn to a `-s` shadow model or return a long reply with almost no internal thinking. Pasting an oversized block of text directly into chat also fills context immediately.

`keep-neon-smart` reports these hidden conditions when they occur so you can adjust your workflow right away:

- Run `/compact` before a heavy reasoning turn when an idle chat has accumulated a large uncached context.
- Move oversized pastes into files and read them through a subagent instead of pasting raw dumps into chat.
- Inspect an output carefully when Antigravity routes a turn to a `-s` variant or generates a long reply with minimal thinking.
- Review local telemetry across days or weeks to count cache misses and calibrate thresholds from recorded data.

The hook uses only standard Python modules, reads local `transcript.jsonl` files, makes no network calls, and adds roughly 20 ms per turn.

## What it checks

| Phase | Condition | Default threshold | Warning guidance |
| :--- | :--- | :--- | :--- |
| `PreInvocation` | Oversized inline paste | `>= 40,000` chars | Save large dumps to a file and read them through a subagent (can optionally stop the turn). |
| `PreInvocation` | Cold resume risk | `>= 45,000` total tokens after `>= 10` min idle | Run `/compact` before heavy reasoning or verify with a second model (can optionally stop the turn). |
| `PostInvocation` | High uncached prefill | `>= 45,000` uncached `input_tokens` | Run `/compact` before the next heavy turn or verify with a second model. |
| `PostInvocation` | Shadow or unexpected route | Suffix `-s` or unexpected model family | Verify non-trivial work with a second model. |
| `PostInvocation` | Thinking collapse | `< 40` thinking chars on `>= 400` non-tool output tokens | Verify the turn before relying on it. |

After the hook injects a warning, it suppresses duplicate warnings for the same alert bucket in that conversation for 30 minutes.

## Quick start

Requirements: Antigravity, Python 3.10 or newer, and macOS, Linux, or WSL (required for locking files with `fcntl`).

```bash
git clone https://github.com/crdandre/keep-neon-smart.git
cd keep-neon-smart
./install.sh
```

`install.sh` atomically merges a `keep-neon-smart` entry into `~/.gemini/config/hooks.json` while preserving all existing user hooks. Preview the edit with `./install.sh --dry-run` or remove the hook with `./install.sh --uninstall`.

## Checking session telemetry

After every `PostInvocation` event, the hook appends one JSON line to `~/.local/state/keep-neon-smart/telemetry.jsonl`. Run the built-in reporter to inspect recent sessions:

```bash
python3 keep_neon_smart.py --report --days 7
python3 keep_neon_smart.py --report --days 30
python3 keep_neon_smart.py --report --days 0
```

Pass `--days 0` to include all recorded turns. Sample 30-day output:

```text
Keep Neon Smart Telemetry Report (~/.local/state/keep-neon-smart/telemetry.jsonl, window=30d)
  Turns logged:       2035
  Models seen:        gemini-4-neon-high=1281, gemini-4-neon-xhigh=750, gemini-helium-xhigh=4
  Cold/high-uncached: 123 (95 >= 45,000 uncached tokens)
  Cold input p50/p95: 151,241 / 433,465
  Thinking p50/p95:   321 / 2,342 chars
  Shadow routes:      0
  Thinking collapses: 0
```

Two state files are created automatically under `~/.local/state/keep-neon-smart/`:

- `telemetry.jsonl`: append-only per-turn counts for tokens, cache reads, model names, thinking length, and triggered alerts.
- `state.json`: cooldown timestamps for alerts and the most recent logged step index for each conversation.

## Configuration

Edit `thresholds.json` in the repository directory to adjust any cutoff, or override file paths with `KEEP_NEON_SMART_CONFIG`, `KEEP_NEON_SMART_LEDGER`, and `KEEP_NEON_SMART_STATE`.

```json
{
  "cold_prefill_tokens": 45000,
  "idle_minutes_for_cold_resume": 10,
  "large_paste_chars": 40000,
  "min_thinking_chars_on_nontrivial": 40,
  "min_output_tokens_for_thinking_check": 400,
  "alert_cooldown_minutes": 30,
  "shadow_model_suffixes": ["-s"],
  "neon_model_prefixes": ["gemini-4-neon"],
  "block_on_cold_resume": false,
  "block_on_large_paste": false,
  "ledger_path": "~/.local/state/keep-neon-smart/telemetry.jsonl",
  "state_path": "~/.local/state/keep-neon-smart/state.json"
}
```

By default, all checks inject non-blocking warnings. Set `block_on_cold_resume` or `block_on_large_paste` to `true` if you want Antigravity to stop the turn before sending the prompt.

## Scope and limitations

- **Antigravity only:** The hook reads Antigravity `PreInvocation` and `PostInvocation` payloads, parses `PLANNER_RESPONSE` entries in `transcript.jsonl`, and returns Antigravity `injectSteps` objects.
- **Mechanical telemetry only:** `keep-neon-smart` checks token, cache, routing, and thinking metrics. Because a short, cached turn can still contain a logic or math error, use manual review or a second model when high-stakes verification is needed.
- **Empirical defaults:** The default limits (`45,000` uncached tokens and `10` idle minutes) are practical starting values that you can tune in `thresholds.json` from your own `--report` history.

## Testing

```bash
pytest
```

## License

MIT
