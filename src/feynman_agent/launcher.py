"""One-command launcher for Feynman Agent Streamlit Web UI (source, pipx/uvx, and Portable ZIP)."""

from __future__ import annotations

import argparse
import importlib.util
import os
import socket
import sys
from pathlib import Path
from typing import Optional, Sequence


def _resolve_streamlit_app_path() -> str:
    spec = importlib.util.find_spec("feynman_agent.adapters.app_streamlit")
    if spec is None or not spec.origin:
        raise RuntimeError("Could not locate feynman_agent.adapters.app_streamlit module.")
    return str(Path(spec.origin).resolve())


def find_available_port(preferred: int = 8501, max_tries: int = 20) -> int:
    """Return `preferred` if free on localhost, else the next available port."""
    for offset in range(max_tries):
        candidate = preferred + offset
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", candidate))
                return candidate
            except OSError:
                continue
    return preferred


def main(argv: Optional[Sequence[str]] = None) -> None:
    parser = argparse.ArgumentParser(
        prog="feynman-ui",
        description="Launch Feynman Agent interactive Web UI.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8501,
        help="Preferred localhost port (auto-increments if already in use).",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Do not automatically open the browser window.",
    )
    args = parser.parse_args(argv)

    port = find_available_port(args.port)
    app_path = _resolve_streamlit_app_path()

    # Prevent first-run Streamlit telemetry/email prompt from blocking double-click launches
    os.environ.setdefault("STREAMLIT_BROWSER_GATHER_USAGE_STATS", "false")
    os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
    os.environ.setdefault("CHROMA_TELEMETRY", "False")

    from streamlit.web import cli as stcli

    sys.argv = [
        "streamlit",
        "run",
        app_path,
        "--server.port",
        str(port),
        "--server.headless",
        "true" if args.headless else "false",
        "--browser.gatherUsageStats",
        "false",
    ]
    raise SystemExit(stcli.main())


if __name__ == "__main__":
    main()
