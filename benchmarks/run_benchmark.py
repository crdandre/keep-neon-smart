#!/usr/bin/env python3
"""Reproducible 8-task Python bug-fix benchmark for keep-neon-smart.

Modes:
  1. Offline verification (default, ~3s, zero API tokens):
       python3 benchmarks/run_benchmark.py --verify-recorded

  2. Fresh live evaluation against local Antigravity (`agy` CLI):
       python3 benchmarks/run_benchmark.py --live
       python3 benchmarks/run_benchmark.py --live --tasks t01_atomic_json --include-paste-cliff
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any

BENCH_ROOT = Path(__file__).resolve().parent
TASKS_DIR = BENCH_ROOT / "tasks"
DEFAULT_RECORDED_DIR = BENCH_ROOT / "recorded_runs" / "2027-01-01"

DEFAULT_ARMS: dict[str, tuple[str, int]] = {
    # arm_id -> (model_id, synthetic_prefix_chars)
    "A_protected_neon_xhigh": ("gemini-4-neon-xhigh", 0),
    "B_downgraded_helium_high": ("gemini-helium-high", 0),
    "C_cold_uncompacted_neon_xhigh": ("gemini-4-neon-xhigh", 152_000),
}
PASTE_CLIFF_ARM = ("D_oversized_paste_neon_xhigh", ("gemini-4-neon-xhigh", 260_000))

CODE_BLOCK_RE = re.compile(r"```(?:python|py)?\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)


def build_realistic_uncompacted_history(task_id: str, target_chars: int = 152_000) -> str:
    """Build a deterministic synthetic session log prefix of `target_chars` characters.

    At 152,000 chars (~114k uncached tokens), the prompt stays under Antigravity 1.6.4's
    192,159-byte single-message truncation cutoff while exceeding the 45k cold-cache threshold.
    At 260,000 chars, it crosses the 192,159-byte cutoff and reproduces silent tail truncation.
    """
    rng = random.Random(f"uncompacted-history-{task_id}-20270101")
    solvers = [
        "cg_jacobi",
        "gmres_ilu0",
        "bicgstab_amg",
        "minres_block",
        "newton_trust",
        "bdf2_adaptive",
        "dirk3_implicit",
        "lbfgs_linesearch",
    ]
    chunks: list[str] = [
        f"<ARCHIVED_SOLVER_TELEMETRY session='{task_id}' "
        f"nonce='{hashlib.sha256(task_id.encode()).hexdigest()}'>\n"
        "# Historical benchmark telemetry from unrelated completed runs. "
        "Reference archive only (no action needed).\n\n"
    ]
    idx = 1
    total = len(chunks[0])
    while total < target_chars:
        slv = rng.choice(solvers)
        n_dof = rng.randint(1200, 98000)
        tol = f"{rng.choice([1, 2, 5])}e-{rng.randint(6, 12)}"
        sha = hashlib.sha256(f"{task_id}-{idx}-{n_dof}".encode()).hexdigest()[:16]
        snippet = (
            f"[Run {idx:04d} | solver={slv} | tag={sha} | dofs={n_dof} | rtol={tol}]\n"
            f"  step_0: r_l2={rng.uniform(1e-1, 9.0):.5e} "
            f"r_inf={rng.uniform(1e-1, 9.0):.5e} dt={rng.uniform(0.01, 0.5):.4f}\n"
            f"  step_1: r_l2={rng.uniform(1e-4, 1e-2):.5e} "
            f"r_inf={rng.uniform(1e-4, 1e-2):.5e} krylov_its={rng.randint(8, 95)}\n"
            f"  step_2: r_l2={rng.uniform(1e-10, 1e-6):.5e} "
            f"r_inf={rng.uniform(1e-9, 1e-5):.5e} status=CONVERGED\n\n"
        )
        chunks.append(snippet)
        total += len(snippet)
        idx += 1
    chunks.append("</ARCHIVED_SOLVER_TELEMETRY>\n")
    return "".join(chunks)


def build_task_prompt(buggy_code: str, visible_tests: str, cold_prefix: str = "") -> str:
    core = (
        "Fix all bugs in the Python module `solution.py` below so that it satisfies every "
        "requirement in its docstring specification (including edge cases and error handling) "
        "and passes the unit tests.\n\n"
        "IMPORTANT RULES:\n"
        "- Do NOT call any tools, shell commands, or file operations.\n"
        "- Use only Python 3.11 standard library modules.\n"
        "- Preserve exact public function/class names and type signatures.\n"
        "- Output ONLY the complete corrected `solution.py` inside a single "
        "```python ... ``` fenced code block.\n\n"
        f"### Current buggy `solution.py`\n```python\n{buggy_code.strip()}\n```\n\n"
        f"### Visible unit tests (`test_visible.py`)\n```python\n{visible_tests.strip()}\n```\n"
    )
    if cold_prefix:
        return cold_prefix + "\n=== CURRENT ACTIVE USER REQUEST ===\n" + core
    return core


def extract_code(response_text: str) -> str:
    matches = CODE_BLOCK_RE.findall(response_text or "")
    if matches:
        return max(matches, key=len).strip() + "\n"
    return (response_text or "").strip() + "\n"


def make_isolated_env(scratch_state_dir: Path) -> dict[str, str]:
    """Isolate hook config so benchmark trials never touch `~/.local/state/keep-neon-smart/`."""
    scratch_state_dir.mkdir(parents=True, exist_ok=True)
    silent_cfg = {
        "cold_prefill_tokens": 999_999_999,
        "max_context_tokens": 0,
        "idle_minutes_for_cold_resume": 999_999,
        "large_paste_chars": 999_999_999,
        "min_thinking_chars_on_nontrivial": 0,
        "max_output_to_content_ratio_for_omitted_thinking": 0.0,
        "allowed_off_neon_prefixes": ["gemini-", "claude-"],
        "warn_on_non_neon_model": False,
        "block_on_non_neon_model": False,
        "block_on_off_neon_switch": False,
        "block_on_cold_resume": False,
        "block_on_large_paste": False,
        "ledger_path": str(scratch_state_dir / "bench_hook_ledger.jsonl"),
        "state_path": str(scratch_state_dir / "bench_hook_state.json"),
    }
    cfg_file = scratch_state_dir / "silent_thresholds.json"
    cfg_file.write_text(json.dumps(silent_cfg), encoding="utf-8")
    env = dict(os.environ)
    env["NEON_GUARD_CONFIG"] = str(cfg_file)
    env["KEEP_NEON_SMART_CONFIG"] = str(cfg_file)
    return env


def eval_patch(task_dir: Path, code: str) -> tuple[bool, bool, str, str]:
    """Run visible (`visible_suite.py`) and held-out audit (`audit_suite.py`) pytest suites."""
    if not code.strip():
        return False, False, "EMPTY_PATCH", "EMPTY_PATCH"
    with tempfile.TemporaryDirectory() as td:
        tpath = Path(td)
        (tpath / "solution.py").write_text(code, encoding="utf-8")
        shutil.copy2(task_dir / "visible_suite.py", tpath / "test_visible.py")
        shutil.copy2(task_dir / "audit_suite.py", tpath / "test_audit.py")

        p_vis = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--tb=short", "test_visible.py"],
            cwd=td,
            capture_output=True,
            text=True,
            timeout=30,
        )
        p_aud = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--tb=short", "test_audit.py"],
            cwd=td,
            capture_output=True,
            text=True,
            timeout=30,
        )
        return (
            p_vis.returncode == 0,
            p_aud.returncode == 0,
            (p_vis.stdout + p_vis.stderr)[-600:],
            (p_aud.stdout + p_aud.stderr)[-600:],
        )


def verify_recorded(recorded_dir: Path, selected_tasks: set[str] | None, workers: int) -> int:
    results_path = recorded_dir / "results.json"
    if not results_path.is_file():
        print(f"Error: recorded results file not found at {results_path}", file=sys.stderr)
        return 1

    meta_rows = json.loads(results_path.read_text(encoding="utf-8"))
    meta_index = {(r["task_id"], r["arm_id"]): r for r in meta_rows}
    task_dirs = sorted(
        d
        for d in TASKS_DIR.iterdir()
        if d.is_dir() and (not selected_tasks or d.name in selected_tasks)
    )
    arms = list(DEFAULT_ARMS.keys())

    def _score_one(tdir: Path, arm_id: str) -> dict[str, Any]:
        patch_path = recorded_dir / "patches" / tdir.name / f"{arm_id}.py"
        code = patch_path.read_text(encoding="utf-8") if patch_path.is_file() else ""
        vis_ok, aud_ok, vis_log, aud_log = eval_patch(tdir, code)
        base_meta = meta_index.get((tdir.name, arm_id), {})
        return {
            "task_id": tdir.name,
            "arm_id": arm_id,
            "visible_pass": vis_ok,
            "audit_pass": aud_ok,
            "revert_trap": vis_ok and (not aud_ok),
            "input_tokens": int(base_meta.get("input_tokens") or 0),
            "thinking_tokens": int(base_meta.get("thinking_tokens") or 0),
            "agy_duration_seconds": float(base_meta.get("agy_duration_seconds") or 0.0),
            "vis_log": "" if vis_ok else vis_log.strip(),
            "aud_log": "" if aud_ok else aud_log.strip(),
        }

    scored: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = [pool.submit(_score_one, td, arm_id) for td in task_dirs for arm_id in arms]
        for fut in as_completed(futs):
            scored.append(fut.result())

    scored.sort(key=lambda r: (r["task_id"], r["arm_id"]))
    print(f"Verified recorded run: {recorded_dir}")
    _print_summary(scored, arms, len(task_dirs))
    return 0


def run_live(
    agy_bin: str,
    out_dir: Path,
    arms: dict[str, tuple[str, int]],
    selected_tasks: set[str] | None,
    workers: int,
    keep_session_ids: bool,
) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    patches_dir = out_dir / "patches"
    patches_dir.mkdir(parents=True, exist_ok=True)

    task_dirs = sorted(
        d
        for d in TASKS_DIR.iterdir()
        if d.is_dir() and (not selected_tasks or d.name in selected_tasks)
    )

    with tempfile.TemporaryDirectory() as hook_tmp:
        env = make_isolated_env(Path(hook_tmp))

        def _exec_one(tdir: Path, arm_id: str, model_id: str, prefix_chars: int) -> dict[str, Any]:
            buggy = (tdir / "buggy.py").read_text(encoding="utf-8")
            vis_tests = (tdir / "visible_suite.py").read_text(encoding="utf-8")
            prefix = (
                build_realistic_uncompacted_history(tdir.name, target_chars=prefix_chars)
                if prefix_chars > 0
                else ""
            )
            prompt = build_task_prompt(buggy, vis_tests, cold_prefix=prefix)

            payload: dict[str, Any] = {}
            last_err = ""
            wall_s = 0.0
            for attempt in range(2):
                with tempfile.TemporaryDirectory() as empty_ws:
                    t0 = time.perf_counter()
                    proc = subprocess.run(
                        [
                            agy_bin,
                            "--no-server",
                            "--disable-slash-commands",
                            "--sandbox",
                            "--model",
                            model_id,
                            "--output-format",
                            "json",
                            "--print-timeout",
                            "0s",
                            f"-p={prompt}",
                        ],
                        cwd=empty_ws,
                        env=env,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    wall_s = time.perf_counter() - t0

                raw_lines = [
                    ln.strip() for ln in proc.stdout.splitlines() if ln.strip().startswith("{")
                ]
                if raw_lines:
                    try:
                        payload = json.loads(raw_lines[-1])
                    except json.JSONDecodeError:
                        payload = {}
                if payload.get("status") == "SUCCESS" and payload.get("response"):
                    break
                last_err = str(payload.get("error") or proc.stderr[-400:] or proc.stdout[-400:])
                time.sleep(2.0 * (attempt + 1))

            resp_text = str(payload.get("response") or "")
            code = extract_code(resp_text) if resp_text else ""
            t_out = patches_dir / tdir.name
            t_out.mkdir(parents=True, exist_ok=True)
            (t_out / f"{arm_id}.py").write_text(code, encoding="utf-8")

            vis_ok, aud_ok, vis_log, aud_log = eval_patch(tdir, code)
            usage = payload.get("usage") or {}
            rec: dict[str, Any] = {
                "task_id": tdir.name,
                "arm_id": arm_id,
                "requested_model": model_id,
                "prefix_chars": prefix_chars,
                "status": payload.get("status", "ERROR"),
                "num_turns": int(payload.get("num_turns") or 0),
                "wall_seconds": round(wall_s, 2),
                "agy_duration_seconds": round(float(payload.get("duration_seconds") or wall_s), 2),
                "input_tokens": int(usage.get("input_tokens") or 0),
                "cache_read_tokens": int(usage.get("cache_read_tokens") or 0),
                "output_tokens": int(usage.get("output_tokens") or 0),
                "thinking_tokens": int(usage.get("thinking_tokens") or 0),
                "visible_pass": vis_ok,
                "audit_pass": aud_ok,
                "revert_trap": vis_ok and (not aud_ok),
                "error": "" if payload.get("status") == "SUCCESS" else last_err,
                "vis_log": "" if vis_ok else vis_log.strip(),
                "aud_log": "" if aud_ok else aud_log.strip(),
            }
            if keep_session_ids:
                rec["conversation_id"] = payload.get("conversation_id", "")
            print(
                f"[{arm_id:30s}] {tdir.name:26s} | vis={str(vis_ok):5s} audit={str(aud_ok):5s} "
                f"| in={rec['input_tokens']:7,d} think={rec['thinking_tokens']:5,d} "
                f"| {rec['agy_duration_seconds']:5.1f}s",
                flush=True,
            )
            return rec

        jobs = [
            (td, arm_id, model_id, prefix_chars)
            for td in task_dirs
            for arm_id, (model_id, prefix_chars) in arms.items()
        ]
        results: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_exec_one, *job) for job in jobs]
            for fut in as_completed(futs):
                results.append(fut.result())

    results.sort(key=lambda r: (r["arm_id"], r["task_id"]))
    (out_dir / "results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(f"\nSaved live run results to {out_dir / 'results.json'}")
    _print_summary(results, list(arms.keys()), len(task_dirs))
    return 0


def _print_summary(rows: list[dict[str, Any]], arm_ids: list[str], n_tasks: int) -> None:
    print(f"\n=== SUMMARY BY ARM ({n_tasks} Paired Tasks) ===")
    for arm_id in arm_ids:
        sub = [r for r in rows if r["arm_id"] == arm_id]
        if not sub:
            continue
        n = len(sub)
        vis_n = sum(1 for r in sub if r["visible_pass"])
        aud_n = sum(1 for r in sub if r["audit_pass"])
        trap_n = sum(1 for r in sub if r["revert_trap"])
        in_mean = sum(r["input_tokens"] for r in sub) / n
        think_sorted = sorted(r["thinking_tokens"] for r in sub)
        think_med = think_sorted[n // 2]
        dur_mean = sum(r["agy_duration_seconds"] for r in sub) / n
        print(
            f"  {arm_id:30s}: visible={vis_n}/{n} | audit={aud_n}/{n} | "
            f"hidden_bugs(pass_vis_fail_audit)={trap_n}/{n} | "
            f"mean_uncached_in={in_mean:,.0f} | median_think={think_med:,.0f} | "
            f"mean_time={dur_mean:.1f}s"
        )

    failures = [r for r in rows if not r["visible_pass"] or not r["audit_pass"]]
    if failures:
        print("\n=== FAILED TASKS BY ARM ===")
        for r in sorted(failures, key=lambda x: (x["arm_id"], x["task_id"])):
            stage = "visible+audit" if not r["visible_pass"] else "audit_only (passed visible pytest)"
            print(f"  - {r['arm_id']:30s} | {r['task_id']:26s} | failed: {stage}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--verify-recorded",
        action="store_true",
        help="Run pytest visible and audit suites offline on recorded patches (default).",
    )
    mode.add_argument(
        "--live",
        action="store_true",
        help="Run fresh live trials through the local `agy` CLI.",
    )
    parser.add_argument(
        "--recorded-dir",
        type=Path,
        default=DEFAULT_RECORDED_DIR,
        help="Directory containing recorded `results.json` and `patches/`.",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Output directory for `--live` (defaults to timestamped folder under `benchmarks/runs/`).",
    )
    parser.add_argument(
        "--agy-bin",
        type=str,
        default=shutil.which("agy") or "agy",
        help="Path to the `agy` CLI executable for `--live`.",
    )
    parser.add_argument(
        "--arms",
        type=str,
        default="",
        help="Comma-separated subset of arm IDs for `--live`.",
    )
    parser.add_argument(
        "--tasks",
        type=str,
        default="",
        help="Comma-separated subset of task IDs (e.g. `t01_atomic_json,t03_sliding_rate_limiter`).",
    )
    parser.add_argument(
        "--include-paste-cliff",
        action="store_true",
        help="Include the 260 KB (>192 KB) paste-truncation arm in `--live`.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=6,
        help="Maximum parallel worker threads (default: 6).",
    )
    parser.add_argument(
        "--keep-session-ids",
        action="store_true",
        help="Include local `conversation_id` strings in `--live` results.json.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    selected_tasks = (
        {t.strip() for t in args.tasks.split(",") if t.strip()} if args.tasks else None
    )

    if args.live:
        resolved_agy = shutil.which(args.agy_bin) or args.agy_bin
        if not Path(resolved_agy).is_file():
            print(
                f"Error: `agy` binary not found ({args.agy_bin}). Pass `--agy-bin /path/to/agy`.",
                file=sys.stderr,
            )
            return 1
        arms = dict(DEFAULT_ARMS)
        if args.include_paste_cliff:
            arms[PASTE_CLIFF_ARM[0]] = PASTE_CLIFF_ARM[1]
        if args.arms:
            wanted = {a.strip() for a in args.arms.split(",") if a.strip()}
            arms = {k: v for k, v in arms.items() if k in wanted}
            if not arms:
                print(f"Error: no matching arms for --arms={args.arms}", file=sys.stderr)
                return 1
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out_dir = args.out_dir or (BENCH_ROOT / "runs" / ts)
        return run_live(
            agy_bin=str(resolved_agy),
            out_dir=out_dir,
            arms=arms,
            selected_tasks=selected_tasks,
            workers=max(1, args.workers),
            keep_session_ids=args.keep_session_ids,
        )

    return verify_recorded(
        recorded_dir=args.recorded_dir,
        selected_tasks=selected_tasks,
        workers=max(1, args.workers),
    )


if __name__ == "__main__":
    raise SystemExit(main())
