"""Tests for install.sh hook registration and safety checks."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess

REPO_ROOT = Path(__file__).resolve().parent.parent
INSTALL_SH = REPO_ROOT / "install.sh"


def _run(hooks_file: Path, *extra_args: str) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(hooks_file.parent),
        "GEMINI_HOOKS_FILE": str(hooks_file),
    }
    return subprocess.run(
        ["bash", str(INSTALL_SH), *extra_args],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_install_merges_is_idempotent_and_uninstalls_preserving_user_hooks(tmp_path: Path) -> None:
    hooks_file = tmp_path / "hooks.json"
    hooks_file.write_text(
        json.dumps({"user-custom": {"Stop": [{"type": "command", "command": "echo hi"}]}}, indent=2),
        encoding="utf-8",
    )

    dry = _run(hooks_file, "--dry-run")
    assert dry.returncode == 0, dry.stderr
    assert "[dry-run] merge keep-neon-smart" in dry.stdout
    assert "keep-neon-smart" not in json.loads(hooks_file.read_text(encoding="utf-8"))

    first = _run(hooks_file)
    assert first.returncode == 0, first.stderr
    merged = json.loads(hooks_file.read_text(encoding="utf-8"))
    assert "user-custom" in merged
    assert "keep-neon-smart" in merged
    assert "PreInvocation" in merged["keep-neon-smart"]
    assert "PostInvocation" in merged["keep-neon-smart"]
    assert "keep_neon_smart.py" in merged["keep-neon-smart"]["PreInvocation"][0]["command"]

    second = _run(hooks_file)
    assert second.returncode == 0, second.stderr
    assert "up to date" in second.stdout

    un = _run(hooks_file, "--uninstall")
    assert un.returncode == 0, un.stderr
    after = json.loads(hooks_file.read_text(encoding="utf-8"))
    assert "user-custom" in after
    assert "keep-neon-smart" not in after


def test_install_leaves_malformed_list_and_foreign_hooks_untouched(tmp_path: Path) -> None:
    # 1. Malformed JSON must be left untouched with a stderr warning.
    malformed = tmp_path / "bad_hooks.json"
    malformed.write_text("{not valid json", encoding="utf-8")
    p1 = _run(malformed)
    assert p1.returncode == 0
    assert malformed.read_text(encoding="utf-8") == "{not valid json"
    assert "malformed JSON" in p1.stderr

    # 2. Valid non-object JSON (e.g. list) must be left untouched.
    list_hooks = tmp_path / "list_hooks.json"
    list_hooks.write_text('["keep-me"]\n', encoding="utf-8")
    p2 = _run(list_hooks)
    assert p2.returncode == 0
    assert list_hooks.read_text(encoding="utf-8") == '["keep-me"]\n'
    assert "expected object" in p2.stderr

    # 3. Foreign user-owned entry named 'keep-neon-smart' must not be overwritten or deleted.
    foreign = tmp_path / "foreign_hooks.json"
    foreign_payload = {"keep-neon-smart": {"Stop": [{"type": "command", "command": "echo user-owned"}]}}
    foreign.write_text(json.dumps(foreign_payload, indent=2), encoding="utf-8")
    p3 = _run(foreign)
    assert p3.returncode == 0
    assert json.loads(foreign.read_text(encoding="utf-8")) == foreign_payload
    assert "not owned by keep-neon-smart" in p3.stderr

    p4 = _run(foreign, "--uninstall")
    assert p4.returncode == 0
    assert json.loads(foreign.read_text(encoding="utf-8")) == foreign_payload
