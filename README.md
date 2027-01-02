# keep-neon-smart

<p align="center">
  <img src="assets/banner.jpg" alt="Using keep-neon-smart vs not using keep-neon-smart" width="480">
</p>

`keep-neon-smart` is a local Antigravity hook and read-only transcript scanner that watches Gemini Neon chats for cache misses, silent model downgrades, context bloat, and 0-thinking replies. It stays quiet while a session is healthy and appends a one-line footer at the end of a reply once per degradation episode, leaving chat notification previews uncluttered.

## Why use it

Long Antigravity chats with Gemini Neon can get noticeably worse without raising an error. Local logs show Neon thinking output dropping when large contexts miss the prompt cache, most visibly above roughly 64,000 uncached tokens. Sessions can also silently switch off Neon to Helium or return long answers with almost no internal thinking.

These silent quality drops usually happen in four everyday situations:

- **Idle breaks:** Stepping away from a long thread lets the server-side prompt cache expire, forcing Antigravity to resend the full context uncached. In local logs, cache misses stayed near 10% up to 30 minutes idle, climbed past 50% between 30 and 60 minutes, and reached 96% past 60 minutes.
- **Mid-chat model switches:** Switching between Neon tiers (such as High and XHigh) breaks the cached prefix immediately, and switching off Neon to Helium or Flash can go unnoticed during long threads.
- **Warm context bloat and large pastes:** Growing a chat past 250,000 total tokens risks abrupt cache resets, and pasting 40,000 or more characters into chat bloats context in one turn.
- **Backend routing and thinking regressions:** A Neon request can occasionally resolve to a `-s` variant, downgrade to another model, or produce a long non-tool answer with almost no internal thinking.

`keep-neon-smart` warns you as soon as one of these happens so you can run `/compact`, move large pastes into files, confirm model changes, or double-check a suspicious reply. See [docs/INCIDENTS.md](docs/INCIDENTS.md) for verified community reports of these Antigravity and Neon failure modes and exact coverage boundaries.

### Measured impact

Across 12,183 local steps since Neon launched and 32 paired `agy` runs, acting on these alerts changed session outcomes in four concrete ways:

- **Eliminated multi-hour downgraded runs:** Unintended Helium and Hydrogen steps fell from 26.4% (94 mid-chat switches off Neon) before installing the hook to 0.3% (0 mid-chat switches) afterward. In paired Python tests where every patch passed `pytest`, Helium High left twice as many hidden bugs on held-out audit tests (4/8 vs 2/8, including broken `0644` file permissions and a 16x slowdown). See [docs/BENCHMARK.md](docs/BENCHMARK.md) for the 8-task breakdown, the 30,189-step historical thinking-token study, and reproduction commands.
- **Cut uncached input tokens by 31.9% with proactive `/compact`:** Across 54 live compactions, `/compact` shrank median context by 84% (320,062 to 50,601 tokens) while reading 99% from warm cache. Replaying 9,247 Neon steps with immediate `/compact` at the 250,000-token warning cut bloated turns from 46.9% to 1.3% and saved 47.3 million uncached input tokens.
- **Stopped cold idle resends without blocking `/compact`:** Warning-only mode kept post-idle cache misses near 4.5% because the first turn after a 35-minute break already resends expired history uncached. Compacting while warm avoids that cold resend, and `block_on_cold_resume: true` stops uncompacted prompts after a break while letting `/compact` run and clear the warning.
- **Caught silent truncation on 192 KB pastes:** Pasting over 192,159 bytes in one message caused Antigravity 1.6.4 to drop the prompt tail silently (0/8 tasks completed, burning over 1.2 million tokens per failed turn). The 40,000-character limit flags oversized pastes before you hit that cutoff.

## Quick start

Requirements: Antigravity, Python 3.10 or newer, and macOS, Linux, or WSL (needed for locking files with `fcntl`).

```bash
git clone https://github.com/crdandre/keep-neon-smart.git
cd keep-neon-smart
python3 keep_neon_smart.py --scan --days 7
./install.sh
```

Run `python3 keep_neon_smart.py --scan --days 7` (or pass `--scan-dir PATH`) before installing to audit existing Antigravity and subagent transcripts with anonymized session IDs and zero file writes. `install.sh` atomically merges a `keep-neon-smart` entry into `~/.gemini/config/hooks.json` while keeping all existing user hooks intact. Preview the change with `./install.sh --dry-run` or remove it cleanly with `./install.sh --uninstall`.

## What it checks

| Trigger | Default threshold | Warning action |
| :--- | :--- | :--- |
| **Cold cache likely** | `>= 45,000` tokens after `>= 35` min idle | Run `/compact` before heavy reasoning (can optionally stop the turn). |
| **Mid-chat model switch** | Model or tier change into Neon at `>= 45,000` tokens | Run `/compact` before heavy reasoning (can optionally stop the turn). |
| **Model switched off Neon** | Any prior Neon turn in the chat, next turn on an unallowed non-Neon model (any size) | Reselect Neon if unintended, or open a new chat if it stays off Neon (can stop Turn 1 pre-turn switches and Turn 2+ sticky sessions). |
| **Large paste** | `>= 40,000` pasted characters | Save large dumps to a file instead of pasting directly into chat (can optionally stop the turn). |
| **Cache miss** | `>= 45,000` tokens re-sent uncached | Run `/compact` before your next heavy turn. |
| **Large conversation context** | `>= 250,000` total tokens (warm or cold) | Run `/compact` soon to avoid cache resets. |
| **Unexpected model route** | Suffix `-s` or unexpected model swap on a Neon request | Reselect Neon (open a new chat if it repeats) and double-check output with a second model. |
| **Low or 0-thinking reply** | `< 40` thinking chars on `>= 400` non-tool output tokens, or omitted thinking with `<= 1.05` output-to-content token ratio on `>= 1,600` chars | Double-check the response with a second model. |
| **Non-Neon model (opt-in)** | `warn_on_non_neon_model: true` or `block_on_non_neon_model: true` on any non-Neon turn | Check your model picker or explicit model ID (can optionally stop the turn). |

Cold-cache, context-bloat, and non-Neon warnings fire once per episode (avoiding duplicate pre-turn and post-turn alerts) and reset only after a warm or compacted Neon turn past the 30-minute cooldown. Large-paste and `-s` checks apply to all models, while the Neon-specific checks apply to models matching `neon_model_prefixes`.

## Checking session telemetry

Use `--scan` to audit existing `transcript.jsonl` files across all local Antigravity and subagent sessions without modifying state, and use `--report` to summarize live hook telemetry recorded after installation. Pass `--since YYYY-MM-DD` and `--until YYYY-MM-DD` (inclusive UTC dates) to compare specific date ranges such as before and after a client or backend update:

```bash
python3 keep_neon_smart.py --scan --days 7
python3 keep_neon_smart.py --scan --since 2026-12-23 --until 2026-12-27
python3 keep_neon_smart.py --scan --since 2026-12-28 --until 2026-12-30
python3 keep_neon_smart.py --report --days 7
python3 keep_neon_smart.py --report --days 0
```

Pass `--days 0` to include all recorded turns. Sample 30-day output:

```text
Keep Neon Smart Telemetry Report (~/.local/state/keep-neon-smart/telemetry.jsonl, window=30d)
  Turns logged:       2716
  Models seen:        gemini-4-carbon-high=83, gemini-4-neon-high=1565, gemini-4-neon-xhigh=1058, gemini-helium-xhigh=10
  Cold/high-uncached: 190 (144 >= 45,000 uncached tokens)
  Cold input p50/p95: 166,753 / 457,190
  Thinking p50/p95:   328 / 2,494 chars (visible=1597, omitted=1119, all steps)
  Thinking by model (visible summary chars, all logged steps):
    gemini-4-carbon-high: n=83, visible=65, omitted=18, p50/p95=548 / 3,677 chars
    gemini-4-neon-high: n=1565, visible=782, omitted=783, p50/p95=312 / 1,648 chars
    gemini-4-neon-xhigh: n=1058, visible=749, omitted=309, p50/p95=356 / 3,028 chars
    gemini-helium-xhigh: n=10, visible=1, omitted=9, p50/p95=2,851 / 2,851 chars
  Shadow routes:      0
  Off-Neon switches:  2
  Context bloat hits: 150
  Thinking collapses: 0
```

`--scan` estimates actual `thinking_tokens` across all steps (`output_tokens` minus visible text and tool-call tokens, resolving truncated steps from `transcript_full.jsonl` when present) and separates warm (`< 45,000` uncached) from cold (`>= 45,000` uncached) turns for each model. Both `--scan` and `--report` also print visible `thinking` summary character lengths alongside omitted-summary counts.

Two state files are created automatically under `~/.local/state/keep-neon-smart/`:

- `telemetry.jsonl`: append-only per-turn counts for tokens, cache reads, model names, thinking length, and triggered alerts across all models seen in Antigravity.
- `state.json`: alert cooldown timestamps, active episode flags, the most recent logged step index, and `last_model` for each conversation.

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
  "allowed_non_neon_prefixes": [],
  "warn_on_non_neon_model": false,
  "block_on_non_neon_model": false,
  "block_switch_from_neon": false,
  "block_on_cold_resume": false,
  "block_on_large_paste": false,
  "ledger_path": "~/.local/state/keep-neon-smart/telemetry.jsonl",
  "state_path": "~/.local/state/keep-neon-smart/state.json"
}
```

For standard Neon coding chats, set `"block_switch_from_neon": true` so silent downgrades to Helium, Hydrogen, or Flash stop before executing. Out of the box, `block_switch_from_neon` ships as `false` so Antigravity's built-in Plan-and-Execute mode (which intentionally runs execution blocks on `gemini-helium-high`) and manual switches to Carbon do not stop unexpectedly. Add `"gemini-4-carbon"` to `allowed_non_neon_prefixes` to allow intentional Carbon turns under `"block_switch_from_neon": true`, and Plan-and-Execute users can add `"gemini-helium-high"` so intentional execution blocks pass while `"pro"` redirects to `gemini-helium-tiered-xhigh` still stop or warn. If Antigravity swaps a Neon request to Helium mid-flight on Turn 1, `PostInvocation` flags that reply immediately and `"block_switch_from_neon": true` stops Turn 2 and every subsequent downgraded turn until Neon is restored. Subagents open a fresh `conversationId`, so set `warn_on_non_neon_model` to `true` (paired with `allowed_non_neon_prefixes`) to catch turn-1 Helium or Hydrogen subagents. Set `block_on_non_neon_model` to `true` only when you want to stop every non-Neon turn across all Antigravity projects, including Turn-0 non-Neon chats and Orchestrator. Legacy config keys (`block_on_off_neon_switch` and `allowed_off_neon_prefixes`) remain supported as aliases. Set `max_context_tokens` to `0` to disable the warm-context ceiling, and set `block_on_cold_resume` or `block_on_large_paste` to `true` to stop those pre-turn conditions before execution (explicit `/compact` commands still pass through under `block_on_cold_resume`).

## How it works and limitations

- **Local hook mechanics:** The hook uses only standard Python modules and makes no network calls. It runs on Antigravity `PreInvocation` and `PostInvocation` events, adding roughly 100 to 150 ms per turn across two subprocess calls capped at 5 s each. Each invocation parses `PLANNER_RESPONSE` entries in local `transcript.jsonl` files and returns Antigravity `injectSteps` system instructions that append a one-line footer to that immediate reply only (without repeating on background wakeups). For model-switch warnings, the injected instruction explicitly overrides Antigravity `USER_SETTINGS_CHANGE` notices that tell the model not to mention model changes.
- **Transcript visibility boundary:** `keep-neon-smart` only inspects model names that Antigravity writes to hook payloads and `transcript.jsonl`. It cannot detect hidden server-side model swaps that Antigravity omits from local logs.
- **Outgoing request boundary:** At `PreInvocation` and `PostInvocation`, `keep-neon-smart` inspects reported model IDs to inject warnings or stop turns, and it does not rewrite outgoing request payloads. Main Desktop and CLI chats pass explicit model IDs, whereas Automations, `CreateConversation`, subagents, and workflow files configured with `"pro"` route to `gemini-helium-tiered-xhigh`, so set `inherit` or an explicit Neon ID there.
- **Mechanical telemetry only:** The hook tracks cache, context, routing, and near-zero thinking drops on non-tool answers rather than gradual thinking reductions on warm tool steps, which you can compare across tiers with `--scan` or `--report`. Because a warm, short turn can still contain a logic or math bug, use manual review or a second model when high-stakes verification is needed.
- **Empirical defaults:** Prompt-cache lifetime is managed server-side, so the default cutoffs (`45,000` uncached tokens, `35` idle minutes, `250,000` total tokens) are starting values that you can adjust from your own `--report` history.

## Testing

```bash
pytest
```

## License

MIT
