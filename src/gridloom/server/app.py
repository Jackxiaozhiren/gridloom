"""FastAPI REST + WebSocket adapter for the Gridloom engine.

The server owns dataset registration, request validation, DAG execution status
streaming and error mapping. All computation happens in the importable Python
core, stats and agent packages.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import tempfile
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import pyarrow as pa
from fastapi import FastAPI, File, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .. import __version__
from ..agent import client_from_settings, heal, plan, plan_from_json
from ..config import Settings, load_settings
from ..core import (
    AnalysisDag,
    DagCache,
    DagNode,
    DuckLake,
    ExportBundle,
    inspect_sql,
    to_html,
    to_notebook,
    to_python_script,
)
from ..engine.pipeline import RunResult, make_loader, run_pipeline
from ..engine.spec import parse_spec
from ..engine.table import Table, from_records, json_value
from ..errors import DataError, GridloomError, LLMError, SpecError
from ..io import SAMPLE_DIR, load_table
from ..stats import (
    compare_groups,
    compare_two_samples,
    fit_model,
    forecast,
    profile_records,
)

MAX_HTTP_ROWS = 200_000
MAX_PREVIEW = 500
PREVIEW_ROWS = 40
EventEmitter = Callable[[dict[str, Any]], None]


@dataclass
class Dataset:
    id: str
    name: str
    kind: str
    description: str = ""
    path: Path | None = None
    table: Table | None = field(default=None, repr=False)
    source_name: str = ""

    def load(self) -> Table:
        if self.table is not None:
            return self.table
        if self.path is None:
            raise DataError(f"dataset {self.id!r} has no backing data")
        return table_from_path(self.path)


def table_from_path(path: Path, max_rows: int = MAX_HTTP_ROWS) -> Table:
    """Load CSV/JSON locally, with Parquet and Excel handled through DuckDB/Arrow."""
    suffix = path.suffix.lower()
    if suffix in {".csv", ".tsv", ".txt", ".json", ".jsonl", ".ndjson"}:
        return load_table(path, max_rows=max_rows)
    if suffix not in {".parquet", ".pq", ".xlsx", ".xlsm", ".xls"}:
        raise DataError(f"unsupported dataset format {suffix or '(none)'}")
    lake = DuckLake()
    try:
        lake.register(path, "input_table")
        rows = lake.query(f"SELECT * FROM input_table LIMIT {max_rows}")
        return from_records(rows)
    finally:
        lake.close()


class DatasetRegistry:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._uploads: dict[str, Dataset] = {}
        self._cache: dict[str, tuple[float, Table]] = {}
        self._lock = threading.Lock()

    def catalog(self) -> list[Dataset]:
        items: list[Dataset] = []
        suffixes = {".csv", ".tsv", ".json", ".parquet", ".xlsx", ".xls"}
        for path in sorted(SAMPLE_DIR.iterdir()) if SAMPLE_DIR.exists() else []:
            if path.suffix.lower() in suffixes:
                items.append(
                    Dataset(
                        id=path.stem,
                        name=path.stem.replace("_", " ").title(),
                        kind="sample",
                        description="bundled dirty dataset",
                        path=path,
                    )
                )
        data_dir = self.settings.data_dir
        if data_dir.is_dir():
            for path in sorted(data_dir.glob("*")):
                if path.suffix.lower() in suffixes:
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
                    if item.path.stat().st_mtime == cached[0]:
                        return item, cached[1]
                except OSError:
                    pass
        table = item.load()
        if item.path is not None:
            with self._lock:
                self._cache[item.id] = (item.path.stat().st_mtime, table)
        return item, table

    def add_upload(self, filename: str, payload: bytes) -> Dataset:
        suffix = Path(filename).suffix.lower()
        if not suffix:
            raise DataError("uploaded file needs a recognized extension")
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as handle:
            handle.write(payload)
            temporary = Path(handle.name)
        try:
            table = table_from_path(temporary)
        finally:
            temporary.unlink(missing_ok=True)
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


@dataclass
class AppState:
    settings: Settings
    registry: DatasetRegistry
    llm: Any
    cache: DagCache = field(default_factory=DagCache)


class RunRequest(BaseModel):
    dataset: str = Field(min_length=1)
    spec: Any
    preview_limit: int = Field(default=PREVIEW_ROWS, ge=1, le=MAX_PREVIEW)


class PlanRequest(BaseModel):
    dataset: str = Field(min_length=1)
    question: str = Field(min_length=3)


class DagRequest(BaseModel):
    dataset: str = Field(min_length=1)
    dag: dict[str, Any]
    heal: bool = False


class HypothesisRequest(BaseModel):
    dataset: str = Field(min_length=1)
    group_column: str = Field(min_length=1)
    value_column: str = Field(min_length=1)


class ForecastRequest(BaseModel):
    dataset: str = Field(min_length=1)
    column: str = Field(min_length=1)
    season_length: int = Field(default=12, ge=1)
    coverage: float = Field(default=0.9, gt=0, lt=1)


class ModelRequest(BaseModel):
    dataset: str = Field(min_length=1)
    target: str = Field(min_length=1)


class ExportRequest(BaseModel):
    title: str = Field(min_length=1)
    statements: list[str] = Field(default_factory=list)
    format: str = Field(pattern="^(py|ipynb|html)$")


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


def _columns(table: Table) -> dict[str, list[Any]]:
    return {name: [row.get(name) for row in table.rows] for name in table.columns}


def _jsonable(value: Any) -> Any:
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if hasattr(value, "__dataclass_fields__"):
        return {key: _jsonable(item) for key, item in asdict(value).items()}
    return json_value(value)


def _run_payload(result: RunResult, dataset: Dataset, preview_limit: int) -> dict[str, Any]:
    return {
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


def _register_table(lake: DuckLake, table: Table, name: str) -> str:
    records = table.records()
    arrow = pa.Table.from_pylist(records) if records else pa.Table.from_pydict({})
    lake.connection.register("_gridloom_rows", arrow)
    try:
        lake.connection.execute(f'CREATE OR REPLACE TABLE "{name}" AS SELECT * FROM _gridloom_rows')
    finally:
        lake.connection.unregister("_gridloom_rows")
    return f'"{name}"'


def _handler(table: Table, lake: DuckLake) -> Callable[..., Any]:
    def execute(node_id: str, op: str, params: dict[str, Any], _inputs: dict[str, Any]) -> Any:
        if op == "sql":
            sql = str(params.get("sql") or "")
            report = inspect_sql(sql)
            if not report.allowed:
                raise SpecError("; ".join(report.issues) or "SQL was rejected")
            return lake.query(sql)
        if op == "hypothesis":
            group_column, value_column = str(params["group_column"]), str(params["value_column"])
            groups: dict[str, list[float]] = {}
            for row in table.records():
                key = str(row.get(group_column))
                value = row.get(value_column)
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    groups.setdefault(key, []).append(float(value))
            if len(groups) < 2:
                raise SpecError("hypothesis node needs at least two groups")
            if len(groups) == 2:
                pair = list(groups.values())
                return asdict(compare_two_samples(pair[0], pair[1]))
            outcome = compare_groups(groups)
            return {
                "omnibus": asdict(outcome.omnibus),
                "posthoc": [asdict(item) for item in outcome.posthoc],
            }
        if op == "forecast":
            records = table.records()
            target = str(params["target"])
            series = [
                float(row[target]) for row in records if isinstance(row.get(target), (int, float))
            ]
            if not series:
                raise SpecError(f"forecast target {target!r} has no numeric values")
            return asdict(
                forecast(
                    series,
                    season_length=int(params.get("season_length", 12)),
                    coverage=float(params.get("coverage", 0.9)),
                )
            )
        if op == "model":
            result = fit_model(_columns(table), str(params["target"]))
            return result.as_dict()
        raise SpecError(f"node {node_id}: unsupported DAG op {op!r}")

    return execute


def _run_dag(
    state: AppState,
    dataset: Dataset,
    table: Table,
    dag: AnalysisDag,
    emit: EventEmitter,
    heal_enabled: bool = False,
) -> dict[str, Any]:
    lake = DuckLake()
    warnings: list[str] = []
    try:
        _register_table(lake, table, "dataset")
        handler = _handler(table, lake)
        order = dag.topo_order()
        hashes = dag.hashes()
        values: dict[str, Any] = {}
        for node_id in order:
            emit({"event": "queued", "node": node_id, "op": dag.node(node_id).op})
            digest = hashes[node_id]
            cached, value = state.cache.get(digest)
            if cached:
                values[node_id] = value
                emit({"event": "completed", "node": node_id, "cached": True})
                continue
            node = dag.node(node_id)
            emit({"event": "running", "node": node_id, "op": node.op})
            try:
                value = handler(node_id, node.op, dict(node.params), {})
            except Exception as exc:  # noqa: BLE001 - routed into auditable healing
                message = str(exc)
                emit({"event": "healing", "node": node_id, "error": message})
                if not heal_enabled:
                    emit({"event": "failed", "node": node_id, "error": message})
                    raise GridloomError(f"node {node_id}: {message}") from exc
                client = state.llm
                secret = getattr(client, "api_key", None)

                def validate_patch(
                    code: str, target: DagNode = node, target_id: str = node_id
                ) -> None:
                    handler(
                        target_id,
                        target.op,
                        {**target.params, "sql": code}
                        if target.op == "sql"
                        else dict(target.params),
                        {},
                    )

                outcome = heal(
                    node.code or json.dumps(dict(node.params)),
                    message,
                    client,
                    validator=validate_patch,
                    secret=secret,
                )
                emit(
                    {
                        "event": "healed" if outcome.ok else "failed",
                        "node": node_id,
                        "attempts": outcome.attempts,
                        "audit": outcome.as_dict()["audit"],
                    }
                )
                if not outcome.ok:
                    raise GridloomError(
                        f"node {node_id} healing failed: {outcome.reason}"
                    ) from None
                value = handler(
                    node_id,
                    node.op,
                    {**node.params, "sql": outcome.code} if node.op == "sql" else dict(node.params),
                    {},
                )
            if node.op == "sql":
                report = inspect_sql(str(node.params.get("sql", "")))
                warnings.extend(report.warnings)
            state.cache.put(digest, value)
            values[node_id] = value
            emit({"event": "completed", "node": node_id, "cached": False})
        return {
            "dataset": {"id": dataset.id, "name": dataset.name},
            "values": {key: _jsonable(value) for key, value in values.items()},
            "warnings": warnings,
            "node_order": list(order),
        }
    finally:
        lake.close()


def create_app(settings: Settings | None = None) -> FastAPI:
    active = settings or load_settings()
    state = AppState(
        settings=active,
        registry=DatasetRegistry(active),
        llm=client_from_settings(active),
    )
    app = FastAPI(
        title="Gridloom API",
        version=__version__,
        description="Local-first tabular analysis DAG workbench.",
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
        if not payload:
            raise DataError("uploaded file is empty")
        if len(payload) > limit:
            raise DataError(f"uploaded file exceeds {active.max_upload_mb} MB")
        dataset = state.registry.add_upload(file.filename or "upload.csv", payload)
        return _dataset_payload(dataset, dataset.table)

    @app.delete("/api/datasets/{dataset_id:path}", status_code=204)
    def delete_dataset(dataset_id: str) -> None:
        state.registry.remove(dataset_id)

    @app.get("/api/profile/{dataset_id:path}")
    def profile_dataset(dataset_id: str, target: str | None = None) -> dict[str, Any]:
        _, table = state.registry.load(dataset_id)
        return asdict(profile_records(_columns(table), target))

    @app.post("/api/run")
    def run_spec_endpoint(body: RunRequest) -> dict[str, Any]:
        dataset, table = state.registry.load(body.dataset)
        spec = parse_spec(body.spec)
        result = run_pipeline(
            table, spec, load=make_loader(SAMPLE_DIR, [SAMPLE_DIR, active.data_dir])
        )
        return _run_payload(result, dataset, body.preview_limit)

    @app.post("/api/plan")
    def plan_endpoint(body: PlanRequest) -> dict[str, Any]:
        dataset, table = state.registry.load(body.dataset)
        proposal = plan(body.question, state.llm, provider=active.llm_provider)
        events: list[dict[str, Any]] = []
        outcome = _run_dag(state, dataset, table, proposal.dag, events.append)
        return {"plan": proposal.as_dict(), "result": outcome, "events": events}

    @app.post("/api/dag/run")
    def run_dag_endpoint(body: DagRequest) -> dict[str, Any]:
        dataset, table = state.registry.load(body.dataset)
        graph = plan_from_json(body.dag)
        events: list[dict[str, Any]] = []
        outcome = _run_dag(state, dataset, table, graph, events.append, body.heal)
        return {**outcome, "events": events}

    @app.websocket("/api/ws/run")
    async def ws_run(websocket: WebSocket) -> None:
        await websocket.accept()
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        loop = asyncio.get_running_loop()

        async def pump() -> None:
            while True:
                item = await queue.get()
                if item is None:
                    break
                await websocket.send_json(item)

        sender = asyncio.create_task(pump())

        def emit(event: dict[str, Any]) -> None:
            loop.call_soon_threadsafe(queue.put_nowait, event)

        try:
            body = await websocket.receive_json()
            request = DagRequest.model_validate(body)
            dataset, table = state.registry.load(request.dataset)
            graph = plan_from_json(request.dag)
            result = await asyncio.to_thread(
                _run_dag, state, dataset, table, graph, emit, request.heal
            )
            emit({"event": "done", "result": result})
        except (WebSocketDisconnect, GridloomError, ValueError) as exc:
            emit({"event": "failed", "message": str(exc)})
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, None)
            await sender

    @app.post("/api/analysis/hypothesis")
    def hypothesis_endpoint(body: HypothesisRequest) -> dict[str, Any]:
        _, table = state.registry.load(body.dataset)
        groups: dict[str, list[float]] = {}
        for row in table.records():
            value = row.get(body.value_column)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                groups.setdefault(str(row.get(body.group_column)), []).append(float(value))
        if len(groups) < 2:
            raise SpecError("at least two groups are required")
        if len(groups) == 2:
            pair = list(groups.values())
            return asdict(compare_two_samples(pair[0], pair[1]))
        outcome = compare_groups(groups)
        return {
            "omnibus": asdict(outcome.omnibus),
            "posthoc": [asdict(item) for item in outcome.posthoc],
        }

    @app.post("/api/analysis/forecast")
    def forecast_endpoint(body: ForecastRequest) -> dict[str, Any]:
        _, table = state.registry.load(body.dataset)
        mapping = _columns(table)
        values = [value for value in mapping[body.column] if isinstance(value, (int, float))]
        return asdict(
            forecast(
                [float(value) for value in values],
                season_length=body.season_length,
                coverage=body.coverage,
            )
        )

    @app.post("/api/analysis/model")
    def model_endpoint(body: ModelRequest) -> dict[str, Any]:
        _, table = state.registry.load(body.dataset)
        return fit_model(_columns(table), body.target).as_dict()

    @app.post("/api/export")
    def export_endpoint(body: ExportRequest) -> Response:
        bundle = ExportBundle(title=body.title, statements=tuple(body.statements), audit_log=())
        if body.format == "py":
            content, media = to_python_script(bundle), "text/x-python"
        elif body.format == "ipynb":
            content, media = to_notebook(bundle), "application/json"
        else:
            content, media = to_html(bundle), "text/html"
        return Response(
            content=content,
            media_type=media,
            headers={
                "Content-Disposition": f'attachment; filename="gridloom-report.{body.format}"'
            },
        )

    configured = os.environ.get("GRIDLOOM_STATIC_DIR")
    candidates = [
        Path(configured).expanduser() if configured else None,
        Path(__file__).resolve().parent.parent / "web_dist",
        Path("frontend/dist"),
    ]
    dist = next((path for path in candidates if path is not None and path.is_dir()), None)
    if dist is not None:
        app.mount("/", StaticFiles(directory=dist, html=True), name="web")

    return app


app = create_app()
