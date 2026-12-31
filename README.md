# keep-neon-smart

A zero-dependency local check-engine light for Antigravity Gemini Neon sessions.

Long chats can silently drop their prompt cache after idle breaks, send huge uncached prefills, route to a `-s` shadow variant, or return long answers with almost no internal thinking. `keep-neon-smart` stays completely silent while a session is healthy and flashes a single-line warning when a mechanical threshold trips, so you know when to run `/compact` or verify with a second model.

## Why use it alongside a second-model audit

`keep-neon-smart` does **not** judge semantic correctness or replace peer review by another model. It solves a different problem:

- **Zero cost and ~20 ms overhead on 100% of turns:** Pure Python standard library, local `transcript.jsonl` reads only, zero external packages, and zero network calls.
- **Catches infrastructure failure modes an external reviewer cannot see:** A second model only reads your final output. It cannot tell that Antigravity just re-sent 200k uncached tokens, routed to a `-s` backend, or skipped thinking.
- **Prevents bad turns before they run (`PreInvocation`):** Flags idle cold resumes and huge raw pastes before heavy reasoning starts.
- **Tracks session health over time (`--report`):** Logs per-turn token, cache, route, and thinking telemetry locally so you can calibrate thresholds from real data.

Example report from a real 30-day workload:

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

## What it watches

| Phase | Trigger | Default threshold | What happens |
| :--- | :--- | :--- | :--- |
| `PreInvocation` | Oversized inline paste | `>= 40,000` chars | Warns to save large dumps to a file and read via subagent (optional hard block). |
| `PreInvocation` | Cold resume risk | `>= 45,000` tokens after `>= 10` min idle | Warns to run `/compact` or verify with a second model (optional hard block). |
| `PostInvocation` | High uncached prefill | `>= 45,000` uncached `input_tokens` | Warns to `/compact` before the next heavy turn or verify with a second model. |
| `PostInvocation` | Shadow or unexpected route | Suffix `-s` or non-matching model family | Warns and recommends verifying non-trivial work with a second model. |
| `PostInvocation` | Thinking collapse | `< 40` thinking chars on `>= 400` non-tool output tokens | Warns and recommends verifying the turn before relying on it. |

Alerts deduplicate per conversation with a `30`-minute cooldown per alert bucket so healthy or steady sessions stay quiet.

## Quick start

Requirements: Antigravity, Python 3.10+, and macOS, Linux, or WSL (`fcntl` file locking).

```bash
git clone https://github.com/crdandre/keep-neon-smart.git
cd keep-neon-smart
./install.sh
```

`install.sh` atomically merges a `keep-neon-smart` entry into `~/.gemini/config/hooks.json` while leaving existing user hooks untouched. Preview without writing via `./install.sh --dry-run`, or remove cleanly via `./install.sh --uninstall`.

## Inspect telemetry

```bash
python3 keep_neon_smart.py --report --days 7
python3 keep_neon_smart.py --report --days 30
python3 keep_neon_smart.py --report --days 0   # all time
```

Local state files are created automatically:

- `~/.local/state/keep-neon-smart/telemetry.jsonl`: append-only per-turn metrics.
- `~/.local/state/keep-neon-smart/state.json`: deduplicated alert timestamps and last-logged step per conversation.

## Configuration

Edit `thresholds.json` in place (or set `KEEP_NEON_SMART_CONFIG`, `KEEP_NEON_SMART_LEDGER`, or `KEEP_NEON_SMART_STATE`):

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

Set `"block_on_cold_resume": true` or `"block_on_large_paste": true` to terminate a turn instead of injecting a non-blocking warning.

## Scope and limitations

- **Antigravity only:** Reads Antigravity's `PreInvocation`/`PostInvocation` JSON hook payload, `transcript.jsonl` `PLANNER_RESPONSE` schema, and `injectSteps` API.
- **Mechanical guard, not a correctness proof:** A warm 15k-token turn can still contain a subtle math or logic error. Pair `keep-neon-smart` with a second-model review for high-stakes work.
- **Provisional thresholds:** Defaults (`45k` uncached tokens, `10` min idle) are empirical starting points. Tune them in `thresholds.json` using `--report`.

## Development

```bash
pytest
```

## License

MIT
