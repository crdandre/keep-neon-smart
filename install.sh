#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GEMINI_HOOKS_FILE="${GEMINI_HOOKS_FILE:-$HOME/.gemini/config/hooks.json}"
HOOK_SCRIPT="$REPO_DIR/keep_neon_smart.py"

DRY_RUN=0
UNINSTALL=0

usage() {
  cat <<'EOF'
Usage: ./install.sh [options]

Registers or removes the keep-neon-smart PreInvocation/PostInvocation hook in
~/.gemini/config/hooks.json while preserving existing user hooks.

Options:
  --hooks-file PATH  Override target hooks.json (default: ~/.gemini/config/hooks.json)
  --dry-run          Show planned changes without modifying files
  --uninstall        Remove the keep-neon-smart entry from hooks.json
  -h, --help         Show this help text
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --hooks-file)
      [[ $# -ge 2 ]] || { echo "Error: --hooks-file requires a path" >&2; exit 2; }
      GEMINI_HOOKS_FILE="$2"
      shift 2
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --uninstall)
      UNINSTALL=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ ! -f "$HOOK_SCRIPT" ]]; then
  echo "Error: missing hook script at $HOOK_SCRIPT" >&2
  exit 1
fi

if [[ "$DRY_RUN" -eq 1 ]]; then
  if [[ "$UNINSTALL" -eq 1 ]]; then
    echo "[dry-run] remove keep-neon-smart entry from $GEMINI_HOOKS_FILE"
  else
    echo "[dry-run] merge keep-neon-smart PreInvocation/PostInvocation hook -> $GEMINI_HOOKS_FILE"
  fi
  exit 0
fi

python3 - "$GEMINI_HOOKS_FILE" "$HOOK_SCRIPT" "$UNINSTALL" <<'PY'
import json
import os
import shlex
import sys
import tempfile
from pathlib import Path

hooks_path = Path(sys.argv[1]).expanduser()
hook_script = sys.argv[2]
uninstall = sys.argv[3] == "1"


def is_owned_entry(entry: object) -> bool:
    if not isinstance(entry, dict):
        return False
    for phase in ("PreInvocation", "PostInvocation"):
        items = entry.get(phase)
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, dict) and "keep_neon_smart.py" in str(item.get("command", "")):
                return True
    return False


def atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, indent=2) + "\n")
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


if hooks_path.is_file():
    try:
        data = json.loads(hooks_path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(
            f"skip     {hooks_path} (malformed JSON: {exc}, file left untouched)",
            file=sys.stderr,
        )
        raise SystemExit(0)
    if not isinstance(data, dict):
        print(
            f"skip     {hooks_path} (top-level JSON is {type(data).__name__}, expected object, file left untouched)",
            file=sys.stderr,
        )
        raise SystemExit(0)
else:
    data = {}

if uninstall:
    if "keep-neon-smart" in data:
        if not is_owned_entry(data["keep-neon-smart"]):
            print(
                f"skip     keep-neon-smart in {hooks_path} (not owned by keep-neon-smart)",
                file=sys.stderr,
            )
            raise SystemExit(0)
        del data["keep-neon-smart"]
        atomic_write_json(hooks_path, data)
        print(f"removed  keep-neon-smart from {hooks_path}")
    else:
        print(f"ok       keep-neon-smart not present in {hooks_path}")
    raise SystemExit(0)

if "keep-neon-smart" in data and not is_owned_entry(data["keep-neon-smart"]):
    print(
        f"skip     keep-neon-smart in {hooks_path} (existing entry not owned by keep-neon-smart)",
        file=sys.stderr,
    )
    raise SystemExit(0)

cmd = f"python3 {shlex.quote(hook_script)}"
desired = {
    "PreInvocation": [
        {
            "type": "command",
            "command": cmd,
            "timeout": 5,
        }
    ],
    "PostInvocation": [
        {
            "type": "command",
            "command": cmd,
            "timeout": 5,
        }
    ],
}

if data.get("keep-neon-smart") == desired:
    print(f"ok       {hooks_path} (keep-neon-smart up to date)")
else:
    data["keep-neon-smart"] = desired
    atomic_write_json(hooks_path, data)
    print(f"hooks    {hooks_path} (merged keep-neon-smart)")
PY
