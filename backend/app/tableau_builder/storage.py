"""Files of the agent: uploads, their Parquet copies and built workbooks, under
``<storage_dir>/org/<org_id>/`` (docs/spec.md section 3). Deployed, ``storage_dir`` is a Cloud
Storage bucket mounted into Cloud Run, so plain file calls work in both places."""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path


class Storage:
    def __init__(self, root: Path) -> None:
        self.root = root

    def org_dir(self, org_id: uuid.UUID) -> Path:
        return self.root / "org" / str(org_id)

    def dataset_dir(self, org_id: uuid.UUID, dataset_id: uuid.UUID) -> Path:
        return self.org_dir(org_id) / "datasets" / str(dataset_id)

    def export_dir(self, org_id: uuid.UUID, dashboard_id: uuid.UUID) -> Path:
        return self.org_dir(org_id) / "exports" / str(dashboard_id)

    def relative(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def absolute(self, relative: str) -> Path:
        path = (self.root / relative).resolve()
        if self.root not in path.parents:
            raise ValueError("path outside storage")
        return path

    @staticmethod
    def remove(path: Path) -> None:
        shutil.rmtree(path, ignore_errors=True)
