"""Metadata and validation results are deliberately separate from the legacy warehouse."""
import os
from sqlalchemy import (
    create_engine, MetaData, Table, Column, String, Integer, Float, Text,
    ForeignKey, Index, JSON, event,
)

metadata = MetaData()
workspaces = Table("dq_workspaces", metadata,
    Column("id", String(36), primary_key=True),
    Column("name", String(100), nullable=False),
    Column("created_at", Float, nullable=False))
keys = Table("dq_keys", metadata,
    Column("digest", String(64), primary_key=True),
    Column("workspace_id", ForeignKey(workspaces.c.id), nullable=False),
    Column("role", String(16), nullable=False))
datasets = Table("dq_datasets", metadata,
    Column("id", String(36), primary_key=True),
    Column("workspace_id", ForeignKey(workspaces.c.id), nullable=False),
    Column("name", String(200), nullable=False),
    Column("format", String(8), nullable=False),
    Column("object_key", String(150), nullable=False),
    Column("sha256", String(64), nullable=False),
    Column("bytes", Integer, nullable=False),
    Column("created_at", Float, nullable=False))
runs = Table("dq_runs", metadata,
    Column("id", String(36), primary_key=True),
    Column("workspace_id", ForeignKey(workspaces.c.id), nullable=False),
    Column("dataset_id", ForeignKey(datasets.c.id), nullable=False),
    Column("status", String(16), nullable=False),
    Column("rules", JSON, nullable=False),
    Column("attempt", Integer, nullable=False, default=0),
    Column("available_at", Float, nullable=False),
    Column("created_at", Float, nullable=False),
    Column("started_at", Float),
    Column("finished_at", Float),
    Column("lease_until", Float),
    Column("lease_token", String(36)),
    Column("stats", JSON),
    Column("error", Text),
)
quarantine = Table("dq_quarantine", metadata,
    Column("run_id", ForeignKey(runs.c.id), primary_key=True),
    Column("row_number", Integer, primary_key=True),
    Column("reasons", JSON, nullable=False),
    Column("record", JSON, nullable=False))
Index("dq_datasets_workspace", datasets.c.workspace_id, datasets.c.created_at)
Index("dq_runs_workspace", runs.c.workspace_id, runs.c.created_at)
Index("dq_runs_queue", runs.c.status, runs.c.available_at, runs.c.lease_until)

def engine_for(url=None):
    url = url or os.getenv("DATABASE_URL", "sqlite:///dq-platform.db")
    kwargs = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    engine = create_engine(url, **kwargs)
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def configure(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA journal_mode=WAL")
    return engine

def initialize(engine):
    # PostgreSQL advisory lock prevents concurrent initialization by app and worker.
    from sqlalchemy import text
    with engine.begin() as connection:
        if engine.dialect.name == "postgresql":
            connection.execute(text("SELECT pg_advisory_xact_lock(91824017)"))
        metadata.create_all(connection)
