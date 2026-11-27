"""Application launcher for the Streamlit multipage app."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
APP_ENTRY = PROJECT_ROOT / "app" / "main.py"


def main() -> int:
    """Launch Streamlit pointing to `app/main.py` from any working directory."""
    if not APP_ENTRY.is_file():
        raise FileNotFoundError(f"Streamlit entry script not found: {APP_ENTRY}")

    command = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(APP_ENTRY),
        *sys.argv[1:],
    ]
    return subprocess.call(command, cwd=str(PROJECT_ROOT))


if __name__ == "__main__":
    raise SystemExit(main())
