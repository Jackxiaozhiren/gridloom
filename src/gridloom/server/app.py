"""HTTP API for Gridloom.

The server is a thin adapter: request validation, dataset registry, and error
mapping. All computation happens in :mod:`gridloom.engine`.

Security posture:

* Only datasets known to the registry can be read; joins are constrained to the
  bundled samples and the configured data directory.
* Specs are validated before execution and expressions run in the sandboxed
  evaluator, never through ``eval`` on raw text.
* Uploads live in memory and disappear when the process exits.
"""

from __future__ import annotations

import hashlib
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import __version__
from ..config import Settings, load_settings
from ..engine.pipeline import RunResult, make_loader, run_pipeline
from ..engine.spec import parse_spec
from ..engine.table import Table
from ..errors import DataError, GridloomError, LLMError
from ..io import (
    SAMPLE_DIR,
    load_table,
    read_csv_text,
    read_json_text,
    to_markdown,
)
from ..llm.planner import plan

MAX_HTTP_ROWS = 200_000
MAX_PREVIEW = 500
PREVIEW_ROWS = 40


@dataclass
class Dataset:
    id: str
    name: str
    kind: str  # "sample" | "upload" | "file"
    description: str = ""
    path: Path | None = None
    table: Table | None = field(default=None, repr=False)
    source_name: str = ""

    def load(self) -> Table:
        if self.table is not None:
            return self.table
        if self.path is None:
            raise DataError(f"dataset {self.id!r} has no backing data")
        return load_table(self.path, max_rows=MAX_HTTP_ROWS)


class DatasetRegistry:
    """Samples bundled with the package, files in GRIDLOOM_DATA_DIR, uploads."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._uploads: dict[str, Dataset] = {}
        self._cache: dict[str, tuple[float, Table]] = {}
        self._lock = threading.Lock()

    # -- catalog -------------------------------------------------------
    def catalog(self) -> list[Dataset]:
        items: list[Dataset] = []
        for path in sorted(SAMPLE_DIR.glob("*.csv")):
            items.append(
                Dataset(
                    id=path.stem,
                    name=path.stem.replace("_", " ").title(),
                    kind="sample",
                    description="bundled sample",
                    path=path,
                )
            )
        data_dir = self.settings.data_dir
        if data_dir.is_dir():
            for path in sorted(data_dir.glob("*")):
                if path.suffix.lower() not in {".csv", ".json", ".jsonl", ".tsv"}:
                    continue
                items.append(
                    Dataset(
                        id=f"file:{path.stem}",
                        name=path.name,
                        kind="file",
                        description=str(path),
                        path=path,
                    )
                )
        with self._lock:
            items.extend(self._uploads.values())
        return items

    def find(self, dataset_id: str) -> Dataset:
        for item in self.catalog():
            if item.id == dataset_id:
                return item
        available = ", ".join(item.id for item in self.catalog()) or "(none)"
        raise DataError(f"unknown dataset {dataset_id!r}; available: {available}")

    def load(self, dataset_id: str) -> tuple[Dataset, Table]:
        item = self.find(dataset_id)
        with self._lock:
            cached = self._cache.get(item.id)
            if cached is not None and item.path is not None:
                try:
                    mtime = item.path.stat().st_mtime
                except OSError:
                    mtime = 0.0
                if cached[0] == mtime:
                    return item, cached[1]
        table = item.load()
        if item.path is not None:
            with self._lock:
                self._cache[item.id] = (item.path.stat().st_mtime, table)
        return item, table

    def add_upload(self, filename: str, payload: bytes) -> Dataset:
        suffix = Path(filename).suffix.lower()
        if suffix in {".csv", ".tsv", ".txt"}:
            text = payload.decode("utf-8-sig", errors="replace")
            table = read_csv_text(text, delimiter="\t" if suffix == ".tsv" else None)
        elif suffix == ".json":
            table = read_json_text(payload.decode("utf-8", errors="replace"), filename)
        else:
            raise DataError(
                f"unsupported upload type {suffix or '(none)'}; use .csv, .tsv or .json"
            )
        if len(table) > MAX_HTTP_ROWS:
            raise DataError(f"uploaded table has {len(table)} rows; limit is {MAX_HTTP_ROWS}")
        digest = hashlib.sha256(payload).hexdigest()[:10]
        dataset = Dataset(
            id=f"upload:{digest}",
            name=filename,
            kind="upload",
            description="uploaded this session",
            table=table,
            source_name=filename,
        )
        with self._lock:
            self._uploads[dataset.id] = dataset
        return dataset

    def remove(self, dataset_id: str) -> None:
        with self._lock:
            if dataset_id not in self._uploads:
                raise DataError("only uploaded datasets can be removed")
            self._uploads.pop(dataset_id)
            self._cache.pop(dataset_id, None)

    def join_loader(self) -> Callable[[str], Table]:
        roots = [SAMPLE_DIR, self.settings.data_dir]
        return make_loader(SAMPLE_DIR, roots)


@dataclass
class AppState:
    settings: Settings
    registry: DatasetRegistry


def _dataset_payload(dataset: Dataset, table: Table | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": dataset.id,
        "name": dataset.name,
        "kind": dataset.kind,
        "description": dataset.description,
    }
    if table is not None:
        payload["rows"] = len(table)
        payload["columns"] = table.profile()
    return payload


class RunRequest(BaseModel):
    dataset: str = Field(min_length=1)
    spec: Any = Field(description="pipeline spec object or list of steps")
    preview_limit: int = Field(default=PREVIEW_ROWS, ge=1, le=MAX_PREVIEW)


class PlanRequest(BaseModel):
    dataset: str = Field(min_length=1)
    question: str = Field(min_length=3)
    preview_limit: int = Field(default=20, ge=1, le=MAX_PREVIEW)


def _run_payload(
    result: RunResult, dataset: Dataset, preview_limit: int, markdown: bool = False
) -> dict[str, Any]:
    payload = {
        "dataset": {"id": dataset.id, "name": dataset.name},
        "spec": result.spec.to_dict(),
        "rows": result.table.records(preview_limit),
        "row_count": result.row_count,
        "input_rows": result.input_rows,
        "columns": [
            {"name": profile["name"], "dtype": profile["dtype"]}
            for profile in result.table.profile()
        ],
        "elapsed_ms": round(result.elapsed_ms, 3),
        "steps": [timing.as_dict() for timing in result.timings],
        "warnings": list(result.warnings),
    }
    if markdown:
        payload["markdown"] = to_markdown(result.table, limit=min(preview_limit, 50))
    return payload


def create_app(settings: Settings | None = None) -> FastAPI:
    active = settings or load_settings()
    state = AppState(settings=active, registry=DatasetRegistry(active))

    app = FastAPI(
        title="Gridloom API",
        version=__version__,
        description="Run reproducible tabular pipelines, locally.",
    )
    app.state.gridloom = state
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(active.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )

    @app.exception_handler(GridloomError)
    async def gridloom_error(request: Request, exc: GridloomError) -> JSONResponse:
        status = 503 if isinstance(exc, LLMError) else 400
        return JSONResponse(
            status_code=status,
            content={
                "error": {
                    "code": exc.code,
                    "message": str(exc),
                    "step": getattr(exc, "step", None),
                }
            },
        )

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "name": "gridloom",
            "version": __version__,
            "llm": active.public(),
            "datasets": len(state.registry.catalog()),
        }

    @app.get("/api/datasets")
    def list_datasets() -> dict[str, Any]:
        items = []
        for dataset in state.registry.catalog():
            try:
                _, table = state.registry.load(dataset.id)
                items.append(_dataset_payload(dataset, table))
            except GridloomError as exc:
                items.append({**_dataset_payload(dataset), "error": str(exc)})
        return {"datasets": items}

    @app.get("/api/datasets/{dataset_id:path}")
    def get_dataset(dataset_id: str) -> dict[str, Any]:
        dataset, table = state.registry.load(dataset_id)
        payload = _dataset_payload(dataset, table)
        payload["preview"] = {
            "columns": list(table.columns),
            "rows": table.records(PREVIEW_ROWS),
        }
        return payload

    @app.post("/api/datasets", status_code=201)
    async def upload_dataset(file: UploadFile = File(...)) -> dict[str, Any]:
        payload = await file.read()
        limit = active.max_upload_mb * 1024 * 1024
        if len(payload) == 0:
            raise DataError("uploaded file is empty")
        if len(payload) > limit:
            raise DataError(
                f"uploaded file is {len(payload) / 1048576:.1f} MB; "
                f"limit is {active.max_upload_mb} MB "
                "(set GRIDLOOM_MAX_UPLOAD_MB to raise it)"
            )
        dataset = state.registry.add_upload(file.filename or "upload.csv", payload)
        return _dataset_payload(dataset, dataset.table)

    @app.delete("/api/datasets/{dataset_id:path}", status_code=204)
    def delete_dataset(dataset_id: str) -> None:
        state.registry.remove(dataset_id)

    @app.post("/api/run")
    def run_spec_endpoint(body: RunRequest) -> dict[str, Any]:
        dataset, table = state.registry.load(body.dataset)
        spec = parse_spec(body.spec)
        result = run_pipeline(table, spec, load=state.registry.join_loader())
        return _run_payload(result, dataset, body.preview_limit)

    @app.post("/api/plan")
    def plan_endpoint(body: PlanRequest) -> dict[str, Any]:
        dataset, table = state.registry.load(body.dataset)
        proposal = plan(body.question, table, active)
        result = run_pipeline(table, proposal.spec, load=state.registry.join_loader())
        payload = _run_payload(result, dataset, body.preview_limit, markdown=True)
        payload["plan"] = proposal.as_dict()
        return payload

    dist = Path(os.environ.get("GRIDLOOM_STATIC_DIR", "frontend/dist")).expanduser()
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="web")

    return app


app = create_app()
