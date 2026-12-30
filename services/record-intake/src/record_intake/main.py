"""Entrypoint for running Record Intake Service with WindowsSelectorEventLoopPolicy."""

from __future__ import annotations

import asyncio
import sys

import uvicorn


def main() -> None:
    """Configure Windows selector loop for async psycopg and start uvicorn."""
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    uvicorn.run(
        "record_intake.api.app:create_app",
        factory=True,
        host="0.0.0.0",
        port=8001,
    )


if __name__ == "__main__":
    main()
