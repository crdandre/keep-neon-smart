# Benchmark and Reproducibility Guide

This benchmark measures when Antigravity failure modes produce code patches that pass visible unit tests (`pytest`) yet still contain defects that require a follow-up revision or revert. All 8 Python tasks, held-out audit assertions, and recorded January 1, 2027 outputs (`agy 1.6.4`) live under `benchmarks/` with zero private session data.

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

Audit your own local Antigravity transcripts for real-world downgrade frequency and uncached token volume (read-only, zero file writes):

```bash
python3 keep_neon_smart.py --scan --days 30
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
