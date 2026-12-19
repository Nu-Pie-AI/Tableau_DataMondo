"""Build the ``.twbx`` for a spec (docs/spec.md section 8): extract, workbook, checks, zip."""

from __future__ import annotations

import hashlib
import logging
import re
import shutil
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.tableau_builder.spec import FIRST_SOURCE, Spec
from app.tableau_builder.tableau import hyper, package, twb, validate


def _writer_id() -> str:
    """A short hash of the code that writes workbooks: the feature's Python files. A stored
    workbook is kept only while this matches, so a fix to the writer reaches old versions."""
    root = Path(__file__).resolve().parents[1]
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*.py")):
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


WRITER_ID = _writer_id()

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


@dataclass(frozen=True)
class DataFile:
    """One data source of the dashboard: its key, profile, Parquet copy and file name."""

    key: str
    profile: dict[str, Any]
    parquet: Path
    file_name: str


def build_twbx(
    spec: Spec,
    profile: dict[str, Any] | list[DataFile],
    parquet: Path | None = None,
    file_name: str = "",
    target: Path | None = None,
) -> Path:
    """Writes ``target`` (a .twbx) and answers it. Raises ``ExportFailed`` when a check fails.

    ``profile`` is the list of the dashboard's data files, or (one file) its profile followed by
    ``parquet`` and ``file_name``."""
    assert target is not None
    files = (
        profile
        if isinstance(profile, list)
        else [DataFile(FIRST_SOURCE, profile, parquet, file_name)]  # type: ignore[arg-type]
    )
    used = {c.source for c in spec.charts} | {f.source for f in spec.filters}
    files = [f for f in files if f.key in used] or files[:1]
    sources: list[twb.Source] = []
    extracts: dict[str, Path] = {}
    taken: set[str] = set()
    for f in files:
        stem = safe_stem(Path(f.file_name).stem, "data")
        caption, n = stem, 2
        while caption.casefold() in taken:
            caption, n = f"{stem} ({n})", n + 1
        taken.add(caption.casefold())
        entry = f"Data/Extracts/{caption}.hyper"
        extracts[entry] = ensure_extract(f.parquet, f.profile)
        sources.append(twb.Source(f.key, f.profile, caption, entry))
    xml, _, _ = twb.build_twb(spec, sources=sources)
    found = validate.problems(xml)
    if found:
        log.error("export check failed: %s", "; ".join(found[:5]))
        raise ExportFailed(found)
    package.package(xml, f"{safe_stem(spec.title)}.twb", extracts, "", target)
    return target
