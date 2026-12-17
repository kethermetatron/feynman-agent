#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export FEYNMAN_HOME="${ROOT_DIR}"
export STREAMLIT_BROWSER_GATHER_USAGE_STATS=false
export ANONYMIZED_TELEMETRY=False
export CHROMA_TELEMETRY=False

if [ -x "${ROOT_DIR}/.venv/bin/python" ]; then
  exec "${ROOT_DIR}/.venv/bin/python" -m feynman_agent.launcher "$@"
fi

PYTHON_BIN="${PYTHON:-python3}"
if ! command -v "${PYTHON_BIN}" >/dev/null 2>&1; then
  echo "[ERROR] Python 3.11+ not found. Please install Python 3.11+ or Conda." >&2
  exit 1
fi

echo "[Setup] First run detected. Creating .venv and installing Feynman Agent..."
"${PYTHON_BIN}" -m venv "${ROOT_DIR}/.venv"
"${ROOT_DIR}/.venv/bin/python" -m pip install -e "${ROOT_DIR}"
exec "${ROOT_DIR}/.venv/bin/python" -m feynman_agent.launcher "$@"
