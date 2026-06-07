"""Version fingerprint helpers for learned plugin sources."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from pathlib import Path


def fingerprint_paths(paths: Iterable[str | Path], *, root: str | Path | None = None) -> str:
    """Return a stable SHA-256 fingerprint for a set of files."""

    root_path = Path(root).resolve() if root is not None else None
    digest = hashlib.sha256()
    for path_value in sorted(Path(path).resolve() for path in paths):
        if not path_value.is_file():
            continue
        display_path = path_value
        if root_path is not None:
            try:
                display_path = path_value.relative_to(root_path)
            except ValueError:
                display_path = path_value
        digest.update(str(display_path).replace("\\", "/").encode("utf-8"))
        digest.update(b"\0")
        digest.update(path_value.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()
