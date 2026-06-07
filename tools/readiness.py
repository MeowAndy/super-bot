"""Repository wrapper for the packaged readiness command."""

from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from superbot.control.readiness import main  # noqa: E402


if __name__ == "__main__":
    main()
