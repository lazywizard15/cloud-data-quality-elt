import hashlib
import hmac
import logging
import os
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4
from fastapi import FastAPI, Depends, File, UploadFile, HTTPException, Query, Header, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from .db import engine_for, initialize, workspaces, keys, datasets, runs, quarantine
from .storage import storage_from_env
from .validation import Rules, MAX_BYTES

log = logging.getLogger("dq.api")
bearer = HTTPBearer(auto_error=False)

def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()

class WorkspaceRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)

class RunRequest(BaseModel):
    dataset_id: str = Field(min_length=36, max_length=36)
    rules: Rules = Field(default_factory=Rules)

def create_app(engine=None, storage=None, admin_key=None, frontend_dir=None):
    engine = engine if engine is not None else engine_for()
    storage = storage if storage is not None else storage_from_env()
    admin_key = admin_key if admin_key is not None else os.getenv("DQ_ADMIN_KEY", "")

    @asynccontextmanager
    async def lifespan(_):
        initialize(engine)
        yield

    app = FastAPI(title="Data Quality Observability", version="1.0.0", lifespan=lifespan)

    @app.middleware("http")
    async def request_log(request: Request, call_next):
        start = time.perf_counter()
        response = await call_next(request)
        request_id = str(uuid4())
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.url.path.startswith("/api"):
            response.headers["Cache-Control"] = "no-store"
        log.info("request=%s method=%s path=%s status=%s elapsed_ms=%.2f", request_id,
                 request.method, request.url.path, response.status_code, (time.perf_counter()-start)*1000)
        return response

    def actor(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
        if not credentials:
            raise HTTPException(401, "Bearer token required")
        with engine.connect() as conn:
            row = conn.execute(select(keys).where(keys.c.digest == digest(credentials.credentials))).mappings().first()
        if not row:
            raise HTTPException(401, "Invalid token")
        return dict(row)

    def writer(user=Depends(actor)):
        if user["role"] != "operator":
            raise HTTPException(403, "Operator role required")
        return user

    def public_run(row):
        return {k: v for k, v in row.items() if k not in {"lease_token", "lease_until", "available_at", "workspace_id"}}

    def member_run(conn, run_id, user):
        row = conn.execute(select(runs).where(runs.c.id == run_id, runs.c.workspace_id == user["workspace_id"])).mappings().first()
        if not row:
            raise HTTPException(404, "Run not found")
        return row

    @app.get("/health/live")
    def live():
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready():
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception:
            raise HTTPException(503, "Database unavailable")
        return {"status": "ready"}

    @app.post("/api/v1/workspaces", status_code=201)
    def create_workspace(body: WorkspaceRequest, x_admin_key: str = Header(default="")):
        if not admin_key or not hmac.compare_digest(admin_key.encode(), x_admin_key.encode()):
            raise HTTPException(403, "Administrator key required")
        workspace_id = str(uuid4())
        operator, viewer = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        with engine.begin() as conn:
            conn.execute(workspaces.insert().values(id=workspace_id, name=body.name, created_at=time.time()))
            conn.execute(keys.insert(), [{"digest":digest(token), "workspace_id":workspace_id, "role":role}
                         for token, role in [(operator,"operator"), (viewer,"viewer")]])
        return {"id":workspace_id, "name":body.name, "operator_token":operator, "viewer_token":viewer}

    @app.get("/api/v1/me")
    def me(user=Depends(actor)):
        with engine.connect() as conn:
            ws = conn.execute(select(workspaces).where(workspaces.c.id == user["workspace_id"])).mappings().one()
        return {"id":ws["id"], "name":ws["name"], "role":user["role"]}

    @app.post("/api/v1/datasets", status_code=201)
    def upload(file: UploadFile = File(...), user=Depends(writer)):
        name = (file.filename or "dataset").replace("\\", "/").split("/")[-1][:200]
        fmt = name.rsplit(".", 1)[-1].lower()
        if fmt not in {"csv", "json"}:
            raise HTTPException(415, "Upload CSV or JSON")
        data = file.file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(413, "File exceeds 25 MiB")
        if not data:
            raise HTTPException(422, "File is empty")
        dataset_id = str(uuid4())
        object_key = f"{user['workspace_id']}/{dataset_id}.{fmt}"
        row = dict(id=dataset_id, workspace_id=user["workspace_id"], name=name, format=fmt,
                   object_key=object_key, sha256=hashlib.sha256(data).hexdigest(),
                   bytes=len(data), created_at=time.time())
        storage.put(object_key, data)
        try:
            with engine.begin() as conn:
                conn.execute(datasets.insert().values(**row))
        except Exception:
            storage.delete(object_key)
            raise
        return {k:v for k,v in row.items() if k not in {"object_key","workspace_id"}}

    @app.get("/api/v1/datasets")
    def list_datasets(limit: int = Query(50,ge=1,le=200), offset: int=Query(0,ge=0), user=Depends(actor)):
        with engine.connect() as conn:
            rows = conn.execute(select(datasets).where(datasets.c.workspace_id == user["workspace_id"])
                       .order_by(datasets.c.created_at.desc(), datasets.c.id).limit(limit).offset(offset)).mappings()
            return [{k:v for k,v in row.items() if k not in {"object_key","workspace_id"}} for row in rows]

    @app.post("/api/v1/runs", status_code=202)
    def enqueue(body: RunRequest, user=Depends(writer)):
        with engine.begin() as conn:
            exists = conn.execute(select(datasets.c.id).where(datasets.c.id == body.dataset_id,
                    datasets.c.workspace_id == user["workspace_id"])).scalar()
            if not exists:
                raise HTTPException(404, "Dataset not found")
            now = time.time()
            row = dict(id=str(uuid4()), workspace_id=user["workspace_id"], dataset_id=body.dataset_id,
                       status="queued", rules=body.rules.model_dump(), attempt=0, available_at=now, created_at=now)
            conn.execute(runs.insert().values(**row))
        return public_run(row)

    @app.get("/api/v1/runs")
    def list_runs(limit: int=Query(50,ge=1,le=200), offset: int=Query(0,ge=0), user=Depends(actor)):
        with engine.connect() as conn:
            rows = conn.execute(select(runs).where(runs.c.workspace_id == user["workspace_id"])
                       .order_by(runs.c.created_at.desc(), runs.c.id).limit(limit).offset(offset)).mappings()
            return [public_run(row) for row in rows]

    @app.get("/api/v1/runs/{run_id}")
    def get_run(run_id: str, user=Depends(actor)):
        with engine.connect() as conn:
            return public_run(member_run(conn, run_id, user))

    @app.get("/api/v1/runs/{run_id}/quarantine")
    def get_quarantine(run_id: str, limit:int=Query(50,ge=1,le=200), offset:int=Query(0,ge=0), user=Depends(actor)):
        with engine.connect() as conn:
            member_run(conn, run_id, user)
            return [dict(row) for row in conn.execute(select(quarantine).where(quarantine.c.run_id == run_id)
                        .order_by(quarantine.c.row_number).limit(limit).offset(offset)).mappings()]

    if frontend_dir is None:
        frontend_dir = Path(__file__).resolve().parent.parent / "frontend" / "dist"
    if Path(frontend_dir).is_dir():
        app.mount("/", StaticFiles(directory=frontend_dir, html=True), name="frontend")
    return app

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(create_app(), host="127.0.0.1", port=8000)
