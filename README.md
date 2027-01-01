# keep-neon-smart

<p align="center">
  <img src="assets/banner.jpg" alt="Using keep-neon-smart vs not using keep-neon-smart" width="480">
</p>

`keep-neon-smart` is a local Antigravity hook that watches Gemini Neon chats for cache misses, silent model downgrades, context bloat, and 0-thinking replies. It stays quiet while a session is healthy and adds a one-line warning at the top of a reply when a limit is exceeded.

## Why use it

Long Antigravity chats with Gemini Neon can get noticeably worse without raising an error. Local logs show Neon thinking output dropping when large contexts miss the prompt cache, most visibly above roughly 64,000 uncached tokens. Sessions can also silently switch off Neon to Helium or return long answers with almost no internal thinking.

These silent quality drops usually happen in four everyday situations:

- **Idle breaks:** Stepping away from a long thread lets the server-side prompt cache expire, forcing Antigravity to resend the full context uncached. In local logs, cache misses stayed near 10% up to 30 minutes idle, climbed past 50% between 30 and 60 minutes, and reached 96% past 60 minutes.
- **Mid-chat model switches:** Switching between Neon tiers (such as High and XHigh) breaks the cached prefix immediately, and switching off Neon to Helium or Flash can go unnoticed during long threads.
- **Warm context bloat and large pastes:** Growing a chat past 250,000 total tokens risks abrupt cache resets, and pasting 40,000 or more characters into chat bloats context in one turn.
- **Backend routing and thinking regressions:** A Neon request can occasionally resolve to a `-s` variant, downgrade to another model, or produce a long non-tool answer with almost no internal thinking.

`keep-neon-smart` warns you as soon as one of these happens so you can run `/compact`, move large pastes into files, confirm model changes, or double-check a suspicious reply. See [docs/INCIDENTS.md](docs/INCIDENTS.md) for verified community reports of these Antigravity and Neon failure modes and exact coverage boundaries.

## Quick start

Requirements: Antigravity, Python 3.10 or newer, and macOS, Linux, or WSL (needed for locking files with `fcntl`).

```bash
git clone https://github.com/crdandre/keep-neon-smart.git
cd keep-neon-smart
./install.sh
```

`install.sh` atomically merges a `keep-neon-smart` entry into `~/.gemini/config/hooks.json` while keeping all existing user hooks intact. Preview the change with `./install.sh --dry-run` or remove it cleanly with `./install.sh --uninstall`.

## What it checks

| Trigger | Default threshold | Warning action |
| :--- | :--- | :--- |
| **Cold cache likely** | `>= 45,000` tokens after `>= 35` min idle | Run `/compact` before heavy reasoning (can optionally stop the turn). |
| **Mid-chat model switch** | Model or tier change into Neon at `>= 45,000` tokens | Run `/compact` before heavy reasoning (can optionally stop the turn). |
| **Model switched off Neon** | Prior turn on Neon, next turn on a non-Neon model (any size) | Confirm the downgrade was intentional before continuing (can optionally stop the turn). |
| **Large paste** | `>= 40,000` pasted characters | Save large dumps to a file instead of pasting directly into chat (can optionally stop the turn). |
| **Cache miss** | `>= 45,000` tokens re-sent uncached | Run `/compact` before your next heavy turn. |
| **Large conversation context** | `>= 250,000` total tokens (warm or cold) | Run `/compact` soon to avoid cache resets. |
| **Unexpected model route** | Suffix `-s` or unexpected model swap on a Neon request | Double-check non-trivial output with a second model. |
| **Low or 0-thinking reply** | `< 40` thinking chars on `>= 400` non-tool output tokens, or omitted thinking with `<= 1.05` output-to-content token ratio on `>= 1,600` chars | Double-check the response with a second model. |
| **Non-Neon model (opt-in)** | `warn_on_non_neon_model: true` or `block_on_non_neon_model: true` on any non-Neon turn | Check your model picker or explicit model ID (can optionally stop the turn). |

After the hook injects a warning, it suppresses duplicates for that alert bucket in the same conversation for 30 minutes. Large-paste and `-s` checks apply to all models, while the Neon-specific checks apply to models matching `neon_model_prefixes`.

## Checking session telemetry

Run the built-in reporter anytime to inspect cache misses, model distribution, thinking lengths, and alerts across your local Antigravity sessions:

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
  Off-Neon switches:  0
  Context bloat hits: 0
  Thinking collapses: 0
```

Two state files are created automatically under `~/.local/state/keep-neon-smart/`:

- `telemetry.jsonl`: append-only per-turn counts for tokens, cache reads, model names, thinking length, and triggered alerts across all models seen in Antigravity.
- `state.json`: cooldown timestamps for alerts, the most recent logged step index, and `last_model` for each conversation.

## Configuration

Edit `thresholds.json` in the repository directory to tune any cutoff, or override file paths with `KEEP_NEON_SMART_CONFIG`, `KEEP_NEON_SMART_LEDGER`, and `KEEP_NEON_SMART_STATE`.

```json
{
  "cold_prefill_tokens": 45000,
  "max_context_tokens": 250000,
  "idle_minutes_for_cold_resume": 35,
  "large_paste_chars": 40000,
  "min_thinking_chars_on_nontrivial": 40,
  "min_output_tokens_for_thinking_check": 400,
  "min_content_chars_for_omitted_thinking_check": 1600,
  "max_output_to_content_ratio_for_omitted_thinking": 1.05,
  "alert_cooldown_minutes": 30,
  "shadow_model_suffixes": ["-s"],
  "neon_model_prefixes": ["gemini-4-neon"],
  "warn_on_non_neon_model": false,
  "block_on_non_neon_model": false,
  "block_on_off_neon_switch": false,
  "block_on_cold_resume": false,
  "block_on_large_paste": false,
  "ledger_path": "~/.local/state/keep-neon-smart/telemetry.jsonl",
  "state_path": "~/.local/state/keep-neon-smart/state.json"
}
```

Set `warn_on_non_neon_model` to `true` for a turn-1 warning on any non-Neon chat, or set `block_on_non_neon_model` to `true` to stop every non-Neon turn before Antigravity sends the prompt. Set `max_context_tokens` to `0` to disable the warm-context ceiling. Set `block_on_off_neon_switch`, `block_on_cold_resume`, or `block_on_large_paste` to `true` to stop those pre-turn conditions before execution.

## How it works and limitations

- **Local hook mechanics:** The hook uses only standard Python modules and makes no network calls. It runs on Antigravity `PreInvocation` and `PostInvocation` events, adding roughly 100 to 150 ms per turn across two subprocess calls capped at 5 s each. Each invocation parses `PLANNER_RESPONSE` entries in local `transcript.jsonl` files and returns Antigravity `injectSteps` system instructions so pre-turn warnings print on the current reply and post-turn warnings print on the next step or reply. For model-switch warnings, the injected instruction explicitly overrides Antigravity `USER_SETTINGS_CHANGE` notices that tell the model not to mention model changes.
- **Transcript visibility boundary:** `keep-neon-smart` only inspects model names that Antigravity writes to hook payloads and `transcript.jsonl`. It cannot detect hidden server-side model swaps that Antigravity omits from local logs.
- **Mechanical telemetry only:** The hook tracks cache, context, routing, and thinking signals. Because a warm, short turn can still contain a logic or math bug, use manual review or a second model when high-stakes verification is needed.
- **Empirical defaults:** Prompt-cache lifetime is managed server-side, so the default cutoffs (`45,000` uncached tokens, `35` idle minutes, `250,000` total tokens) are starting values that you can adjust from your own `--report` history.

## Testing

```bash
pytest
```

## License

MIT
