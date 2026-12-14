"""``.twb`` + ``.hyper`` extracts -> ``.twbx`` (a zip): ``<name>.twb`` at the root and one extract
per data file under ``Data/Extracts/``."""

from __future__ import annotations

import zipfile
from pathlib import Path


def package(
    twb: bytes, twb_name: str, hyper: Path | dict[str, Path], hyper_entry: str, target: Path
) -> None:
    """``hyper`` is one extract (at ``hyper_entry``), or the extracts by their zip entry."""
    extracts = hyper if isinstance(hyper, dict) else {hyper_entry: hyper}
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr(twb_name, twb)
        for entry, path in extracts.items():
            z.write(path, entry)
