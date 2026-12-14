"""``.twb`` + ``.hyper`` -> ``.twbx`` (a zip): ``<name>.twb`` at the root and the extract under
``Data/Extracts/``."""

from __future__ import annotations

import zipfile
from pathlib import Path


def package(twb: bytes, twb_name: str, hyper: Path, hyper_entry: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr(twb_name, twb)
        z.write(hyper, hyper_entry)
