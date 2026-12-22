import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select
from platform_service.api import create_app
from platform_service.db import engine_for, runs, quarantine
from platform_service.jobs import process_one, claim, finish, fail, LEASE_SECONDS
from platform_service.storage import LocalStorage
from platform_service.validation import validate, Rules, InvalidDataset

def rows():
    valid = dict(order_id=1, customer_id=1, product_id=1, quantity=2,
                 discount_pct=.1,status="completed",channel="web",order_ts="2026-01-01",
                 updated_at="2026-01-01 01:00")
    return [valid, {**valid,"quantity":3,"updated_at":"2026-01-01 02:00"},
            {**valid,"order_id":2,"quantity":-1},
            {**valid,"order_id":3,"updated_at":"not a date"},
            {**valid,"order_id":4,"status":"unknown"}]

@pytest.fixture
def system(tmp_path):
    # CI can exercise PostgreSQL using a dedicated disposable database.
    engine = engine_for(os.getenv("TEST_DATABASE_URL",f"sqlite:///{tmp_path / 'test.db'}"))
    if os.getenv("TEST_DATABASE_URL"):
        from platform_service.db import metadata
        metadata.drop_all(engine)
    storage = LocalStorage(tmp_path / "objects")
    app = create_app(engine, storage, "test-admin", frontend_dir=tmp_path / "absent")
    with TestClient(app) as client:
        yield client, engine, storage
    if os.getenv("TEST_DATABASE_URL"):
        from platform_service.db import metadata
        metadata.drop_all(engine)
    engine.dispose()

def workspace(client, name="test"):
    response = client.post("/api/v1/workspaces",headers={"X-Admin-Key":"test-admin"},json={"name":name})
    assert response.status_code == 201
    return response.json()

def auth(token):
    return {"Authorization":"Bearer "+token}

def upload(client, token, records=None, filename="orders.json", payload=None):
    return client.post("/api/v1/datasets",headers=auth(token),files={"file":(filename,
              payload if payload is not None else json.dumps(rows() if records is None else records).encode())})

def enqueue(client, token, dataset_id, **rules):
    response=client.post("/api/v1/runs",headers=auth(token),json={"dataset_id":dataset_id,"rules":rules})
    assert response.status_code == 202
    return response.json()

def test_full_workflow(system):
    client,engine,storage=system
    token=workspace(client)["operator_token"]
    ds=upload(client,token).json()
    job=enqueue(client,token,ds["id"],max_failure_rate=.1)
    assert process_one(engine,storage)
    run=client.get(f"/api/v1/runs/{job['id']}",headers=auth(token)).json()
    assert run["status"]=="succeeded"
    assert run["stats"]["total"]==5
    assert run["stats"]["valid"]==1
    assert run["stats"]["duplicates"]==1
    assert run["stats"]["quarantined"]==3
    assert run["stats"]["alert"]
    assert "lease_token" not in run
    issues=client.get(f"/api/v1/runs/{job['id']}/quarantine?limit=2&offset=1",headers=auth(token)).json()
    assert len(issues)==2 and issues[0]["row_number"]==4
    assert issues[0]["record"]["updated_at"]=="not a date"
    assert not process_one(engine,storage)

def test_isolation_and_roles(system):
    client,engine,storage=system
    a,b=workspace(client,"a"),workspace(client,"b")
    ds=upload(client,a["operator_token"]).json()
    run=enqueue(client,a["operator_token"],ds["id"])
    assert client.get("/api/v1/datasets",headers=auth(b["operator_token"])).json()==[]
    assert client.get("/api/v1/runs/"+run["id"],headers=auth(b["operator_token"])).status_code==404
    assert client.get("/api/v1/runs/"+run["id"]+"/quarantine",headers=auth(b["operator_token"])).status_code==404
    assert client.post("/api/v1/runs",headers=auth(b["operator_token"]),json={"dataset_id":ds["id"]}).status_code==404
    assert upload(client,a["viewer_token"]).status_code==403
    assert client.post("/api/v1/runs",headers=auth(a["viewer_token"]),json={"dataset_id":ds["id"]}).status_code==403
    assert len(client.get("/api/v1/datasets",headers=auth(a["viewer_token"])).json())==1
    assert client.get("/api/v1/datasets").status_code==401
    assert client.post("/api/v1/workspaces",json={"name":"nope"}).status_code==403
    assert client.get("/health/ready").status_code==200

def test_invalid_input_and_failed_run(system):
    client,engine,storage=system
    token=workspace(client)["operator_token"]
    assert upload(client,token,filename="orders.exe").status_code==415
    assert upload(client,token,payload=b"").status_code==422
    ds=upload(client,token,records=[{"bad":1}]).json()
    assert client.post("/api/v1/runs",headers=auth(token),json={"dataset_id":ds["id"],"rules":{"min_quantity":4,"max_quantity":1}}).status_code==422
    job=enqueue(client,token,ds["id"])
    process_one(engine,storage)
    run=client.get("/api/v1/runs/"+job["id"],headers=auth(token)).json()
    assert run["status"]=="failed" and run["attempt"]==1
    assert "Missing columns" in run["error"]

def test_expired_lease_and_fencing(system):
    client,engine,storage=system
    token=workspace(client)["operator_token"]
    ds=upload(client,token).json()
    enqueue(client,token,ds["id"])
    now=time.time()
    first=claim(engine,now)
    assert first and claim(engine,now+1) is None
    second=claim(engine,now+LEASE_SECONDS+1)
    assert second["id"]==first["id"] and second["attempt"]==2
    assert not finish(engine,first,{"total":0},[])
    assert finish(engine,second,{"total":1},[])
    assert claim(engine,now+LEASE_SECONDS+2) is None

def test_retry_and_exhaustion(system):
    client,engine,storage=system
    token=workspace(client)["operator_token"]
    ds=upload(client,token).json()
    enqueue(client,token,ds["id"])
    for attempt in range(1,4):
        job=claim(engine,time.time()+1000*attempt)
        assert job["attempt"]==attempt
        fail(engine,job,"simulated")
    with engine.connect() as conn:
        row=conn.execute(select(runs)).mappings().one()
    assert row["status"]=="failed" and row["attempt"]==3

def test_concurrent_claims(system):
    client,engine,storage=system
    token=workspace(client)["operator_token"]
    ds=upload(client,token).json()
    for i in range(5):
        enqueue(client,token,ds["id"])
    with ThreadPoolExecutor(max_workers=5) as pool:
        claims=list(pool.map(lambda _:claim(engine),range(5)))
    unique={job["id"] for job in claims if job}
    assert len(unique)==sum(job is not None for job in claims)
    # SQLite serializes writes; any lost claim can be picked up on the next poll.
    while job:=claim(engine):
        assert job["id"] not in unique
        unique.add(job["id"])
    assert len(unique)==5

def test_csv_custom_rules():
    import pandas as pd
    csv=pd.DataFrame(rows()).to_csv(index=False).encode()
    stats,evidence=validate(csv,"csv",Rules(max_quantity=2))
    assert stats["total"]==5
    assert stats["valid"]==1
    assert stats["quarantined"]==4
    assert stats["reason_counts"]["quantity_outside_rule"]==2

def test_storage_path_and_integrity(system):
    client,engine,storage=system
    with pytest.raises(ValueError):
        storage.put("../../outside",b"bad")
    token=workspace(client)["operator_token"]
    ds=upload(client,token).json()
    ws=client.get("/api/v1/me",headers=auth(token)).json()
    storage.path(f"{ws['id']}/{ds['id']}.json").write_bytes(b"changed")
    job=enqueue(client,token,ds["id"])
    process_one(engine,storage)
    result=client.get("/api/v1/runs/"+job["id"],headers=auth(token)).json()
    assert result["status"]=="failed"
    assert result["error"]=="Dataset checksum mismatch"

def test_azure_blob_adapter():
    from unittest.mock import MagicMock, patch
    from platform_service.storage import AzureStorage
    with patch("azure.storage.blob.BlobServiceClient") as service:
        adapter=AzureStorage("https://example.blob.core.windows.net","datasets",credential=MagicMock())
        container=service.return_value.get_container_client.return_value
        container.download_blob.return_value.readall.return_value=b"content"
        adapter.put("workspace/dataset.csv",b"content")
        assert adapter.get("workspace/dataset.csv")==b"content"
        adapter.delete("workspace/dataset.csv")
        container.upload_blob.assert_called_once_with(name="workspace/dataset.csv",data=b"content",overwrite=False)
        container.delete_blob.assert_called_once_with("workspace/dataset.csv")
