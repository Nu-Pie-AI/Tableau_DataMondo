"""Build the ``.twbx`` for a spec (docs/spec.md section 8): extract, workbook, checks, zip."""

from __future__ import annotations

import logging
import re
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Any

from app.tableau_builder.spec import Spec
from app.tableau_builder.tableau import hyper, package, twb, validate

log = logging.getLogger(__name__)


class ExportFailed(Exception):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


def safe_stem(text: str, fallback: str = "Dashboard") -> str:
    """A file name part that works on Windows, macOS and in a zip."""
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", text)
    stem = " ".join(stem.split()).strip(" .")[:80]
    return stem or fallback


def ensure_extract(parquet: Path, profile: dict[str, Any]) -> Path:
    """The dataset's ``.hyper`` extract, written once next to its Parquet copy.

    Hyper writes on local disk first: storage may be a Cloud Storage mount, which handles one
    plain copy well but not a database's random writes."""
    target = parquet.with_name("extract.hyper")
    if not target.exists():
        with tempfile.TemporaryDirectory(prefix="extract-") as work:
            local = Path(work) / "extract.hyper"
            hyper.write_hyper(parquet, profile, local)
            partial = target.with_name(f"extract-{uuid.uuid4().hex}.partial")
            shutil.copyfile(local, partial)
            partial.replace(target)
    return target


def build_twbx(
    spec: Spec, profile: dict[str, Any], parquet: Path, file_name: str, target: Path
) -> Path:
    """Writes ``target`` (a .twbx) and answers it. Raises ``ExportFailed`` when a check fails."""
    extract = ensure_extract(parquet, profile)
    data_stem = safe_stem(Path(file_name).stem, "data")
    hyper_entry = f"Data/Extracts/{data_stem}.hyper"
    xml, _, _ = twb.build_twb(spec, profile, caption=data_stem, hyper_path=hyper_entry)
    found = validate.problems(xml)
    if found:
        log.error("export check failed: %s", "; ".join(found[:5]))
        raise ExportFailed(found)
    package.package(xml, f"{safe_stem(spec.title)}.twb", extract, hyper_entry, target)
    return target
