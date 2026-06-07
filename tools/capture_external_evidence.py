"""Repository wrapper for the packaged external evidence capture helper."""

from __future__ import annotations

import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from superbot.control.external_evidence_capture import main


if __name__ == "__main__":
    main(sys.argv[1:])
