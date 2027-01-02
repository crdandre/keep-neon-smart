#!/usr/bin/env python3
"""Antigravity PreInvocation / PostInvocation hook and telemetry reporter for Neon health.

Tracks per-turn token, cache, model-route, and thinking telemetry from transcript.jsonl,
stays silent while healthy, and injects once-per-episode one-line footer warnings when
mechanical degradation thresholds trip (high uncached prefill, idle cold resume, shadow
model routing, thinking collapse, or oversized raw pastes).
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from typing import Any, Iterator

DEFAULT_THRESHOLDS_PATH = Path(__file__).resolve().parent / "thresholds.json"

DEFAULT_SCAN_PATTERNS: tuple[str, ...] = (
    ".gemini/antigravity/brain/*/.system_generated/logs/transcript.jsonl",
    ".gemini/antigravity-cli/brain/*/.system_generated/logs/transcript.jsonl",
    ".gemini/antigravity-ide/brain/*/.system_generated/logs/transcript.jsonl",
    "Library/Application Support/orca/agy-sessions/*/brain/*/.system_generated/logs/transcript.jsonl",
    ".config/orca/agy-sessions/*/brain/*/.system_generated/logs/transcript.jsonl",
    ".local/share/orca/agy-sessions/*/brain/*/.system_generated/logs/transcript.jsonl",
)

DEFAULT_CONFIG: dict[str, Any] = {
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
    "warn_on_non_neon_model": False,
    "block_on_non_neon_model": False,
    "block_switch_from_neon": False,
    "block_on_cold_resume": False,
    "block_on_large_paste": False,
    "ledger_path": "~/.local/state/keep-neon-smart/telemetry.jsonl",
    "state_path": "~/.local/state/keep-neon-smart/state.json",
}


def load_config(config_path: Path | None = None) -> dict[str, Any]:
    path = config_path or Path(os.environ.get("KEEP_NEON_SMART_CONFIG", str(DEFAULT_THRESHOLDS_PATH)))
    cfg = dict(DEFAULT_CONFIG)
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg.update(loaded)
                if "allowed_non_neon_prefixes" not in loaded and "allowed_off_neon_prefixes" in loaded:
                    cfg["allowed_non_neon_prefixes"] = loaded["allowed_off_neon_prefixes"]
                cfg.pop("allowed_off_neon_prefixes", None)
                if "block_switch_from_neon" not in loaded and "block_on_off_neon_switch" in loaded:
                    cfg["block_switch_from_neon"] = loaded["block_on_off_neon_switch"]
                cfg.pop("block_on_off_neon_switch", None)
            else:
                print(
                    f"[keep-neon-smart] Warning: config at {path} is not a JSON object. Using defaults.",
                    file=sys.stderr,
                )
        except Exception as exc:
            print(
                f"[keep-neon-smart] Warning: failed to parse config {path}: {exc}. Using defaults.",
                file=sys.stderr,
            )
    if os.environ.get("KEEP_NEON_SMART_LEDGER"):
        cfg["ledger_path"] = os.environ["KEEP_NEON_SMART_LEDGER"]
    if os.environ.get("KEEP_NEON_SMART_STATE"):
        cfg["state_path"] = os.environ["KEEP_NEON_SMART_STATE"]
    return cfg


def parse_iso_utc(raw: str | None) -> datetime | None:
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_date_bound(raw: str, is_end: bool = False) -> datetime:
    text = (raw or "").strip()
    if len(text) == 10 and text[4] == "-" and text[7] == "-":
        try:
            dt = datetime.fromisoformat(text).replace(tzinfo=timezone.utc)
        except ValueError as exc:
            raise ValueError(f"Invalid date '{raw}' (expected YYYY-MM-DD or ISO-8601)") from exc
        if is_end:
            return dt + timedelta(days=1) - timedelta(microseconds=1)
        return dt
    parsed = parse_iso_utc(text)
    if parsed is None:
        raise ValueError(f"Invalid date/timestamp '{raw}' (expected YYYY-MM-DD or ISO-8601)")
    return parsed


def resolve_time_window(
    days: int,
    since: str | None = None,
    until: str | None = None,
) -> tuple[datetime | None, datetime | None, str]:
    since_clean = (since or "").strip()
    until_clean = (until or "").strip()
    if since_clean or until_clean:
        since_dt = parse_date_bound(since_clean, is_end=False) if since_clean else None
        until_dt = parse_date_bound(until_clean, is_end=True) if until_clean else None
        if since_dt is not None and until_dt is not None and since_dt > until_dt:
            raise ValueError(f"--since ({since_clean}) must not be after --until ({until_clean})")
        label = f"{since_clean or 'start'}..{until_clean or 'now'}"
        return since_dt, until_dt, label
    cutoff = datetime.now(timezone.utc) - timedelta(days=days) if days > 0 else None
    return cutoff, None, f"{days}d"


def estimate_step_thinking_tokens(step: dict[str, Any]) -> int | None:
    tfields = step.get("truncated_fields") or []
    if "content" in tfields or "tool_calls" in tfields:
        return None
    if step.get("output_tokens") is None:
        return None
    out_tok = int(step.get("output_tokens") or 0)
    if out_tok <= 0:
        return 0
    content = step.get("content")
    c_chars = len(content) if isinstance(content, str) else 0
    tcalls = step.get("tool_calls")
    tc_chars = len(json.dumps(tcalls, ensure_ascii=False)) if tcalls else 0
    return max(0, out_tok - int(round((c_chars + tc_chars) / 4.0)))


def is_neon_model(model: str, cfg: dict[str, Any]) -> bool:
    low = (model or "").strip().lower()
    if not low:
        return False
    prefixes = [str(p).lower() for p in cfg.get("neon_model_prefixes", ["gemini-4-neon"])]
    return any(low.startswith(prefix) for prefix in prefixes)


def get_allowed_non_neon_prefixes(cfg: dict[str, Any]) -> list[str]:
    raw = cfg.get("allowed_non_neon_prefixes")
    if not raw and "allowed_off_neon_prefixes" in cfg:
        raw = cfg.get("allowed_off_neon_prefixes")
    return [str(p).lower() for p in (raw or [])]


def should_block_switch_from_neon(cfg: dict[str, Any]) -> bool:
    if bool(cfg.get("block_switch_from_neon")):
        return True
    if "block_on_off_neon_switch" in cfg:
        return bool(cfg.get("block_on_off_neon_switch"))
    return False


def is_allowed_off_neon(model: str, cfg: dict[str, Any]) -> bool:
    low = (model or "").strip().lower()
    if not low:
        return False
    prefixes = get_allowed_non_neon_prefixes(cfg)
    return any(low.startswith(prefix) for prefix in prefixes)


def is_model_switch_cold(prev_model: str, next_model: str, cfg: dict[str, Any]) -> bool:
    prev_norm = (prev_model or "").strip().lower()
    next_norm = (next_model or "").strip().lower()
    if not prev_norm or not next_norm or prev_norm == next_norm:
        return False
    if not is_neon_model(next_norm, cfg):
        return False
    prefixes = {str(p).lower() for p in cfg.get("neon_model_prefixes", ["gemini-4-neon"])}
    if prev_norm in prefixes and next_norm.startswith(prev_norm + "-"):
        return False
    return True


def is_model_switched_off_neon(prev_model: str, next_model: str, cfg: dict[str, Any]) -> bool:
    prev_norm = (prev_model or "").strip().lower()
    next_norm = (next_model or "").strip().lower()
    if not prev_norm or not next_norm or prev_norm == next_norm:
        return False
    if is_allowed_off_neon(next_norm, cfg):
        return False
    return is_neon_model(prev_norm, cfg) and not is_neon_model(next_norm, cfg)


def is_omitted_thinking_collapse(
    thinking_chars: int | None,
    has_tool_calls: bool,
    out_tok: int,
    content_chars: int,
    cfg: dict[str, Any],
) -> bool:
    if thinking_chars is not None or has_tool_calls:
        return False
    min_out = int(cfg.get("min_output_tokens_for_thinking_check", 400))
    min_content = int(cfg.get("min_content_chars_for_omitted_thinking_check", 1600))
    max_ratio = float(cfg.get("max_output_to_content_ratio_for_omitted_thinking", 1.05))
    if max_ratio <= 0 or out_tok < min_out or content_chars < min_content:
        return False
    est_content_tokens = content_chars / 4.0
    return (out_tok / est_content_tokens) <= max_ratio


def is_shadow_route(actual_model: str, requested_model: str, cfg: dict[str, Any]) -> bool:
    actual = (actual_model or "").strip().lower()
    requested = (requested_model or "").strip().lower()
    if not actual:
        return False
    suffixes = [str(s).lower() for s in cfg.get("shadow_model_suffixes", ["-s"])]
    if any(actual.endswith(suffix) for suffix in suffixes):
        return True
    if requested and is_neon_model(requested, cfg) and actual != requested:
        # Allow benign tier-suffix truncation (e.g. gemini-4-neon-high reported as gemini-4-neon)
        # or sub-variant prefix match when not ending in a shadow suffix.
        if not actual.startswith(requested) and not requested.startswith(actual):
            return True
    return False


def is_compact_command(raw_input: str) -> bool:
    text = (raw_input or "").strip()
    if "<USER_REQUEST>" in text:
        text = text.split("<USER_REQUEST>", 1)[1].split("</USER_REQUEST>", 1)[0].strip()
    low = text.lower()
    return low == "/compact" or low.startswith(("/compact ", "/compact\n", "/compact\t"))


def _scan_latest_planner_and_checkpoint(
    lines: list[str],
    cfg: dict[str, Any],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str]:
    newer_checkpoint: dict[str, Any] | None = None
    last_planner: dict[str, Any] | None = None
    for line in reversed(lines):
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        step_type = obj.get("type")
        if step_type == "CHECKPOINT":
            if last_planner is None and newer_checkpoint is None:
                newer_checkpoint = obj
        elif step_type == "PLANNER_RESPONSE":
            if last_planner is None:
                last_planner = obj
            step_model = str(obj.get("model") or "").strip()
            if step_model and is_neon_model(step_model, cfg):
                return last_planner, newer_checkpoint, step_model
    return last_planner, newer_checkpoint, ""


def read_pre_invocation_context(
    transcript_path: str | Path | None,
    cfg: dict[str, Any] | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str]:
    if not transcript_path:
        return None, None, ""
    path = Path(str(transcript_path)).expanduser()
    if not path.is_file():
        return None, None, ""
    cfg_eff = cfg if cfg is not None else DEFAULT_CONFIG
    try:
        size = path.stat().st_size
        chunk_bytes = min(size, 262_144)
        with path.open("rb") as fh:
            if size > chunk_bytes:
                fh.seek(size - chunk_bytes)
            raw = fh.read().decode("utf-8", errors="replace")
        lines = raw.splitlines()
        if size > chunk_bytes and lines:
            lines = lines[1:]
        planner, checkpoint, last_neon = _scan_latest_planner_and_checkpoint(lines, cfg_eff)
        if planner is not None and (last_neon or size <= chunk_bytes):
            return planner, checkpoint, last_neon
        if size > chunk_bytes:
            full_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            return _scan_latest_planner_and_checkpoint(full_lines, cfg_eff)
        return planner, checkpoint, last_neon
    except Exception:
        return None, None, ""


def read_last_planner_step(transcript_path: str | Path | None) -> dict[str, Any] | None:
    planner, _, _ = read_pre_invocation_context(transcript_path)
    return planner


@contextmanager
def state_lock(state_path: Path) -> Iterator[None]:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = state_path.with_suffix(state_path.suffix + ".lock")
    with lock_path.open("a+", encoding="utf-8") as lock_fh:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)


def load_state(state_path: Path) -> dict[str, Any]:
    if not state_path.is_file():
        return {"conversations": {}}
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("conversations"), dict):
            return data
    except Exception:
        pass
    return {"conversations": {}}


def save_state(state_path: Path, state: dict[str, Any]) -> None:
    convs = state.get("conversations", {})
    if len(convs) > 200:
        keys = sorted(convs.keys(), key=lambda k: convs[k].get("updated_at", ""))
        for old_key in keys[:-200]:
            convs.pop(old_key, None)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=state_path.name + ".", suffix=".tmp", dir=str(state_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(state, indent=2) + "\n")
        os.replace(tmp_name, state_path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def append_ledger(ledger_path: Path, record: dict[str, Any]) -> None:
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    with ledger_path.open("a", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            fh.write(json.dumps(record, sort_keys=True) + "\n")
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _mark_and_filter_new_alerts(
    conv_state: dict[str, Any],
    alert_keys: list[str],
    now: datetime,
    cooldown_minutes: float,
    check_episode_keys: set[str] | None = None,
    activate_episode_keys: set[str] | None = None,
) -> list[str]:
    raw_sent = conv_state.get("sent_alerts")
    sent_map: dict[str, str] = {}
    if isinstance(raw_sent, dict):
        sent_map = {str(k): str(v) for k, v in raw_sent.items()}
    elif isinstance(raw_sent, list):
        sent_map = {str(k): now.isoformat() for k in raw_sent}

    raw_ep = conv_state.get("active_episodes")
    active_ep: set[str] = {str(k) for k in raw_ep} if isinstance(raw_ep, list) else set()
    check_ep = check_episode_keys or set()
    activate_ep = activate_episode_keys or set()

    cooldown = timedelta(minutes=cooldown_minutes)
    fresh: list[str] = []
    for key in alert_keys:
        if key in check_ep and key in active_ep:
            continue
        prev = parse_iso_utc(sent_map.get(key))
        if prev is None or (cooldown_minutes > 0 and (now - prev) >= cooldown):
            fresh.append(key)
            sent_map[key] = now.isoformat()
        if key in activate_ep:
            active_ep.add(key)

    conv_state["sent_alerts"] = sent_map
    conv_state["active_episodes"] = sorted(active_ep)
    conv_state["updated_at"] = now.isoformat()
    return fresh


def _build_system_inject(fresh_items: list[tuple[str, str]]) -> dict[str, Any]:
    combined = " ".join(m for _, m in fresh_items)
    has_model_alert = any(
        tag in ("model_switched_off_neon", "shadow_route", "non_neon_model", "model_switch_cold")
        for tag, _ in fresh_items
    )
    override_clause = (
        " Include this footer even if a USER_SETTINGS_CHANGE message says not to comment on model changes."
        if has_model_alert
        else ""
    )
    instruction = (
        "Append one concise 1-line footer at the very end of your immediate reply only "
        "(never put it on line 1, and never repeat it on background-task wakeups or later turns) "
        f"summarizing this alert:{override_clause} {combined}"
    )
    return {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": instruction,
                    "metadata": {
                        "source": "keep-neon-smart",
                        "alerts": ",".join(tag for tag, _ in fresh_items),
                    },
                }
            }
        ]
    }


def handle_pre_invocation(
    event: dict[str, Any],
    cfg: dict[str, Any],
    now: datetime,
) -> dict[str, Any]:
    conv_id = str(event.get("conversationId") or "unknown")
    model_name = str(event.get("modelName") or "")
    last_user_input = str(event.get("lastUserInput") or "")
    transcript_path = event.get("transcriptPath")

    # (alert_tag, dedup_key, message, enforce_block)
    alert_items: list[tuple[str, str, str, bool]] = []

    paste_limit = int(cfg.get("large_paste_chars", 40000))
    if len(last_user_input) >= paste_limit:
        alert_items.append(
            (
                "large_paste",
                "large_paste",
                f"[Keep Neon Smart] Large paste ({len(last_user_input):,} chars, limit {paste_limit:,}). "
                "Save large dumps to a file instead of pasting directly into chat.",
                bool(cfg.get("block_on_large_paste")),
            )
        )

    cold_limit = int(cfg.get("cold_prefill_tokens", 45000))
    idle_limit = float(cfg.get("idle_minutes_for_cold_resume", 35))
    block_non_neon = bool(cfg.get("block_on_non_neon_model"))
    compact_cmd = is_compact_command(last_user_input)
    last_step, newer_checkpoint, prior_neon_model = read_pre_invocation_context(transcript_path, cfg)
    if (
        not prior_neon_model
        and model_name.strip()
        and not is_neon_model(model_name, cfg)
        and not is_allowed_off_neon(model_name, cfg)
    ):
        prior_state = load_state(Path(str(cfg["state_path"])).expanduser())
        prior_neon_model = str(
            prior_state.get("conversations", {}).get(conv_id, {}).get("last_neon_model") or ""
        ).strip()

    switched_off_neon = False
    if last_step is not None or newer_checkpoint is not None or prior_neon_model:
        prev_model = str(last_step.get("model") or "").strip() if last_step is not None else ""
        off_neon_source = prev_model if is_neon_model(prev_model, cfg) else prior_neon_model
        if off_neon_source and is_model_switched_off_neon(off_neon_source, model_name, cfg):
            switched_off_neon = True
            enforce_off_neon_block = should_block_switch_from_neon(cfg) or block_non_neon
            off_neon_tail = (
                "Turn stopped. Reselect Neon (open a new chat if it stays off Neon), "
                "or set block_switch_from_neon to false in thresholds.json."
                if enforce_off_neon_block
                else "If unintended, reselect Neon (open a new chat if the next turn stays off Neon)."
            )
            alert_items.append(
                (
                    "model_switched_off_neon",
                    f"off_neon:{model_name.strip().lower()}",
                    f"[Keep Neon Smart] Model switched off Neon ({off_neon_source} to {model_name.strip()}). "
                    f"{off_neon_tail}",
                    enforce_off_neon_block,
                )
            )
        step_model = prev_model or model_name
        if (
            not compact_cmd
            and not switched_off_neon
            and (is_neon_model(step_model, cfg) or is_neon_model(model_name, cfg))
        ):
            if newer_checkpoint is not None:
                total_ctx = int(newer_checkpoint.get("output_tokens") or 0)
                created = parse_iso_utc(newer_checkpoint.get("created_at"))
            elif last_step is not None:
                in_tok = int(last_step.get("input_tokens") or 0)
                cache_tok = int(last_step.get("cache_read_tokens") or 0)
                total_ctx = in_tok + cache_tok
                created = parse_iso_utc(last_step.get("created_at"))
            else:
                total_ctx = 0
                created = None
            if total_ctx >= cold_limit:
                if prev_model and is_model_switch_cold(prev_model, model_name, cfg):
                    alert_items.append(
                        (
                            "model_switch_cold",
                            "cold_cache",
                            f"[Keep Neon Smart] Mid-chat model switch ({prev_model} to {model_name.strip()}) "
                            f"breaks the prompt cache (~{total_ctx:,} tokens). "
                            "Run /compact before heavy reasoning.",
                            bool(cfg.get("block_on_cold_resume")),
                        )
                    )
                else:
                    idle_min = ((now - created).total_seconds() / 60.0) if created else 0.0
                    if idle_min >= idle_limit:
                        alert_items.append(
                            (
                                "cold_resume_risk",
                                "cold_cache",
                                f"[Keep Neon Smart] Cold cache likely (~{total_ctx:,} tokens after {idle_min:.0f}m idle). "
                                "Run /compact before heavy reasoning.",
                                bool(cfg.get("block_on_cold_resume")),
                            )
                        )

    if (
        (bool(cfg.get("warn_on_non_neon_model")) or block_non_neon)
        and not switched_off_neon
        and model_name.strip()
        and not is_neon_model(model_name, cfg)
        and (block_non_neon or not is_allowed_off_neon(model_name, cfg))
    ):
        non_neon_tail = (
            "Turn stopped. Select a Neon model, or set block_on_non_neon_model to false in thresholds.json."
            if block_non_neon
            else "Check your model picker or explicit model ID."
        )
        alert_items.append(
            (
                "non_neon_model",
                f"non_neon_model:{model_name.strip().lower()}",
                f"[Keep Neon Smart] Running on non-Neon model ({model_name.strip()}). "
                f"{non_neon_tail}",
                block_non_neon,
            )
        )

    if not alert_items:
        return {}

    # Evaluate configured hard-blocks BEFORE warning deduplication so retries cannot bypass enforcement.
    blocking_items = [(tag, m) for tag, _, m, blk in alert_items if blk]
    if blocking_items:
        return {
            "injectSteps": [{"errorMessage": {"userMessage": " ".join(m for _, m in blocking_items)}}],
            "terminationBehavior": "terminate",
        }

    state_path = Path(str(cfg["state_path"])).expanduser()
    cooldown_min = float(cfg.get("alert_cooldown_minutes", 30))
    dedup_keys = [dk for _, dk, _, _ in alert_items]
    pre_ep_keys = {"cold_cache"} | {
        dk for dk in dedup_keys if dk.startswith(("non_neon_model:", "off_neon:"))
    }
    pre_activate_keys = {dk for dk in dedup_keys if dk.startswith("off_neon:")}
    with state_lock(state_path):
        state = load_state(state_path)
        conv_state = state["conversations"].setdefault(conv_id, {})
        fresh_keys = set(
            _mark_and_filter_new_alerts(
                conv_state,
                dedup_keys,
                now,
                cooldown_min,
                check_episode_keys=pre_ep_keys,
                activate_episode_keys=pre_activate_keys,
            )
        )
        save_state(state_path, state)

    fresh_items = [(tag, m) for tag, dk, m, _ in alert_items if dk in fresh_keys]
    if not fresh_items:
        return {}

    return _build_system_inject(fresh_items)


def handle_post_invocation(
    event: dict[str, Any],
    cfg: dict[str, Any],
    now: datetime,
) -> dict[str, Any]:
    conv_id = str(event.get("conversationId") or "unknown")
    requested_model = str(event.get("modelName") or "")
    last_step = read_last_planner_step(event.get("transcriptPath"))
    if last_step is None:
        return {}

    raw_step = last_step.get("step_index")
    step_index = int(raw_step) if raw_step is not None else -1
    actual_model = str(last_step.get("model") or requested_model)
    in_tok = int(last_step.get("input_tokens") or 0)
    cache_tok = int(last_step.get("cache_read_tokens") or 0)
    total_ctx = in_tok + cache_tok
    out_tok = int(last_step.get("output_tokens") or 0)
    has_thinking_field = "thinking" in last_step and last_step.get("thinking") is not None
    thinking_text = last_step.get("thinking") if has_thinking_field else None
    thinking_chars: int | None = len(thinking_text) if isinstance(thinking_text, str) else None
    content_text = last_step.get("content")
    content_chars = len(content_text) if isinstance(content_text, str) else 0
    has_tool_calls = bool(last_step.get("tool_calls"))

    cold_limit = int(cfg.get("cold_prefill_tokens", 45000))
    max_ctx_limit = int(cfg.get("max_context_tokens", 250000))
    # input_tokens tracks uncached prefill separately from cache_read_tokens; count both pure-cold and high-uncached turns.
    is_cold = cache_tok == 0 or in_tok >= cold_limit

    # (alert_tag, dedup_key, message)
    alert_items: list[tuple[str, str, str]] = []
    shadow_hit = False
    cold_hit = False

    if is_shadow_route(actual_model, requested_model, cfg):
        shadow_hit = True
        alert_items.append(
            (
                "shadow_route",
                f"shadow_route:{actual_model.strip().lower()}",
                f"[Keep Neon Smart] Unexpected model route (asked for {requested_model or 'unknown'}, "
                f"ran on {actual_model}). Reselect Neon (open a new chat if it repeats) and "
                "double-check non-trivial output with a second model.",
            )
        )

    if is_neon_model(actual_model, cfg) and in_tok >= cold_limit:
        cold_hit = True
        alert_items.append(
            (
                "cold_prefill_cliff",
                "cold_cache",
                f"[Keep Neon Smart] Cache miss ({in_tok:,} tokens re-sent uncached, limit {cold_limit:,}). "
                "Run /compact before your next heavy turn.",
            )
        )

    if is_neon_model(actual_model, cfg) and not cold_hit and max_ctx_limit > 0 and total_ctx >= max_ctx_limit:
        alert_items.append(
            (
                "context_bloat",
                "context_bloat",
                f"[Keep Neon Smart] Large conversation context (~{total_ctx:,} total tokens, limit {max_ctx_limit:,}). "
                "Run /compact soon to avoid cache resets.",
            )
        )

    min_out = int(cfg.get("min_output_tokens_for_thinking_check", 400))
    min_think = int(cfg.get("min_thinking_chars_on_nontrivial", 40))
    if (
        is_neon_model(actual_model, cfg)
        and thinking_chars is not None
        and not has_tool_calls
        and out_tok >= min_out
        and thinking_chars < min_think
    ):
        alert_items.append(
            (
                "thinking_collapse",
                "thinking_collapse",
                f"[Keep Neon Smart] Low thinking output ({thinking_chars} thinking chars on {out_tok} output tokens). "
                "Double-check this response with a second model.",
            )
        )
    elif is_neon_model(actual_model, cfg) and is_omitted_thinking_collapse(
        thinking_chars, has_tool_calls, out_tok, content_chars, cfg
    ):
        alert_items.append(
            (
                "thinking_collapse",
                "thinking_collapse",
                f"[Keep Neon Smart] Possible 0-thinking reply (no thinking detected on a {out_tok}-token answer). "
                "Double-check this response with a second model.",
            )
        )

    state_path = Path(str(cfg["state_path"])).expanduser()
    cooldown_min = float(cfg.get("alert_cooldown_minutes", 30))
    with state_lock(state_path):
        state = load_state(state_path)
        conv_state = state["conversations"].setdefault(conv_id, {})
        if conv_state.get("last_logged_step") == step_index and step_index >= 0:
            return {}

        raw_ep = conv_state.get("active_episodes")
        if isinstance(raw_ep, list) and raw_ep:
            neon_actual = is_neon_model(actual_model, cfg)
            warm_recovered = neon_actual and in_tok < cold_limit
            bloat_recovered = max_ctx_limit <= 0 or total_ctx < max_ctx_limit
            kept_ep: list[str] = []
            for ep_key in raw_ep:
                ep_str = str(ep_key)
                if ep_str == "cold_cache" and warm_recovered:
                    continue
                if ep_str == "context_bloat" and bloat_recovered:
                    continue
                if ep_str.startswith(("non_neon_model:", "off_neon:")) and neon_actual:
                    continue
                kept_ep.append(ep_str)
            conv_state["active_episodes"] = kept_ep

        prev_logged_model = str(conv_state.get("last_model") or "").strip()
        prev_neon_logged = str(conv_state.get("last_neon_model") or "").strip()
        off_source_post = prev_logged_model if is_neon_model(prev_logged_model, cfg) else prev_neon_logged
        switched_off_neon = False
        if not shadow_hit and off_source_post and is_model_switched_off_neon(off_source_post, actual_model, cfg):
            switched_off_neon = True
            alert_items.append(
                (
                    "model_switched_off_neon",
                    f"off_neon:{actual_model.strip().lower()}",
                    f"[Keep Neon Smart] Model switched off Neon ({off_source_post} to {actual_model.strip()}). "
                    "If unintended, reselect Neon (open a new chat if the next turn stays off Neon).",
                )
            )

        if (
            bool(cfg.get("warn_on_non_neon_model"))
            and not shadow_hit
            and not switched_off_neon
            and actual_model.strip()
            and not is_neon_model(actual_model, cfg)
            and not is_allowed_off_neon(actual_model, cfg)
        ):
            alert_items.append(
                (
                    "non_neon_model",
                    f"non_neon_model:{actual_model.strip().lower()}",
                    f"[Keep Neon Smart] Running on non-Neon model ({actual_model.strip()}). "
                    "Check your model picker or explicit model ID.",
                )
            )

        est_think_tok = estimate_step_thinking_tokens(last_step)
        if est_think_tok is None and event.get("transcriptPath"):
            full_tx = Path(str(event["transcriptPath"])).expanduser().with_name("transcript_full.jsonl")
            if full_tx.is_file():
                full_step = read_last_planner_step(full_tx)
                if full_step is not None and full_step.get("step_index") == raw_step:
                    est_think_tok = estimate_step_thinking_tokens(full_step)

        record = {
            "ts": now.isoformat(),
            "conversation_id": conv_id,
            "step_index": step_index,
            "model": actual_model,
            "requested_model": requested_model,
            "input_tokens": in_tok,
            "cache_read_tokens": cache_tok,
            "total_context": total_ctx,
            "output_tokens": out_tok,
            "thinking_chars": thinking_chars,
            "est_thinking_tokens": est_think_tok,
            "is_cold": is_cold,
            "alerts": [tag for tag, _, _ in alert_items],
        }
        ledger_path = Path(str(cfg["ledger_path"])).expanduser()
        append_ledger(ledger_path, record)

        conv_state["last_logged_step"] = step_index
        if actual_model.strip():
            conv_state["last_model"] = actual_model.strip()
        if is_neon_model(actual_model, cfg) and actual_model.strip():
            conv_state["last_neon_model"] = actual_model.strip()
        elif is_neon_model(requested_model, cfg) and requested_model.strip():
            conv_state["last_neon_model"] = requested_model.strip()
        post_dedup_keys = [dk for _, dk, _ in alert_items]
        post_ep_keys = {"cold_cache", "context_bloat"} | {
            dk for dk in post_dedup_keys if dk.startswith(("non_neon_model:", "off_neon:"))
        }
        fresh_keys = set(
            _mark_and_filter_new_alerts(
                conv_state,
                post_dedup_keys,
                now,
                cooldown_min,
                check_episode_keys=post_ep_keys,
                activate_episode_keys=post_ep_keys,
            )
        )
        if (
            shadow_hit
            and actual_model.strip()
            and not is_neon_model(actual_model, cfg)
            and not is_allowed_off_neon(actual_model, cfg)
        ):
            ep_set = {str(k) for k in (conv_state.get("active_episodes") or [])}
            ep_set.add(f"off_neon:{actual_model.strip().lower()}")
            conv_state["active_episodes"] = sorted(ep_set)
        save_state(state_path, state)

    fresh_items = [(tag, m) for tag, dk, m in alert_items if dk in fresh_keys]
    if not fresh_items:
        return {}

    return _build_system_inject(fresh_items)


def _percentile(values: list[int], pct: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return ordered[idx]


def _format_p50_p95(values: list[int], suffix: str = "") -> str:
    if not values:
        return "n/a"
    return f"{_percentile(values, 50):,} / {_percentile(values, 95):,}{suffix}"


def _format_p50_p90(values: list[int], suffix: str = "") -> str:
    if not values:
        return "n/a"
    return f"{_percentile(values, 50):,} / {_percentile(values, 90):,}{suffix}"


def print_report(
    cfg: dict[str, Any],
    days: int,
    since: str | None = None,
    until: str | None = None,
) -> int:
    try:
        since_dt, until_dt, win_label = resolve_time_window(days, since, until)
    except ValueError as exc:
        print(f"[keep-neon-smart] Error: {exc}", file=sys.stderr)
        return 2

    ledger_path = Path(str(cfg["ledger_path"])).expanduser()
    if not ledger_path.is_file():
        print(f"No telemetry recorded yet at {ledger_path}")
        return 0

    rows: list[dict[str, Any]] = []
    for line in ledger_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if since_dt is not None or until_dt is not None:
            ts = parse_iso_utc(row.get("ts"))
            if ts is not None:
                if since_dt is not None and ts < since_dt:
                    continue
                if until_dt is not None and ts > until_dt:
                    continue
        rows.append(row)

    if not rows:
        if since or until:
            print(f"No telemetry entries in window {win_label} at {ledger_path}")
        else:
            print(f"No telemetry entries in the last {days} day(s) at {ledger_path}")
        return 0

    cold_limit = int(cfg["cold_prefill_tokens"])
    total = len(rows)
    cold_rows = [r for r in rows if r.get("is_cold")]
    cold_over = [r for r in rows if int(r.get("input_tokens") or 0) >= cold_limit]
    shadow_hits = [r for r in rows if "shadow_route" in (r.get("alerts") or [])]
    off_neon_hits = [r for r in rows if "model_switched_off_neon" in (r.get("alerts") or [])]
    bloat_hits = [r for r in rows if "context_bloat" in (r.get("alerts") or [])]
    collapse_hits = [r for r in rows if "thinking_collapse" in (r.get("alerts") or [])]
    models: dict[str, int] = {}
    model_think: dict[str, list[int]] = {}
    model_think_tok: dict[str, list[int]] = {}
    think_toks: list[int] = []
    for r in rows:
        m = str(r.get("model") or "unknown")
        models[m] = models.get(m, 0) + 1
        vals = model_think.setdefault(m, [])
        if r.get("thinking_chars") is not None:
            vals.append(int(r["thinking_chars"]))
        tok_vals = model_think_tok.setdefault(m, [])
        if r.get("est_thinking_tokens") is not None:
            et = int(r["est_thinking_tokens"])
            tok_vals.append(et)
            think_toks.append(et)

    cold_inputs = [int(r.get("input_tokens") or 0) for r in cold_rows]
    think_chars = [int(r["thinking_chars"]) for r in rows if r.get("thinking_chars") is not None]
    total_omitted = total - len(think_chars)

    print(f"Keep Neon Smart Telemetry Report ({ledger_path}, window={win_label})")
    print(f"  Turns logged:       {total}")
    print(f"  Models seen:        {', '.join(f'{k}={v}' for k, v in sorted(models.items()))}")
    print(f"  Cold/high-uncached: {len(cold_rows)} ({len(cold_over)} >= {cold_limit:,} uncached tokens)")
    print(f"  Cold input p50/p95: {_format_p50_p95(cold_inputs)}")
    if think_toks:
        mean_tok = sum(think_toks) // len(think_toks)
        over4k_pct = 100.0 * sum(1 for v in think_toks if v >= 4000) / len(think_toks)
        print(
            f"  Thinking tok p50/p90: {_format_p50_p90(think_toks, ' tok')} "
            f"(mean={mean_tok:,}, >=4k={over4k_pct:.1f}%, n={len(think_toks):,})"
        )
    print(
        f"  Thinking p50/p95:   {_format_p50_p95(think_chars, ' chars')} "
        f"(visible={len(think_chars)}, omitted={total_omitted}, all steps)"
    )
    print("  Thinking by model (visible summary chars, all logged steps):")
    for m in sorted(models):
        m_total = models[m]
        m_vals = model_think[m]
        m_omitted = m_total - len(m_vals)
        print(
            f"    {m}: n={m_total}, visible={len(m_vals)}, omitted={m_omitted}, "
            f"p50/p95={_format_p50_p95(m_vals, ' chars')}"
        )
    print(f"  Shadow routes:      {len(shadow_hits)}")
    print(f"  Off-Neon switches:  {len(off_neon_hits)}")
    print(f"  Context bloat hits: {len(bloat_hits)}")
    print(f"  Thinking collapses: {len(collapse_hits)}")
    return 0


def discover_transcripts(scan_dirs: list[Path]) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()
    if scan_dirs:
        for raw_dir in scan_dirs:
            target = raw_dir.expanduser()
            candidates: list[Path] = []
            if target.is_file() and target.name == "transcript.jsonl":
                candidates = [target]
            elif target.is_dir():
                candidates = sorted(target.rglob("transcript.jsonl"))
            for cand in candidates:
                resolved = cand.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    found.append(cand)
        return found

    home = Path.home()
    for pattern in DEFAULT_SCAN_PATTERNS:
        for cand in sorted(home.glob(pattern)):
            if not cand.is_file():
                continue
            resolved = cand.resolve()
            if resolved not in seen:
                seen.add(resolved)
                found.append(cand)
    return found


def _anon_session_id(path: Path) -> str:
    parts = path.parts
    raw_id = str(path.parent)
    for idx, part in enumerate(parts):
        if part == "brain" and idx + 1 < len(parts):
            raw_id = parts[idx + 1]
            break
    digest = hashlib.sha256(raw_id.encode("utf-8")).hexdigest()[:8]
    return f"s-{digest}"


def print_scan(
    cfg: dict[str, Any],
    days: int,
    scan_dirs: list[Path],
    since: str | None = None,
    until: str | None = None,
) -> int:
    try:
        since_dt, until_dt, win_label = resolve_time_window(days, since, until)
    except ValueError as exc:
        print(f"[keep-neon-smart] Error: {exc}", file=sys.stderr)
        return 2

    transcripts = discover_transcripts(scan_dirs)
    if not transcripts:
        print("No Antigravity transcript.jsonl files found to scan.")
        return 0

    since_ts = since_dt.timestamp() if since_dt is not None else None

    cold_limit = int(cfg.get("cold_prefill_tokens", 45000))
    max_ctx_limit = int(cfg.get("max_context_tokens", 250000))
    min_out = int(cfg.get("min_output_tokens_for_thinking_check", 400))
    min_think = int(cfg.get("min_thinking_chars_on_nontrivial", 40))

    sessions_matched = 0
    total_steps = 0
    models: dict[str, int] = {}
    model_think: dict[str, list[int]] = {}
    model_think_tok: dict[str, list[int]] = {}
    model_warm_tok: dict[str, list[int]] = {}
    model_cold_tok: dict[str, list[int]] = {}
    think_chars: list[int] = []
    think_toks: list[int] = []
    cold_inputs: list[int] = []
    shadow_count = 0
    off_neon_events: list[str] = []
    non_neon_starts: dict[str, int] = {}
    bloat_steps = 0
    bloat_sessions = 0
    collapse_count = 0

    for tx_path in transcripts:
        if since_ts is not None:
            try:
                if tx_path.stat().st_mtime < since_ts:
                    continue
            except OSError:
                continue
        try:
            raw_lines = tx_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue

        dedup_steps: dict[int, dict[str, Any]] = {}
        unindexed_steps: list[dict[str, Any]] = []
        order_keys: list[int] = []
        for line in raw_lines:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict) or obj.get("type") != "PLANNER_RESPONSE":
                continue
            if since_dt is not None or until_dt is not None:
                created = parse_iso_utc(obj.get("created_at"))
                if created is not None:
                    if since_dt is not None and created < since_dt:
                        continue
                    if until_dt is not None and created > until_dt:
                        continue
            raw_idx = obj.get("step_index")
            if isinstance(raw_idx, int) and raw_idx >= 0:
                if raw_idx not in dedup_steps:
                    order_keys.append(raw_idx)
                dedup_steps[raw_idx] = obj
            else:
                unindexed_steps.append(obj)

        session_steps = [dedup_steps[k] for k in order_keys] + unindexed_steps
        if not session_steps:
            continue

        needed_indices = {
            s["step_index"]
            for s in session_steps
            if isinstance(s.get("step_index"), int)
            and ("content" in (s.get("truncated_fields") or []) or "tool_calls" in (s.get("truncated_fields") or []))
        }
        if needed_indices:
            full_tx = tx_path.with_name("transcript_full.jsonl")
            if full_tx.is_file():
                try:
                    full_by_idx: dict[int, dict[str, Any]] = {}
                    for fline in full_tx.read_text(encoding="utf-8", errors="replace").splitlines():
                        if '"PLANNER_RESPONSE"' not in fline:
                            continue
                        try:
                            fobj = json.loads(fline)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(fobj, dict) and fobj.get("type") == "PLANNER_RESPONSE":
                            fidx = fobj.get("step_index")
                            if isinstance(fidx, int) and fidx in needed_indices:
                                full_by_idx[fidx] = fobj
                    if full_by_idx:
                        session_steps = [
                            full_by_idx.get(s.get("step_index"), s)  # type: ignore[arg-type]
                            for s in session_steps
                        ]
                except OSError:
                    pass

        sessions_matched += 1
        anon_id = _anon_session_id(tx_path)
        prev_model = ""
        session_had_bloat = False

        first_model = str(session_steps[0].get("model") or "").strip()
        if first_model and not is_neon_model(first_model, cfg) and not is_allowed_off_neon(first_model, cfg):
            non_neon_starts[first_model] = non_neon_starts.get(first_model, 0) + 1

        for step in session_steps:
            total_steps += 1
            actual_model = str(step.get("model") or "unknown").strip() or "unknown"
            models[actual_model] = models.get(actual_model, 0) + 1

            in_tok = int(step.get("input_tokens") or 0)
            cache_tok = int(step.get("cache_read_tokens") or 0)
            total_ctx = in_tok + cache_tok
            out_tok = int(step.get("output_tokens") or 0)
            has_thinking = "thinking" in step and step.get("thinking") is not None
            t_text = step.get("thinking") if has_thinking else None
            t_len: int | None = len(t_text) if isinstance(t_text, str) else None
            c_text = step.get("content")
            c_len = len(c_text) if isinstance(c_text, str) else 0
            has_tools = bool(step.get("tool_calls"))

            vals = model_think.setdefault(actual_model, [])
            if t_len is not None:
                vals.append(t_len)
                think_chars.append(t_len)

            t_tok_vals = model_think_tok.setdefault(actual_model, [])
            w_tok_vals = model_warm_tok.setdefault(actual_model, [])
            c_tok_vals = model_cold_tok.setdefault(actual_model, [])
            est_tok = estimate_step_thinking_tokens(step)
            if est_tok is not None:
                t_tok_vals.append(est_tok)
                think_toks.append(est_tok)
                if in_tok >= cold_limit:
                    c_tok_vals.append(est_tok)
                else:
                    w_tok_vals.append(est_tok)

            if is_shadow_route(actual_model, "", cfg):
                shadow_count += 1

            if prev_model and is_model_switched_off_neon(prev_model, actual_model, cfg):
                off_neon_events.append(f"{anon_id}: {prev_model}->{actual_model}")
            prev_model = actual_model

            if is_neon_model(actual_model, cfg):
                if in_tok >= cold_limit:
                    cold_inputs.append(in_tok)
                elif max_ctx_limit > 0 and total_ctx >= max_ctx_limit:
                    bloat_steps += 1
                    session_had_bloat = True

                if t_len is not None and not has_tools and out_tok >= min_out and t_len < min_think:
                    collapse_count += 1
                elif is_omitted_thinking_collapse(t_len, has_tools, out_tok, c_len, cfg):
                    collapse_count += 1

        if session_had_bloat:
            bloat_sessions += 1

    if total_steps == 0:
        if since or until:
            print(f"No Antigravity transcript steps found in window {win_label}.")
        else:
            print(f"No Antigravity transcript steps found in the last {days} day(s).")
        return 0

    total_omitted = total_steps - len(think_chars)
    unique_off = list(dict.fromkeys(off_neon_events))
    off_samples = ", ".join(unique_off[:5])
    off_suffix = f" [{off_samples}]" if off_samples else ""
    non_neon_total = sum(non_neon_starts.values())
    non_neon_breakdown = ", ".join(f"{k}={v}" for k, v in sorted(non_neon_starts.items()))
    non_neon_suffix = f" ({non_neon_breakdown})" if non_neon_breakdown else ""

    print(f"Keep Neon Smart Transcript Scan (read-only, window={win_label}, sessions={sessions_matched})")
    print(f"  Steps scanned:          {total_steps:,}")
    print(f"  Models seen:            {', '.join(f'{k}={v}' for k, v in sorted(models.items()))}")
    print(
        f"  High-uncached Neon:     {len(cold_inputs)} step(s) >= {cold_limit:,} uncached tokens "
        f"(p50/p95: {_format_p50_p95(cold_inputs)})"
    )
    if think_toks:
        mean_tok = sum(think_toks) // len(think_toks)
        over4k_pct = 100.0 * sum(1 for v in think_toks if v >= 4000) / len(think_toks)
        print(
            f"  Thinking tok p50/p90:   {_format_p50_p90(think_toks, ' tok')} "
            f"(mean={mean_tok:,}, >=4k={over4k_pct:.1f}%, n={len(think_toks):,})"
        )
        print("  Thinking tokens by model (est. output minus visible/tool tokens, p50 / p90):")
        for m in sorted(models):
            all_t = model_think_tok[m]
            warm_t = model_warm_tok[m]
            cold_t = model_cold_tok[m]
            m_mean = f"{sum(all_t) // len(all_t):,}" if all_t else "n/a"
            print(
                f"    {m}: n={len(all_t)}, all={_format_p50_p90(all_t)} (mean={m_mean}), "
                f"warm={_format_p50_p90(warm_t)} (n={len(warm_t)}), "
                f"cold={_format_p50_p90(cold_t)} (n={len(cold_t)})"
            )
    print(
        f"  Thinking p50/p95:       {_format_p50_p95(think_chars, ' chars')} "
        f"(visible={len(think_chars)}, omitted={total_omitted}, all steps)"
    )
    print("  Thinking by model (visible summary chars, all logged steps):")
    for m in sorted(models):
        m_total = models[m]
        m_vals = model_think[m]
        m_omitted = m_total - len(m_vals)
        print(
            f"    {m}: n={m_total}, visible={len(m_vals)}, omitted={m_omitted}, "
            f"p50/p95={_format_p50_p95(m_vals, ' chars')}"
        )
    print(f"  Shadow (-s) routes:     {shadow_count}")
    print(f"  Mid-chat off-Neon:      {len(off_neon_events)} transition(s){off_suffix}")
    print(f"  Non-Neon start chats:   {non_neon_total} session(s){non_neon_suffix}")
    print(f"  Context bloat (>={max_ctx_limit // 1000}k): {bloat_steps} step(s) across {bloat_sessions} session(s)")
    print(f"  Thinking collapses:     {collapse_count}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Antigravity Keep Neon Smart hook and telemetry reporter.")
    parser.add_argument("--report", action="store_true", help="Print summary report from the telemetry ledger.")
    parser.add_argument(
        "--scan",
        action="store_true",
        help="Scan local Antigravity transcript.jsonl files without modifying state (read-only).",
    )
    parser.add_argument(
        "--scan-dir",
        action="append",
        default=[],
        help="Directory or transcript.jsonl path to scan with --scan (repeatable).",
    )
    parser.add_argument("--days", type=int, default=7, help="Report/scan window in days (0 = all time, default: 7).")
    parser.add_argument(
        "--since",
        default="",
        help="Inclusive UTC start date (YYYY-MM-DD or ISO-8601) for --scan or --report (overrides --days).",
    )
    parser.add_argument(
        "--until",
        default="",
        help="Inclusive UTC end date (YYYY-MM-DD or ISO-8601) for --scan or --report (overrides --days).",
    )
    parser.add_argument("--config", default="", help="Optional path to thresholds.json.")
    args = parser.parse_args()

    cfg = load_config(Path(args.config) if args.config else None)
    if args.scan:
        return print_scan(
            cfg,
            args.days,
            [Path(p) for p in args.scan_dir],
            since=args.since or None,
            until=args.until or None,
        )
    if args.report:
        return print_report(cfg, args.days, since=args.since or None, until=args.until or None)

    raw = sys.stdin.read()
    if not raw.strip():
        print("{}")
        return 0
    try:
        event = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(f"[keep-neon-smart] Warning: invalid hook JSON on stdin: {exc}", file=sys.stderr)
        print("{}")
        return 0

    now = datetime.now(timezone.utc)
    hook_event = str(event.get("hookEventName") or "")
    if hook_event == "PreInvocation":
        out = handle_pre_invocation(event, cfg, now)
    elif hook_event == "PostInvocation":
        out = handle_post_invocation(event, cfg, now)
    else:
        print(f"[keep-neon-smart] Warning: unhandled hookEventName '{hook_event}'", file=sys.stderr)
        out = {}

    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
