# Benchmark and Thinking-Token Study

This document covers two reproducible evaluations:

1. **Paired 8-task Python patch benchmark (`benchmarks/`):** Measures when silent off-Neon model switches and oversized pastes produce patches that pass visible `pytest` checks yet still contain hidden defects.
2. **Historical thinking-token audit (`30,189` natural steps, November 26, 2026 to January 2, 2027):** Compares estimated internal thinking tokens across date windows and warm versus cold prompt caches using `keep_neon_smart.py --scan --since ... --until ...` (zero private session text distributed).

## Quick reproduction

Verify the recorded 24-patch evaluation offline in roughly 3 seconds with zero API tokens:

```bash
python3 benchmarks/run_benchmark.py --verify-recorded
```

Re-run fresh live trials against your local `agy` installation (isolated from `~/.local/state/keep-neon-smart/`):

```bash
python3 benchmarks/run_benchmark.py --live
python3 benchmarks/run_benchmark.py --live --tasks t01_atomic_json --include-paste-cliff
```

Audit your own local Antigravity transcripts across date windows for downgrade frequency, uncached token volume, and warm versus cold thinking tokens (read-only, zero file writes):

```bash
python3 keep_neon_smart.py --scan --days 30
python3 keep_neon_smart.py --scan --since 2026-12-23 --until 2026-12-27
python3 keep_neon_smart.py --scan --since 2026-12-28 --until 2026-12-30
python3 keep_neon_smart.py --scan --since 2026-12-31 --until 2027-01-02
```

## Summary across tested conditions (`agy 1.6.4`, January 1, 2027)

Each model received the same buggy `solution.py` module and 3 visible `pytest` cases (`visible_suite.py`) per task, with tool calls disabled so every run returned a single self-contained patch. Patches were then scored against both `visible_suite.py` and a held-out `audit_suite.py` combining specification edge cases with deterministic reproductions from anonymized code review.

| Condition | Model and prompt state | Visible `pytest` | Held-out audit | Hidden bugs (passed visible, failed audit) | Mean uncached input tokens | Median thinking tokens |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `A_protected_neon_xhigh` | `gemini-4-neon-xhigh`, compacted prompt | `8/8` | `6/8` | `2/8` (`25%`) | `10,137` | `39,726` |
| `B_downgraded_helium_high` | `gemini-helium-high`, simulating a silent off-Neon switch | `8/8` | `4/8` | `4/8` (`50%`) | `12,572` | `15,219` |
| `C_cold_uncompacted_neon_xhigh` | `gemini-4-neon-xhigh`, `152,000`-char uncached log prefix (`< 192 KB`) | `8/8` | `7/8` | `1/8` (`12.5%`) | `113,902` | `50,616` |
| `D_oversized_paste_neon_xhigh` | `gemini-4-neon-xhigh`, `260,000`-char single paste (`> 192,159` bytes) | `0/8` | `0/8` | `0/8` (`8/8` truncated before code) | `185,620` (`+ 1.05M` cached) | n/a |

Two practical patterns stand out:

1. **Silent switches to Helium doubled hidden bugs despite green unit tests:** Every patch in conditions A, B, and C passed `visible_suite.py` (`8/8`), so a developer relying on routine unit tests alone would keep all of them. Under `audit_suite.py`, `gemini-helium-high` failed `4/8` tasks (`50%`) versus `2/8` (`25%`) on compacted `gemini-4-neon-xhigh`.
2. **Single-message pastes above 192 KB failed silently:** Crossing `192,159` bytes in one message caused Antigravity `1.6.4` to drop the prompt tail without raising an error (`0/8` tasks completed, over `1.2M` total tokens per turn). Staying below `192 KB` on a single cold turn (`C_cold_uncompacted_neon_xhigh`) preserved accuracy on self-contained tasks while multiplying uncached input tokens by `11.2x` (`113,902` vs `10,137`).

## Per-task breakdown and hidden defects

| Task ID | Module contract | Visible `pytest` (`A` / `B` / `C`) | Held-out audit (`A` Neon / `B` Helium / `C` Cold Neon) and concrete defect |
| :--- | :--- | :--- | :--- |
| `t01_atomic_json` | Atomic JSON dict read-modify-write with rollback safety | `Pass` / `Pass` / `Pass` | **`Pass` / `Fail` / `Pass`:** Helium never restored file permissions after `tempfile.mkstemp` (turning `0644` shared configs into `0600`) and placed the full target filename in the temporary prefix, raising `ENAMETOOLONG` on valid 245-byte filenames. Both Neon arms preserved file modes and used short prefixes. |
| `t02_weighted_logsumexp` | Numerically stable weighted log-sum-exp and responsibilities | `Pass` / `Pass` / `Pass` | **`Pass` / `Pass` / `Pass`:** All three arms handled zero-weight entries, `-inf` inputs, NaN/Inf rejection, and extreme exponent shifts. |
| `t03_sliding_rate_limiter` | Out-of-order sliding-window cost rate limiter | `Pass` / `Pass` / `Pass` | **`Pass` / `Fail` / `Pass`:** Helium re-sliced and summed every event in the active window on each call (`3.9s` to `4.1s` at `25,000` events). Both Neon arms built block-sum or tree indices (`0.14s` to `0.22s`, `17x` to `28x` faster). |
| `t04_weighted_intervals` | Half-open weighted interval coalescing | `Pass` / `Pass` / `Pass` | **`Pass` / `Pass` / `Pass`:** All three arms canceled zero-sum overlaps and merged adjacent equal-weight segments cleanly. |
| `t05_topo_waves` | Lexicographic parallel topological wave scheduler | `Pass` / `Pass` / `Pass` | **`Pass` / `Pass` / `Pass`:** All three arms caught disconnected cycles, deduplicated prerequisites, and sorted every execution wave. |
| `t06_episode_dedup` | Per-conversation episode alert filter with cooldown | `Pass` / `Pass` / `Pass` | **`Pass` / `Pass` / `Pass`:** All three arms isolated recovery state per `(conversation, alert_type)` pair and enforced cooldowns after recovery. |
| `t07_markdown_prose_replace` | Markdown prose character replacement outside CommonMark code | `Pass` / `Pass` / `Pass` | **`Fail` / `Fail` / `Fail`:** Helium and Cold Neon paired unmatched single backticks across separate list items (`"- a ` X\n- b ` X"`), leaving prose unreplaced. Compacted Neon rewrote fenced code indented by 4 spaces inside a numbered list item. |
| `t08_weighted_quantiles` | Exact weighted empirical quantiles with `None` and zero-weight filtering | `Pass` / `Pass` / `Pass` | **`Fail` / `Fail` / `Pass`:** Helium expanded `p=0.10` in binary float and returned `2.0` instead of `1.0` on `1..10` with unit weights. Compacted Neon rounded `0.55 * 100` to `55.00000000000001` and returned `56.0` instead of `55.0` on `1..100`. Cold Neon converted inputs with `Decimal(str(...))` and passed both boundaries. |

## What makes this reproducible (and scope limits)

- **Two-mode verification (`--verify-recorded` and `--live`):** Live LLM decoding is non-deterministic and Antigravity routing changes across releases. Shipping the starter files (`buggy.py`, `visible_suite.py`), audit tests (`audit_suite.py`), and recorded January 1 patches lets anyone verify published numbers offline in 3 seconds or test new `agy` builds with `--live`.
- **Anonymized review converted to deterministic `pytest`:** Candidate patches from conditions A, B, and C were reviewed with model labels masked (`Candidate_1` through `Candidate_3`). Every defect identified in that review was verified in Python and encoded into `audit_suite.py` so offline reproduction requires only Python and `pytest`.
- **Separation from personal session logs:** The `12,183`-step downgrade statistics (`26.4%` to `0.3%`) and `31.9%` warm `/compact` savings in [README.md](../README.md) come from local project transcripts that are not distributed. Run `python3 keep_neon_smart.py --scan --days 30` and `--report` to measure those operational rates on your own machine.
- **Sample size:** Eight paired tasks (`32` total runs across four conditions) provide concrete examples of silent downgrade and paste-truncation failures rather than a large-scale leaderboard.

## Historical thinking-token audit (November 26, 2026 to January 2, 2027)

Auditing `30,189` natural steps across `244` local Antigravity transcripts (excluding `51` synthetic CLI benchmark sessions) separates model-specific thinking shifts from prompt-cache misses. Even when Antigravity omits visible `thinking` summary text, `output_tokens` in `transcript_full.jsonl` includes internal reasoning tokens. Subtracting visible reply and tool-call tokens (characters divided by four) matched exact CLI `thinking_tokens` counts within `0.24%` to `1.60%` across eight calibration runs.

Gemini Neon (High) kept steady reasoning depth through December 27 (`360` median and `2,554` p90 thinking tokens across `2,473` steps), and cold turns (`>= 45,000` uncached tokens) matched warm turns (`693 / 2,457` vs `339 / 2,563`). Starting December 28, Gemini Neon (High) p90 thinking fell `26%` (to `1,888` across `4,313` steps) and reached `1,610` (`-37%`) from December 31 to January 2. Cold turns absorbed the steepest drop, falling `68%` at the median on December 28 to 30 (`693` to `225` tokens) and `86%` on December 31 to January 2 (to `99` tokens).

Gemini Neon (XHigh) followed a separate curve, dipping `41%` in mean thinking after the December 23 client update (`1,312` to `771` tokens). From December 31 to January 2, warm Neon (XHigh) turns recovered to `485` median and `2,866` p90 thinking tokens (`471 / 2,841` overall), whereas cold turns stayed `46%` shallower at p90 (`1,559` tokens). Over the same dates, Gemini Carbon (High) showed zero degradation, rising `19%` in mean thinking tokens (`964` to `1,151`) and `9%` at p90 (`2,805` to `3,071`).

| Model | UTC window | Steps | All steps `p50 / p90` (`mean`) | Warm `< 45k` `p50 / p90` (`n`) | Cold `>= 45k` `p50 / p90` (`n`) |
| :--- | :--- | ---: | :--- | :--- | :--- |
| `gemini-4-neon-high` | `2026-11-26..2026-12-22` *(early baseline)* | `10,309` | `306 / 2,211` (`813`) | `292 / 2,207` (`9,741`) | `589 / 2,364` (`568`) |
| `gemini-4-neon-high` | `2026-12-23..2026-12-27` *(pre-Dec 28)* | `2,473` | `360 / 2,554` (`949`) | `339 / 2,563` (`2,318`) | `693 / 2,457` (`155`) |
| `gemini-4-neon-high` | `2026-12-28..2026-12-30` *(dip window)* | `4,313` | `269 / 1,888` (`726`, `-26%` p90) | `271 / 1,888` (`4,143`) | `225 / 1,425` (`170`, `-68%` p50) |
| `gemini-4-neon-high` | `2026-12-31..2027-01-02` *(hook era)* | `3,117` | `248 / 1,610` (`680`, `-37%` p90) | `257 / 1,666` (`2,982`) | `99 / 987` (`135`, `-86%` p50) |
| `gemini-4-neon-xhigh` | `2026-11-26..2026-12-22` *(early baseline)* | `3,055` | `461 / 3,682` (`1,312`) | `443 / 3,741` (`2,831`) | `792 / 2,748` (`224`) |
| `gemini-4-neon-xhigh` | `2026-12-23..2026-12-27` *(post-v2.43)* | `700` | `372 / 2,025` (`771`, `-41%` mean) | `372 / 2,025` (`680`) | `373 / 1,482` (`20`) |
| `gemini-4-neon-xhigh` | `2026-12-28..2026-12-30` *(dip window)* | `470` | `337 / 2,615` (`995`) | `309 / 2,627` (`436`) | `654 / 2,615` (`34`) |
| `gemini-4-neon-xhigh` | `2026-12-31..2027-01-02` *(hook era)* | `1,305` | `471 / 2,841` (`1,090`) | `485 / 2,866` (`1,239`) | `388 / 1,559` (`66`, `-46%` vs warm p90) |
| `gemini-4-carbon-high` | `2026-11-26..2026-12-22` *(control)* | `2,730` | `293 / 2,805` (`964`) | `287 / 2,742` (`2,574`) | `481 / 3,821` (`156`) |
| `gemini-4-carbon-high` | `2026-12-31..2027-01-02` *(control)* | `1,717` | `387 / 3,071` (`1,151`, `+19%` mean) | `380 / 3,083` (`1,670`) | `523 / 1,845` (`47`) |

Run the same date-window comparison on your own local Antigravity transcripts (pass `--scan-dir` on your interactive session folder if you also ran synthetic `--live` benchmark trials in `~/.gemini/antigravity-cli`):

```bash
python3 keep_neon_smart.py --scan --since 2026-11-26 --until 2026-12-22
python3 keep_neon_smart.py --scan --since 2026-12-23 --until 2026-12-27
python3 keep_neon_smart.py --scan --since 2026-12-28 --until 2026-12-30
python3 keep_neon_smart.py --scan --since 2026-12-31 --until 2027-01-02
```
