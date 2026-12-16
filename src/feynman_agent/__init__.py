"""Feynman Agent — Headless Agentic RAG & Feynman Technique Tutor."""

import logging
import sys

__all__ = ["__version__", "configure_logging"]
__version__ = "0.1.0"


def configure_logging(level: int = logging.INFO) -> None:
    """Configure package logging to stderr only (critical for MCP stdio safety)."""
    logger = logging.getLogger("feynman_agent")
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        formatter = logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%H:%M:%S",
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    logger.setLevel(level)
    logger.propagate = False
