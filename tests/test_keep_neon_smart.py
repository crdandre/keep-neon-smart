"""Unit tests for keep_neon_smart.py PreInvocation, PostInvocation, CLI, and reporting."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
HOOK_PATH = REPO_ROOT / "keep_neon_smart.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("keep_neon_smart", HOOK_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["keep_neon_smart"] = mod
    spec.loader.exec_module(mod)
    return mod


def _base_cfg(tmp_path: Path) -> dict:
    return {
        "cold_prefill_tokens": 45000,
        "idle_minutes_for_cold_resume": 35,
        "large_paste_chars": 40000,
        "min_thinking_chars_on_nontrivial": 40,
        "min_output_tokens_for_thinking_check": 400,
        "alert_cooldown_minutes": 30,
        "shadow_model_suffixes": ["-s"],
        "neon_model_prefixes": ["gemini-4-neon"],
        "block_on_cold_resume": False,
        "block_on_large_paste": False,
        "ledger_path": str(tmp_path / "telemetry.jsonl"),
        "state_path": str(tmp_path / "state.json"),
    }


def _write_transcript(path: Path, entries: list[dict]) -> None:
    path.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")


def test_real_redacted_antigravity_payload_healthy_warm_turn(tmp_path: Path) -> None:
    """Fixture mirrors live Antigravity transcript.jsonl PLANNER_RESPONSE schema."""
    mod = _load_module()
    cfg = _base_cfg(tmp_path)
    now = datetime(2026, 12, 30, 23, 5, tzinfo=timezone.utc)
    tx = tmp_path / "transcript.jsonl"
    _write_transcript(
        tx,
        [
            {
                "step_index": 0,
                "source": "USER_EXPLICIT",
                "type": "USER_INPUT",
                "status": "DONE",
                "created_at": "2026-12-30T23:04:24Z",
                "content": "Short question",
            },
            {
                "step_index": 1,
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "status": "DONE",
                "created_at": "2026-12-30T23:04:30Z",
                "model": "gemini-4-neon-high",
                "input_tokens": 2545,
                "cache_read_tokens": 72830,
                "output_tokens": 1200,
                "thinking": "Checked all edge cases carefully before replying." * 4,
            },
        ],
    )

    pre = mod.handle_pre_invocation(
        {
            "hookEventName": "PreInvocation",
            "conversationId": "c1",
            "modelName": "gemini-4-neon-high",
            "lastUserInput": "Short follow-up",
            "transcriptPath": str(tx),
        },
        cfg,
        now,
    )
    assert pre == {}

    post = mod.handle_post_invocation(
        {
            "hookEventName": "PostInvocation",
            "conversationId": "c1",
            "modelName": "gemini-4-neon-high",
            "transcriptPath": str(tx),
        },
        cfg,
        now,
    )
    assert post == {}
    rows = [json.loads(line) for line in (tmp_path / "telemetry.jsonl").read_text().splitlines()]
    assert len(rows) == 1
    assert rows[0]["total_context"] == 75375
    assert rows[0]["is_cold"] is False
    assert rows[0]["alerts"] == []


def test_step_zero_is_deduplicated_and_not_coerced_to_minus_one(tmp_path: Path) -> None:
    mod = _load_module()
    cfg = _base_cfg(tmp_path)
    now = datetime(2026, 12, 30, 20, 0, tzinfo=timezone.utc)
    tx = tmp_path / "transcript.jsonl"
    _write_transcript(
        tx,
        [
            {
                "step_index": 0,
                "type": "PLANNER_RESPONSE",
                "created_at": now.isoformat(),
                "model": "gemini-4-neon-high",
                "input_tokens": 10000,
                "cache_read_tokens": 0,
                "output_tokens": 300,
                "thinking": "Short healthy plan." * 4,
            }
        ],
    )
    ev = {
        "hookEventName": "PostInvocation",
        "conversationId": "c-zero",
        "modelName": "gemini-4-neon-high",
        "transcriptPath": str(tx),
    }
    mod.handle_post_invocation(ev, cfg, now)
    mod.handle_post_invocation(ev, cfg, now + timedelta(seconds=5))
    rows = [json.loads(line) for line in (tmp_path / "telemetry.jsonl").read_text().splitlines()]
    assert len(rows) == 1
    assert rows[0]["step_index"] == 0


def test_near_cold_high_uncached_turn_triggers_and_missing_thinking_does_not_false_trigger(tmp_path: Path) -> None:
    mod = _load_module()
    cfg = _base_cfg(tmp_path)
    now = datetime(2026, 12, 30, 21, 0, tzinfo=timezone.utc)
    tx = tmp_path / "transcript.jsonl"
    _write_transcript(
        tx,
        [
            {
                "step_index": 8,
                "type": "PLANNER_RESPONSE",
                "created_at": now.isoformat(),
                "model": "gemini-4-neon-high",
                "input_tokens": 60000,
                "cache_read_tokens": 100,
                "output_tokens": 1000,
                # Omit 'thinking' key entirely: unknown telemetry must not trigger thinking_collapse.
            }
        ],
    )
    res = mod.handle_post_invocation(
        {
            "hookEventName": "PostInvocation",
            "conversationId": "c-nearcold",
            "modelName": "gemini-4-neon-high",
            "transcriptPath": str(tx),
        },
        cfg,
        now,
    )
    msg = res["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "[Keep Neon Smart]" in msg
    assert "High uncached prefill" in msg
    assert "second model" not in msg
    assert "Tier 2" not in msg
    assert "Thinking collapse" not in msg
    rows = [json.loads(line) for line in (tmp_path / "telemetry.jsonl").read_text().splitlines()]
    assert rows[0]["is_cold"] is True
    assert rows[0]["thinking_chars"] is None
    assert rows[0]["alerts"] == ["cold_prefill_cliff"]


def test_pre_invocation_warns_once_within_cooldown_and_re_alerts_after_expiry(tmp_path: Path) -> None:
    mod = _load_module()
    cfg = _base_cfg(tmp_path)
    now = datetime(2026, 12, 30, 20, 30, tzinfo=timezone.utc)
    tx = tmp_path / "transcript.jsonl"
    _write_transcript(
        tx,
        [
            {
                "step_index": 12,
                "type": "PLANNER_RESPONSE",
                "created_at": (now - timedelta(minutes=40)).isoformat(),
                "model": "gemini-4-neon-high",
                "input_tokens": 2500,
                "cache_read_tokens": 70000,
                "output_tokens": 900,
                "thinking": "Detailed reasoning block." * 5,
            }
        ],
    )
    ev = {
        "hookEventName": "PreInvocation",
        "conversationId": "c2",
        "modelName": "gemini-4-neon-high",
        "lastUserInput": "x" * 42000,
        "transcriptPath": str(tx),
    }
    first = mod.handle_pre_invocation(ev, cfg, now)
    step = first["injectSteps"][0]["systemMessage"]
    msg = step["systemMessage"]
    assert "[Keep Neon Smart]" in msg
    assert "Oversized inline prompt" in msg
    assert "Cold resume risk" in msg
    assert "second model" not in msg
    assert step["metadata"]["source"] == "keep-neon-smart"
    # Antigravity protobuf schema requires map<string, string> for metadata (no list values).
    assert all(isinstance(k, str) and isinstance(v, str) for k, v in step["metadata"].items())
    assert "cold_resume_risk:" in step["metadata"]["alerts"]

    # Within cooldown: deduplicated.
    assert mod.handle_pre_invocation(ev, cfg, now + timedelta(minutes=5)) == {}

    # After 30-minute cooldown: re-alerts cleanly.
    later = mod.handle_pre_invocation(ev, cfg, now + timedelta(minutes=35))
    assert "Cold resume risk" in later["injectSteps"][0]["systemMessage"]["systemMessage"]


def test_pre_invocation_stays_silent_on_short_idle_and_flags_mid_chat_model_switch(tmp_path: Path) -> None:
    mod = _load_module()
    cfg = _base_cfg(tmp_path)
    now = datetime(2026, 12, 31, 22, 42, tzinfo=timezone.utc)
    tx = tmp_path / "transcript.jsonl"
    _write_transcript(
        tx,
        [
            {
                "step_index": 20,
                "type": "PLANNER_RESPONSE",
                "created_at": (now - timedelta(minutes=15)).isoformat(),
                "model": "gemini-4-neon-high",
                "input_tokens": 2600,
                "cache_read_tokens": 135000,
                "output_tokens": 800,
                "thinking": "Detailed reasoning block." * 4,
            }
        ],
    )

    # 15m idle (< 35m threshold) on the same model stays silent.
    same_model = mod.handle_pre_invocation(
        {
            "hookEventName": "PreInvocation",
            "conversationId": "c-switch",
            "modelName": "gemini-4-neon-high",
            "lastUserInput": "Short follow-up",
            "transcriptPath": str(tx),
        },
        cfg,
        now,
    )
    assert same_model == {}

    # Mid-chat tier switch (high -> xhigh) warns before the guaranteed cold prefill.
    switched = mod.handle_pre_invocation(
        {
            "hookEventName": "PreInvocation",
            "conversationId": "c-switch",
            "modelName": "gemini-4-neon-xhigh",
            "lastUserInput": "Short follow-up",
            "transcriptPath": str(tx),
        },
        cfg,
        now,
    )
    msg = switched["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "Mid-chat model switch" in msg
    assert "gemini-4-neon-high to gemini-4-neon-xhigh" in msg
    assert "Run /compact" in msg
    assert "second model" not in msg

    # Benign truncated previous model name or switch away from Neon must not false-trigger.
    assert mod.is_model_switch_cold("gemini-4-neon", "gemini-4-neon-high", cfg) is False
    assert mod.is_model_switch_cold("gemini-4-neon-high", "gemini-helium-xhigh", cfg) is False
    assert mod.is_model_switch_cold("gemini-helium-xhigh", "gemini-4-neon-high", cfg) is True


def test_blocking_cannot_be_bypassed_by_retry(tmp_path: Path) -> None:
    mod = _load_module()
    cfg = _base_cfg(tmp_path)
    cfg["block_on_large_paste"] = True
    now = datetime(2026, 12, 30, 21, 5, tzinfo=timezone.utc)
    ev = {
        "hookEventName": "PreInvocation",
        "conversationId": "c4",
        "modelName": "gemini-4-neon-high",
        "lastUserInput": "a" * 50000,
        "transcriptPath": str(tmp_path / "missing.jsonl"),
    }
    first = mod.handle_pre_invocation(ev, cfg, now)
    second = mod.handle_pre_invocation(ev, cfg, now + timedelta(seconds=10))
    assert first["terminationBehavior"] == "terminate"
    assert second["terminationBehavior"] == "terminate"


def test_post_invocation_flags_shadow_route_and_thinking_collapse_and_skips_benign_truncation(tmp_path: Path) -> None:
    mod = _load_module()
    cfg = _base_cfg(tmp_path)
    assert mod.is_shadow_route("gemini-4-neon-s", "gemini-4-neon-xhigh", cfg) is True
    assert mod.is_shadow_route("gemini-4-neon", "gemini-4-neon-high", cfg) is False
    assert mod.is_shadow_route("gemini-helium-high", "orchestrator-neon", cfg) is False

    now = datetime(2026, 12, 30, 21, 0, tzinfo=timezone.utc)
    tx = tmp_path / "transcript.jsonl"
    _write_transcript(
        tx,
        [
            {
                "step_index": 22,
                "type": "PLANNER_RESPONSE",
                "created_at": now.isoformat(),
                "model": "gemini-4-neon-s",
                "input_tokens": 68000,
                "cache_read_tokens": 0,
                "output_tokens": 1100,
                "thinking": "",
            }
        ],
    )
    res = mod.handle_post_invocation(
        {
            "hookEventName": "PostInvocation",
            "conversationId": "c3",
            "modelName": "gemini-4-neon-xhigh",
            "transcriptPath": str(tx),
        },
        cfg,
        now,
    )
    msg = res["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "Shadow or unexpected model route" in msg
    assert "High uncached prefill" in msg
    assert "Thinking collapse" in msg
    assert "Tier 2" not in msg
    assert mod.print_report(cfg, days=7) == 0


def test_cli_stdin_and_report_smoke(tmp_path: Path) -> None:
    cfg_path = tmp_path / "thresholds.json"
    cfg = _base_cfg(tmp_path)
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")

    payload = json.dumps(
        {
            "hookEventName": "PreInvocation",
            "conversationId": "cli-test",
            "modelName": "gemini-4-neon-high",
            "lastUserInput": "short prompt",
            "transcriptPath": str(tmp_path / "missing.jsonl"),
        }
    )
    proc = subprocess.run(
        [sys.executable, str(HOOK_PATH), "--config", str(cfg_path)],
        input=payload,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == {}

    rep = subprocess.run(
        [sys.executable, str(HOOK_PATH), "--config", str(cfg_path), "--report", "--days", "7"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert rep.returncode == 0, rep.stderr
    assert "No telemetry recorded yet" in rep.stdout
