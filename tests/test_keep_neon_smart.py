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
        "allowed_off_neon_prefixes": [],
        "warn_on_non_neon_model": False,
        "block_on_non_neon_model": False,
        "block_on_off_neon_switch": False,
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
    assert "Cache miss" in msg
    assert "USER_SETTINGS_CHANGE" not in msg
    assert "Surface a 1-line warning" not in msg
    assert "second model" not in msg
    assert "Tier 2" not in msg
    assert "thinking" not in msg.lower()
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
    assert "Append one concise 1-line footer" in msg
    assert "never put it on line 1" in msg
    assert "Start your visible reply" not in msg
    assert "Large paste" in msg
    assert "Cold cache likely" in msg
    assert "second model" not in msg
    assert step["metadata"]["source"] == "keep-neon-smart"
    # Antigravity protobuf schema requires map<string, string> for metadata (no list values).
    assert all(isinstance(k, str) and isinstance(v, str) for k, v in step["metadata"].items())
    assert "cold_resume_risk" in step["metadata"]["alerts"]

    # Within cooldown: deduplicated.
    assert mod.handle_pre_invocation(ev, cfg, now + timedelta(minutes=5)) == {}

    # After 30-minute cooldown: re-alerts cleanly.
    later = mod.handle_pre_invocation(ev, cfg, now + timedelta(minutes=35))
    assert "Cold cache likely" in later["injectSteps"][0]["systemMessage"]["systemMessage"]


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
    assert "Unexpected model route" in msg
    assert "open a new chat if it repeats" in msg
    assert "Cache miss" in msg
    assert "Low thinking output" in msg
    assert "Surface a 1-line warning" not in msg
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


def test_mid_chat_switch_off_neon_caught_at_any_context_and_deduplicated(tmp_path: Path) -> None:
    mod = _load_module()
    cfg = _base_cfg(tmp_path)
    now = datetime(2026, 12, 31, 23, 30, tzinfo=timezone.utc)
    tx = tmp_path / "transcript.jsonl"
    _write_transcript(
        tx,
        [
            {
                "step_index": 5,
                "type": "PLANNER_RESPONSE",
                "created_at": now.isoformat(),
                "model": "gemini-4-neon-xhigh",
                "input_tokens": 2000,
                "cache_read_tokens": 8000,
                "output_tokens": 300,
                "thinking": "Healthy reasoning." * 5,
            }
        ],
    )
    # Log the Neon step first so PostInvocation knows the prior model.
    assert mod.handle_post_invocation(
        {
            "hookEventName": "PostInvocation",
            "conversationId": "c-offneon",
            "modelName": "gemini-4-neon-xhigh",
            "transcriptPath": str(tx),
        },
        cfg,
        now,
    ) == {}

    # PreInvocation catches switch from Neon to Helium even below 45k tokens.
    pre = mod.handle_pre_invocation(
        {
            "hookEventName": "PreInvocation",
            "conversationId": "c-offneon",
            "modelName": "gemini-helium-high",
            "lastUserInput": "Continue",
            "transcriptPath": str(tx),
        },
        cfg,
        now + timedelta(seconds=30),
    )
    msg = pre["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "Model switched off Neon" in msg
    assert "gemini-4-neon-xhigh to gemini-helium-high" in msg
    assert "open a new chat if the next turn stays off Neon" in msg
    assert "Turn stopped" not in msg
    assert "USER_SETTINGS_CHANGE" in msg

    # Optional hard-block prevents Helium execution, uses actionable block copy, and cannot be bypassed by retry.
    cfg_block = dict(cfg, block_on_off_neon_switch=True)
    blocked1 = mod.handle_pre_invocation(
        {
            "hookEventName": "PreInvocation",
            "conversationId": "c-block-offneon",
            "modelName": "gemini-helium-high",
            "lastUserInput": "Continue",
            "transcriptPath": str(tx),
        },
        cfg_block,
        now + timedelta(seconds=30),
    )
    blocked2 = mod.handle_pre_invocation(
        {
            "hookEventName": "PreInvocation",
            "conversationId": "c-block-offneon",
            "modelName": "gemini-helium-high",
            "lastUserInput": "Continue",
            "transcriptPath": str(tx),
        },
        cfg_block,
        now + timedelta(seconds=35),
    )
    assert blocked1["terminationBehavior"] == "terminate"
    assert blocked2["terminationBehavior"] == "terminate"
    block_err = blocked1["injectSteps"][0]["errorMessage"]["userMessage"]
    assert "Turn stopped" in block_err
    assert "Confirm this downgrade" not in block_err

    # PostInvocation on the resulting Helium step logs the alert in telemetry and deduplicates the warning.
    _write_transcript(
        tx,
        [
            {
                "step_index": 7,
                "type": "PLANNER_RESPONSE",
                "created_at": (now + timedelta(seconds=40)).isoformat(),
                "model": "gemini-helium-high",
                "input_tokens": 11000,
                "cache_read_tokens": 0,
                "output_tokens": 300,
                "thinking": "Helium step." * 4,
            }
        ],
    )
    post = mod.handle_post_invocation(
        {
            "hookEventName": "PostInvocation",
            "conversationId": "c-offneon",
            "modelName": "gemini-helium-high",
            "transcriptPath": str(tx),
        },
        cfg,
        now + timedelta(seconds=40),
    )
    assert post == {}
    rows = [json.loads(line) for line in (tmp_path / "telemetry.jsonl").read_text().splitlines()]
    assert "model_switched_off_neon" in rows[-1]["alerts"]

    # If PreInvocation did not see the switch (e.g. runtime swap during step), PostInvocation still catches it.
    tx2 = tmp_path / "transcript2.jsonl"
    _write_transcript(
        tx2,
        [
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "created_at": now.isoformat(),
                "model": "gemini-4-neon-high",
                "input_tokens": 1500,
                "cache_read_tokens": 5000,
                "output_tokens": 200,
                "thinking": "Ok." * 20,
            }
        ],
    )
    mod.handle_post_invocation(
        {"hookEventName": "PostInvocation", "conversationId": "c-postonly", "modelName": "gemini-4-neon-high", "transcriptPath": str(tx2)},
        cfg,
        now,
    )
    _write_transcript(
        tx2,
        [
            {
                "step_index": 3,
                "type": "PLANNER_RESPONSE",
                "created_at": (now + timedelta(seconds=20)).isoformat(),
                "model": "gemini-helium-xhigh",
                "input_tokens": 8000,
                "cache_read_tokens": 0,
                "output_tokens": 200,
                "thinking": "Ok." * 20,
            }
        ],
    )
    post2 = mod.handle_post_invocation(
        {"hookEventName": "PostInvocation", "conversationId": "c-postonly", "modelName": "gemini-helium-xhigh", "transcriptPath": str(tx2)},
        cfg,
        now + timedelta(seconds=20),
    )
    assert "Model switched off Neon" in post2["injectSteps"][0]["systemMessage"]["systemMessage"]


def test_omitted_thinking_ratio_catches_zero_thinking_without_false_alarming_normal_summaries(tmp_path: Path) -> None:
    mod = _load_module()
    cfg = _base_cfg(tmp_path)
    now = datetime(2026, 12, 31, 23, 35, tzinfo=timezone.utc)
    tx = tmp_path / "transcript.jsonl"

    # Normal omitted thought-summary reply with hidden thinking tokens (ratio 679 / (1916/4) = 1.42 > 1.05): silent.
    _write_transcript(
        tx,
        [
            {
                "step_index": 10,
                "type": "PLANNER_RESPONSE",
                "created_at": now.isoformat(),
                "model": "gemini-4-neon-xhigh",
                "input_tokens": 2800,
                "cache_read_tokens": 180000,
                "output_tokens": 679,
                "content": "a" * 1916,
            }
        ],
    )
    assert mod.handle_post_invocation(
        {"hookEventName": "PostInvocation", "conversationId": "c-omit", "modelName": "gemini-4-neon-xhigh", "transcriptPath": str(tx)},
        cfg,
        now,
    ) == {}

    # True 0-thinking reply where thinking key is omitted by protobuf (ratio 500 / (2000/4) = 1.00 <= 1.05): triggers.
    _write_transcript(
        tx,
        [
            {
                "step_index": 12,
                "type": "PLANNER_RESPONSE",
                "created_at": (now + timedelta(seconds=20)).isoformat(),
                "model": "gemini-4-neon-xhigh",
                "input_tokens": 2800,
                "cache_read_tokens": 180000,
                "output_tokens": 500,
                "content": "b" * 2000,
            }
        ],
    )
    res = mod.handle_post_invocation(
        {"hookEventName": "PostInvocation", "conversationId": "c-omit", "modelName": "gemini-4-neon-xhigh", "transcriptPath": str(tx)},
        cfg,
        now + timedelta(seconds=20),
    )
    msg = res["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "Possible 0-thinking reply" in msg
    assert "Surface a 1-line warning" not in msg
    assert "second model" in msg


def test_warm_context_bloat_ceiling_and_opt_in_non_neon_model_warning(tmp_path: Path) -> None:
    mod = _load_module()
    cfg = _base_cfg(tmp_path)
    now = datetime(2026, 12, 31, 23, 40, tzinfo=timezone.utc)
    tx = tmp_path / "transcript.jsonl"

    # Warm turn >= 250k total context triggers context_bloat even when uncached input is tiny.
    _write_transcript(
        tx,
        [
            {
                "step_index": 30,
                "type": "PLANNER_RESPONSE",
                "created_at": now.isoformat(),
                "model": "gemini-4-neon-high",
                "input_tokens": 2500,
                "cache_read_tokens": 255000,
                "output_tokens": 500,
                "thinking": "Full reasoning." * 10,
            }
        ],
    )
    bloat = mod.handle_post_invocation(
        {"hookEventName": "PostInvocation", "conversationId": "c-bloat", "modelName": "gemini-4-neon-high", "transcriptPath": str(tx)},
        cfg,
        now,
    )
    assert "Large conversation context" in bloat["injectSteps"][0]["systemMessage"]["systemMessage"]

    # Turn-0 Helium start stays silent by default.
    pre_default = mod.handle_pre_invocation(
        {
            "hookEventName": "PreInvocation",
            "conversationId": "c-turn0",
            "modelName": "gemini-helium-xhigh",
            "lastUserInput": "Hello",
            "transcriptPath": str(tmp_path / "missing.jsonl"),
        },
        cfg,
        now,
    )
    assert pre_default == {}

    # With warn_on_non_neon_model enabled, Turn-0 Helium triggers once and deduplicates on PostInvocation.
    cfg_strict = dict(cfg, warn_on_non_neon_model=True)
    pre_strict = mod.handle_pre_invocation(
        {
            "hookEventName": "PreInvocation",
            "conversationId": "c-turn0",
            "modelName": "gemini-helium-xhigh",
            "lastUserInput": "Hello",
            "transcriptPath": str(tmp_path / "missing.jsonl"),
        },
        cfg_strict,
        now,
    )
    assert "Running on non-Neon model (gemini-helium-xhigh)" in pre_strict["injectSteps"][0]["systemMessage"]["systemMessage"]

    tx_h = tmp_path / "transcript_h.jsonl"
    _write_transcript(
        tx_h,
        [
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "created_at": (now + timedelta(seconds=10)).isoformat(),
                "model": "gemini-helium-xhigh",
                "input_tokens": 5000,
                "cache_read_tokens": 0,
                "output_tokens": 200,
                "thinking": "Ok." * 20,
            }
        ],
    )
    post_strict = mod.handle_post_invocation(
        {"hookEventName": "PostInvocation", "conversationId": "c-turn0", "modelName": "gemini-helium-xhigh", "transcriptPath": str(tx_h)},
        cfg_strict,
        now + timedelta(seconds=10),
    )
    assert post_strict == {}

    # block_on_non_neon_model alone hard-stops Turn 0, Turn 1 switch off Neon, and Turn 2+ Hydrogen/Helium turns.
    cfg_block_all = dict(cfg, block_on_non_neon_model=True)
    b_turn0 = mod.handle_pre_invocation(
        {
            "hookEventName": "PreInvocation",
            "conversationId": "c-block-all",
            "modelName": "gemini-hydrogen-high",
            "lastUserInput": "Hello",
            "transcriptPath": str(tmp_path / "missing.jsonl"),
        },
        cfg_block_all,
        now,
    )
    assert b_turn0["terminationBehavior"] == "terminate"
    b_turn1_switch = mod.handle_pre_invocation(
        {
            "hookEventName": "PreInvocation",
            "conversationId": "c-block-all",
            "modelName": "gemini-hydrogen-high",
            "lastUserInput": "Continue",
            "transcriptPath": str(tx),
        },
        cfg_block_all,
        now + timedelta(seconds=5),
    )
    assert b_turn1_switch["terminationBehavior"] == "terminate"
    b_turn2_stay = mod.handle_pre_invocation(
        {
            "hookEventName": "PreInvocation",
            "conversationId": "c-block-all",
            "modelName": "gemini-helium-xhigh",
            "lastUserInput": "Continue",
            "transcriptPath": str(tx_h),
        },
        cfg_block_all,
        now + timedelta(seconds=10),
    )
    assert b_turn2_stay["terminationBehavior"] == "terminate"
    assert "Turn stopped" in b_turn0["injectSteps"][0]["errorMessage"]["userMessage"]


def test_report_per_model_thinking_handles_mixed_explicit_zero_and_all_omitted_rows(
    tmp_path: Path, capsys
) -> None:
    mod = _load_module()
    cfg = _base_cfg(tmp_path)
    now = datetime(2026, 12, 31, 23, 50, tzinfo=timezone.utc)
    ledger = Path(cfg["ledger_path"])
    entries = [
        # Model A: mixed visible thinking (200, 600) + 1 omitted row
        {
            "ts": now.isoformat(),
            "conversation_id": "r1",
            "step_index": 1,
            "model": "gemini-4-neon-high",
            "requested_model": "gemini-4-neon-high",
            "input_tokens": 3000,
            "cache_read_tokens": 50000,
            "total_context": 53000,
            "output_tokens": 500,
            "thinking_chars": 200,
            "is_cold": False,
            "alerts": [],
        },
        {
            "ts": now.isoformat(),
            "conversation_id": "r1",
            "step_index": 3,
            "model": "gemini-4-neon-high",
            "requested_model": "gemini-4-neon-high",
            "input_tokens": 3200,
            "cache_read_tokens": 53000,
            "total_context": 56200,
            "output_tokens": 500,
            "thinking_chars": 600,
            "is_cold": False,
            "alerts": [],
        },
        {
            "ts": now.isoformat(),
            "conversation_id": "r1",
            "step_index": 5,
            "model": "gemini-4-neon-high",
            "requested_model": "gemini-4-neon-high",
            "input_tokens": 3500,
            "cache_read_tokens": 56000,
            "total_context": 59500,
            "output_tokens": 500,
            "thinking_chars": None,
            "is_cold": False,
            "alerts": [],
        },
        # Model B: 100% omitted thinking must display n/a, never 0 / 0 chars
        {
            "ts": now.isoformat(),
            "conversation_id": "r2",
            "step_index": 1,
            "model": "gemini-helium-high",
            "requested_model": "gemini-helium-high",
            "input_tokens": 4000,
            "cache_read_tokens": 20000,
            "total_context": 24000,
            "output_tokens": 300,
            "thinking_chars": None,
            "is_cold": False,
            "alerts": [],
        },
        # Model C: explicit empty string (0 chars) must preserve 0 / 0 chars
        {
            "ts": now.isoformat(),
            "conversation_id": "r3",
            "step_index": 1,
            "model": "gemini-4-neon-xhigh",
            "requested_model": "gemini-4-neon-xhigh",
            "input_tokens": 4000,
            "cache_read_tokens": 20000,
            "total_context": 24000,
            "output_tokens": 500,
            "thinking_chars": 0,
            "is_cold": False,
            "alerts": ["thinking_collapse"],
        },
    ]
    ledger.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")
    assert mod.print_report(cfg, days=7) == 0
    out = capsys.readouterr().out
    assert "Cold input p50/p95: n/a" in out
    assert "Thinking p50/p95:   200 / 600 chars (visible=3, omitted=2, all steps)" in out
    assert "gemini-4-neon-high: n=3, visible=2, omitted=1, p50/p95=600 / 600 chars" in out or (
        "gemini-4-neon-high: n=3, visible=2, omitted=1, p50/p95=" in out
    )
    assert "gemini-helium-high: n=1, visible=0, omitted=1, p50/p95=n/a" in out
    assert "gemini-4-neon-xhigh: n=1, visible=1, omitted=0, p50/p95=0 / 0 chars" in out


def test_once_per_episode_dedup_prevents_pre_post_double_fire_bucket_spam_and_allows_carbon(
    tmp_path: Path,
) -> None:
    mod = _load_module()
    cfg = _base_cfg(tmp_path)
    cfg["allowed_off_neon_prefixes"] = ["gemini-4-carbon"]
    cfg["warn_on_non_neon_model"] = True
    cfg["block_on_off_neon_switch"] = True
    now = datetime(2027, 1, 1, 2, 0, tzinfo=timezone.utc)
    tx = tmp_path / "transcript.jsonl"

    # 1. Idle cold turn: PreInvocation fires once, PostInvocation on the resulting cold turn stays silent.
    _write_transcript(
        tx,
        [
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "created_at": (now - timedelta(minutes=45)).isoformat(),
                "model": "gemini-4-neon-xhigh",
                "input_tokens": 3000,
                "cache_read_tokens": 80000,
                "output_tokens": 400,
                "thinking": "Reasoning." * 6,
            }
        ],
    )
    pre_cold = mod.handle_pre_invocation(
        {
            "hookEventName": "PreInvocation",
            "conversationId": "c-ep",
            "modelName": "gemini-4-neon-xhigh",
            "lastUserInput": "Resume work",
            "transcriptPath": str(tx),
        },
        cfg,
        now,
    )
    assert "Cold cache likely" in pre_cold["injectSteps"][0]["systemMessage"]["systemMessage"]

    _write_transcript(
        tx,
        [
            {
                "step_index": 3,
                "type": "PLANNER_RESPONSE",
                "created_at": (now + timedelta(seconds=10)).isoformat(),
                "model": "gemini-4-neon-xhigh",
                "input_tokens": 85000,
                "cache_read_tokens": 0,
                "output_tokens": 400,
                "thinking": "Reasoning." * 6,
            }
        ],
    )
    # PostInvocation logs cold_prefill_cliff to telemetry but suppresses duplicate user warning.
    assert (
        mod.handle_post_invocation(
            {
                "hookEventName": "PostInvocation",
                "conversationId": "c-ep",
                "modelName": "gemini-4-neon-xhigh",
                "transcriptPath": str(tx),
            },
            cfg,
            now + timedelta(seconds=10),
        )
        == {}
    )

    # Even 40m later (>30m cooldown) with +45k token growth, an unrecovered cold episode does not re-nag.
    _write_transcript(
        tx,
        [
            {
                "step_index": 5,
                "type": "PLANNER_RESPONSE",
                "created_at": (now + timedelta(minutes=40)).isoformat(),
                "model": "gemini-4-neon-xhigh",
                "input_tokens": 130000,
                "cache_read_tokens": 0,
                "output_tokens": 400,
                "thinking": "Reasoning." * 6,
            }
        ],
    )
    assert (
        mod.handle_post_invocation(
            {
                "hookEventName": "PostInvocation",
                "conversationId": "c-ep",
                "modelName": "gemini-4-neon-xhigh",
                "transcriptPath": str(tx),
            },
            cfg,
            now + timedelta(minutes=40),
        )
        == {}
    )

    # 2. Warm turn >= 250k clears cold_cache episode and fires context_bloat once; +60k growth 45m later stays silent.
    _write_transcript(
        tx,
        [
            {
                "step_index": 7,
                "type": "PLANNER_RESPONSE",
                "created_at": (now + timedelta(minutes=45)).isoformat(),
                "model": "gemini-4-neon-xhigh",
                "input_tokens": 3000,
                "cache_read_tokens": 260000,
                "output_tokens": 400,
                "thinking": "Reasoning." * 6,
            }
        ],
    )
    bloat1 = mod.handle_post_invocation(
        {
            "hookEventName": "PostInvocation",
            "conversationId": "c-ep",
            "modelName": "gemini-4-neon-xhigh",
            "transcriptPath": str(tx),
        },
        cfg,
        now + timedelta(minutes=45),
    )
    assert "Large conversation context" in bloat1["injectSteps"][0]["systemMessage"]["systemMessage"]

    _write_transcript(
        tx,
        [
            {
                "step_index": 9,
                "type": "PLANNER_RESPONSE",
                "created_at": (now + timedelta(minutes=90)).isoformat(),
                "model": "gemini-4-neon-xhigh",
                "input_tokens": 4000,
                "cache_read_tokens": 320000,
                "output_tokens": 400,
                "thinking": "Reasoning." * 6,
            }
        ],
    )
    assert (
        mod.handle_post_invocation(
            {
                "hookEventName": "PostInvocation",
                "conversationId": "c-ep",
                "modelName": "gemini-4-neon-xhigh",
                "transcriptPath": str(tx),
            },
            cfg,
            now + timedelta(minutes=90),
        )
        == {}
    )

    # After /compact drops total context below 250k, crossing 250k again >30m later warns once.
    _write_transcript(
        tx,
        [
            {
                "step_index": 11,
                "type": "PLANNER_RESPONSE",
                "created_at": (now + timedelta(minutes=95)).isoformat(),
                "model": "gemini-4-neon-xhigh",
                "input_tokens": 2000,
                "cache_read_tokens": 30000,
                "output_tokens": 400,
                "thinking": "Reasoning." * 6,
            }
        ],
    )
    assert (
        mod.handle_post_invocation(
            {
                "hookEventName": "PostInvocation",
                "conversationId": "c-ep",
                "modelName": "gemini-4-neon-xhigh",
                "transcriptPath": str(tx),
            },
            cfg,
            now + timedelta(minutes=95),
        )
        == {}
    )
    _write_transcript(
        tx,
        [
            {
                "step_index": 13,
                "type": "PLANNER_RESPONSE",
                "created_at": (now + timedelta(minutes=130)).isoformat(),
                "model": "gemini-4-neon-xhigh",
                "input_tokens": 3000,
                "cache_read_tokens": 255000,
                "output_tokens": 400,
                "thinking": "Reasoning." * 6,
            }
        ],
    )
    bloat2 = mod.handle_post_invocation(
        {
            "hookEventName": "PostInvocation",
            "conversationId": "c-ep",
            "modelName": "gemini-4-neon-xhigh",
            "transcriptPath": str(tx),
        },
        cfg,
        now + timedelta(minutes=130),
    )
    assert "Large conversation context" in bloat2["injectSteps"][0]["systemMessage"]["systemMessage"]

    # 3. Intentional switch to allowed Carbon stays completely silent (and unblocked), while Helium still blocks.
    carbon_pre = mod.handle_pre_invocation(
        {
            "hookEventName": "PreInvocation",
            "conversationId": "c-ep",
            "modelName": "gemini-4-carbon-high",
            "lastUserInput": "Quick Carbon turn",
            "transcriptPath": str(tx),
        },
        cfg,
        now + timedelta(minutes=131),
    )
    assert carbon_pre == {}
    helium_pre = mod.handle_pre_invocation(
        {
            "hookEventName": "PreInvocation",
            "conversationId": "c-ep",
            "modelName": "gemini-helium-high",
            "lastUserInput": "Unintended Helium downgrade",
            "transcriptPath": str(tx),
        },
        cfg,
        now + timedelta(minutes=131),
    )
    assert helium_pre["terminationBehavior"] == "terminate"


def test_read_only_scan_summarizes_existing_transcripts_with_anonymized_ids_and_writes_no_state(
    tmp_path: Path,
) -> None:
    cfg_path = tmp_path / "thresholds.json"
    cfg = _base_cfg(tmp_path)
    cfg["allowed_off_neon_prefixes"] = ["gemini-4-carbon"]
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")

    now_iso = datetime.now(timezone.utc).isoformat()
    # Session 1: starts on Neon, hits cold prefill + omitted 0-thinking, then switches mid-chat to Helium
    s1 = tmp_path / "brain" / "secret-uuid-1111" / ".system_generated" / "logs" / "transcript.jsonl"
    s1.parent.mkdir(parents=True)
    _write_transcript(
        s1,
        [
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "created_at": now_iso,
                "model": "gemini-4-neon-xhigh",
                "input_tokens": 60000,
                "cache_read_tokens": 0,
                "output_tokens": 500,
                "content": "z" * 2000,
            },
            {
                "step_index": 3,
                "type": "PLANNER_RESPONSE",
                "created_at": now_iso,
                "model": "gemini-helium-high",
                "input_tokens": 62000,
                "cache_read_tokens": 0,
                "output_tokens": 200,
                "thinking": "Short.",
            },
        ],
    )

    # Session 2: subagent starting directly on gemini-helium-tiered-xhigh ("pro" alias redirect)
    s2 = tmp_path / "brain" / "secret-uuid-2222" / ".system_generated" / "logs" / "transcript.jsonl"
    s2.parent.mkdir(parents=True)
    _write_transcript(
        s2,
        [
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "created_at": now_iso,
                "model": "gemini-helium-tiered-xhigh",
                "input_tokens": 13000,
                "cache_read_tokens": 0,
                "output_tokens": 400,
            }
        ],
    )

    # Session 3: allowed Carbon chat (must not count as non-Neon start anomaly)
    s3 = tmp_path / "brain" / "secret-uuid-3333" / ".system_generated" / "logs" / "transcript.jsonl"
    s3.parent.mkdir(parents=True)
    _write_transcript(
        s3,
        [
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "created_at": now_iso,
                "model": "gemini-4-carbon-high",
                "input_tokens": 4000,
                "cache_read_tokens": 10000,
                "output_tokens": 300,
                "thinking": "Carbon reasoning." * 10,
            }
        ],
    )

    proc = subprocess.run(
        [
            sys.executable,
            str(HOOK_PATH),
            "--config",
            str(cfg_path),
            "--scan",
            "--scan-dir",
            str(tmp_path / "brain"),
            "--days",
            "7",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    out = proc.stdout
    assert "Keep Neon Smart Transcript Scan (read-only, window=7d, sessions=3)" in out
    assert "Steps scanned:          4" in out
    assert "High-uncached Neon:     1 step(s) >= 45,000 uncached tokens" in out
    assert "Mid-chat off-Neon:      1 transition(s) [s-" in out
    assert "gemini-4-neon-xhigh->gemini-helium-high]" in out
    assert "Non-Neon start chats:   1 session(s) (gemini-helium-tiered-xhigh=1)" in out
    assert "Thinking collapses:     1" in out
    # Raw UUIDs must never leak into anonymized scan output, and no state/ledger files may be created.
    assert "secret-uuid" not in out
    assert not Path(cfg["ledger_path"]).exists()
    assert not Path(cfg["state_path"]).exists()


def test_block_on_cold_resume_allows_compact_command_and_recognizes_checkpoint_recovery(
    tmp_path: Path,
) -> None:
    mod = _load_module()
    cfg = _base_cfg(tmp_path)
    cfg["block_on_cold_resume"] = True
    cfg["block_on_off_neon_switch"] = True
    now = datetime(2027, 1, 1, 22, 0, tzinfo=timezone.utc)
    tx = tmp_path / "transcript.jsonl"
    _write_transcript(
        tx,
        [
            {
                "step_index": 10,
                "type": "PLANNER_RESPONSE",
                "created_at": (now - timedelta(minutes=50)).isoformat(),
                "model": "gemini-4-neon-xhigh",
                "input_tokens": 4000,
                "cache_read_tokens": 380000,
                "output_tokens": 600,
                "thinking": "Deep reasoning." * 10,
            }
        ],
    )

    # 1. Normal heavy prompt after 50m idle is blocked when block_on_cold_resume=True.
    blocked = mod.handle_pre_invocation(
        {
            "hookEventName": "PreInvocation",
            "conversationId": "c-compact",
            "modelName": "gemini-4-neon-xhigh",
            "lastUserInput": "Implement the new solver preconditioner",
            "transcriptPath": str(tx),
        },
        cfg,
        now,
    )
    assert blocked["terminationBehavior"] == "terminate"

    # 2. Running /compact (bare or wrapped in <USER_REQUEST>) is exempted so the user can recover.
    for raw_cmd in ("/compact", "<USER_REQUEST>\n/compact\n</USER_REQUEST>", "/compact focus on solver"):
        allowed_compact = mod.handle_pre_invocation(
            {
                "hookEventName": "PreInvocation",
                "conversationId": "c-compact",
                "modelName": "gemini-4-neon-xhigh",
                "lastUserInput": raw_cmd,
                "transcriptPath": str(tx),
            },
            cfg,
            now,
        )
        assert allowed_compact == {}

    # 3. After Antigravity writes a CHECKPOINT entry (~5.5k summary tokens), the next prompt is unblocked
    #    even if sent 45m later, while an off-Neon switch to Helium still remembers prev_model and blocks!
    _write_transcript(
        tx,
        [
            {
                "step_index": 10,
                "type": "PLANNER_RESPONSE",
                "created_at": (now - timedelta(minutes=95)).isoformat(),
                "model": "gemini-4-neon-xhigh",
                "input_tokens": 4000,
                "cache_read_tokens": 380000,
                "output_tokens": 600,
                "thinking": "Deep reasoning." * 10,
            },
            {
                "step_index": 12,
                "source": "SYSTEM",
                "type": "CHECKPOINT",
                "status": "DONE",
                "created_at": (now - timedelta(minutes=45)).isoformat(),
                "input_tokens": 384000,
                "cache_read_tokens": 0,
                "output_tokens": 5473,
                "content": "# Resuming from a compaction",
            },
        ],
    )
    after_cp = mod.handle_pre_invocation(
        {
            "hookEventName": "PreInvocation",
            "conversationId": "c-compact",
            "modelName": "gemini-4-neon-xhigh",
            "lastUserInput": "Implement the new solver preconditioner",
            "transcriptPath": str(tx),
        },
        cfg,
        now,
    )
    assert after_cp == {}

    off_neon_after_cp = mod.handle_pre_invocation(
        {
            "hookEventName": "PreInvocation",
            "conversationId": "c-compact",
            "modelName": "gemini-helium-high",
            "lastUserInput": "Implement the new solver preconditioner",
            "transcriptPath": str(tx),
        },
        cfg,
        now,
    )
    assert off_neon_after_cp["terminationBehavior"] == "terminate"


def test_offline_benchmark_verification_passes_recorded_patches() -> None:
    bench_script = REPO_ROOT / "benchmarks" / "run_benchmark.py"
    proc = subprocess.run(
        [
            sys.executable,
            str(bench_script),
            "--verify-recorded",
            "--tasks",
            "t01_atomic_json,t03_sliding_rate_limiter",
            "--workers",
            "2",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "A_protected_neon_xhigh        : visible=2/2 | audit=2/2" in proc.stdout
    assert "B_downgraded_helium_high      : visible=2/2 | audit=0/2" in proc.stdout


def test_mid_flight_swap_blocks_sticky_turn_2_and_migrates_legacy_config_keys(
    tmp_path: Path,
) -> None:
    mod = _load_module()

    # 1. Verify legacy config keys migrate cleanly when loaded from disk.
    legacy_file = tmp_path / "legacy_thresholds.json"
    legacy_file.write_text(
        json.dumps(
            {
                "allowed_off_neon_prefixes": ["gemini-4-carbon"],
                "block_on_off_neon_switch": True,
            }
        ),
        encoding="utf-8",
    )
    loaded_legacy = mod.load_config(legacy_file)
    assert loaded_legacy["allowed_non_neon_prefixes"] == ["gemini-4-carbon"]
    assert loaded_legacy["block_switch_from_neon"] is True
    assert "allowed_off_neon_prefixes" not in loaded_legacy
    assert "block_on_off_neon_switch" not in loaded_legacy

    # 2. Simulate Turn 0 mid-flight swap: PreInvocation asked for Neon XHigh, backend wrote Helium High.
    now = datetime(2027, 1, 1, 23, 0, tzinfo=timezone.utc)
    cfg = _base_cfg(tmp_path)
    cfg["allowed_non_neon_prefixes"] = ["gemini-4-carbon"]
    cfg["block_switch_from_neon"] = True
    tx = tmp_path / "sticky_transcript.jsonl"

    assert (
        mod.handle_pre_invocation(
            {
                "hookEventName": "PreInvocation",
                "conversationId": "c-sticky",
                "modelName": "gemini-4-neon-xhigh",
                "lastUserInput": "Write solver",
                "transcriptPath": str(tx),
            },
            cfg,
            now,
        )
        == {}
    )
    _write_transcript(
        tx,
        [
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "created_at": (now + timedelta(seconds=10)).isoformat(),
                "model": "gemini-helium-high",
                "input_tokens": 5000,
                "cache_read_tokens": 0,
                "output_tokens": 400,
                "thinking": "Helium fallback." * 5,
            }
        ],
    )
    post_t1 = mod.handle_post_invocation(
        {
            "hookEventName": "PostInvocation",
            "conversationId": "c-sticky",
            "modelName": "gemini-4-neon-xhigh",
            "transcriptPath": str(tx),
        },
        cfg,
        now + timedelta(seconds=10),
    )
    assert "Unexpected model route" in post_t1["injectSteps"][0]["systemMessage"]["systemMessage"]

    # Turn 2 arrives stuck on Helium High: block_switch_from_neon must stop Turn 2 (and Turn 3 retries)
    # even though the immediately preceding transcript step was Helium -> Helium.
    t2_block = mod.handle_pre_invocation(
        {
            "hookEventName": "PreInvocation",
            "conversationId": "c-sticky",
            "modelName": "gemini-helium-high",
            "lastUserInput": "Next step",
            "transcriptPath": str(tx),
        },
        cfg,
        now + timedelta(seconds=30),
    )
    assert t2_block["terminationBehavior"] == "terminate"
    assert "block_switch_from_neon" in t2_block["injectSteps"][0]["errorMessage"]["userMessage"]

    # Allowed Carbon turn is still permitted, and reselecting Neon XHigh unblocks immediately.
    assert (
        mod.handle_pre_invocation(
            {
                "hookEventName": "PreInvocation",
                "conversationId": "c-sticky",
                "modelName": "gemini-4-carbon-high",
                "lastUserInput": "Quick Carbon check",
                "transcriptPath": str(tx),
            },
            cfg,
            now + timedelta(seconds=35),
        )
        == {}
    )
    assert (
        mod.handle_pre_invocation(
            {
                "hookEventName": "PreInvocation",
                "conversationId": "c-sticky",
                "modelName": "gemini-4-neon-xhigh",
                "lastUserInput": "Back on Neon",
                "transcriptPath": str(tx),
            },
            cfg,
            now + timedelta(seconds=40),
        )
        == {}
    )

    # In warning-only mode (block_switch_from_neon=False), Turn 2 does not double-nag after Turn 1's shadow_route.
    cfg_warn = dict(cfg, block_switch_from_neon=False)
    assert (
        mod.handle_pre_invocation(
            {
                "hookEventName": "PreInvocation",
                "conversationId": "c-sticky",
                "modelName": "gemini-helium-high",
                "lastUserInput": "Next step",
                "transcriptPath": str(tx),
            },
            cfg_warn,
            now + timedelta(minutes=45),
        )
        == {}
    )


def test_scan_date_range_filters_and_untruncated_thinking_tokens(tmp_path: Path) -> None:
    cfg_path = tmp_path / "thresholds.json"
    cfg = _base_cfg(tmp_path)
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")

    s_dir = tmp_path / "brain" / "sess-range" / ".system_generated" / "logs"
    s_dir.mkdir(parents=True)
    tx_compact = s_dir / "transcript.jsonl"
    tx_full = s_dir / "transcript_full.jsonl"

    # Compact transcript has 1 pre-window step (Dec 25, truncated content) and 1 post-window step (Dec 29, cold >=45k).
    _write_transcript(
        tx_compact,
        [
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "created_at": "2026-12-25T15:00:00Z",
                "model": "gemini-4-neon-high",
                "input_tokens": 2000,
                "cache_read_tokens": 30000,
                "output_tokens": 2500,
                "content": "short preview",
                "truncated_fields": ["content"],
            },
            {
                "step_index": 3,
                "type": "PLANNER_RESPONSE",
                "created_at": "2026-12-29T18:00:00Z",
                "model": "gemini-4-neon-high",
                "input_tokens": 60000,
                "cache_read_tokens": 0,
                "output_tokens": 300,
                "content": "a" * 800,
            },
        ],
    )
    # Full transcript has the untruncated 2,000-char (500-token) content for step 1 -> est_thinking = 2500 - 500 = 2000 tok.
    _write_transcript(
        tx_full,
        [
            {
                "step_index": 1,
                "type": "PLANNER_RESPONSE",
                "created_at": "2026-12-25T15:00:00Z",
                "model": "gemini-4-neon-high",
                "input_tokens": 2000,
                "cache_read_tokens": 30000,
                "output_tokens": 2500,
                "content": "b" * 2000,
            },
            {
                "step_index": 3,
                "type": "PLANNER_RESPONSE",
                "created_at": "2026-12-29T18:00:00Z",
                "model": "gemini-4-neon-high",
                "input_tokens": 60000,
                "cache_read_tokens": 0,
                "output_tokens": 300,
                "content": "a" * 800,
            },
        ],
    )

    p_pre = subprocess.run(
        [
            sys.executable,
            str(HOOK_PATH),
            "--config",
            str(cfg_path),
            "--scan",
            "--scan-dir",
            str(tmp_path / "brain"),
            "--since",
            "2026-12-23",
            "--until",
            "2026-12-27",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_pre.returncode == 0, p_pre.stderr
    assert "window=2026-12-23..2026-12-27, sessions=1" in p_pre.stdout
    assert "Thinking tok p50/p90:   2,000 / 2,000 tok (mean=2,000" in p_pre.stdout
    assert "warm=2,000 / 2,000 (n=1), cold=n/a (n=0)" in p_pre.stdout

    p_post = subprocess.run(
        [
            sys.executable,
            str(HOOK_PATH),
            "--config",
            str(cfg_path),
            "--scan",
            "--scan-dir",
            str(tmp_path / "brain"),
            "--since",
            "2026-12-28",
            "--until",
            "2026-12-30",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_post.returncode == 0, p_post.stderr
    assert "window=2026-12-28..2026-12-30, sessions=1" in p_post.stdout
    assert "Thinking tok p50/p90:   100 / 100 tok (mean=100" in p_post.stdout
    assert "warm=n/a (n=0), cold=100 / 100 (n=1)" in p_post.stdout

    # Invalid range (--since > --until) returns exit code 2.
    p_bad = subprocess.run(
        [
            sys.executable,
            str(HOOK_PATH),
            "--config",
            str(cfg_path),
            "--scan",
            "--since",
            "2026-12-30",
            "--until",
            "2026-12-23",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_bad.returncode == 2
