#!/usr/bin/env bash
# macOS / Linux bootstrap: venv, package, browser engine.
set -euo pipefail
cd "$(dirname "$0")/.."

python="${PYTHON:-python3}"
command -v "$python" >/dev/null || { echo "python3 not found" >&2; exit 1; }

"$python" -m venv .venv
# shellcheck disable=SC1091
. .venv/bin/activate

pip install -U pip
pip install -e ".[render,media]"
python -m playwright install chromium

if [ "$(uname)" = "Darwin" ]; then
  command -v ffmpeg >/dev/null || echo "tip: brew install ffmpeg (needed for HLS/DASH video)"
else
  command -v ffmpeg >/dev/null || echo "tip: install ffmpeg with your package manager (needed for HLS/DASH video)"
fi

echo
echo "ready. activate with: . .venv/bin/activate"
echo "try: sitegrab --help"
