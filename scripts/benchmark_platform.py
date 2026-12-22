"""Reproducible local end-to-end run and concurrent metadata read benchmark."""
import argparse
import json
import platform
import statistics
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from fastapi.testclient import TestClient
from src.generate_data import generate
from platform_service.api import create_app
from platform_service.db import engine_for
from platform_service.jobs import process_one
from platform_service.storage import LocalStorage

def benchmark(rows, requests, concurrency):
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder)
        generate(root/"raw",rows)
        engine=engine_for(f"sqlite:///{root / 'benchmark.db'}")
        storage=LocalStorage(root/"objects")
        with TestClient(create_app(engine,storage,"benchmark-only",frontend_dir=root/"none")) as client:
            ws=client.post("/api/v1/workspaces",headers={"X-Admin-Key":"benchmark-only"},json={"name":"benchmark"}).json()
            headers={"Authorization":"Bearer "+ws["operator_token"]}
            start=time.perf_counter()
            with (root/"raw"/"orders.csv").open("rb") as f:
                response=client.post("/api/v1/datasets",headers=headers,files={"file":("orders.csv",f)})
            response.raise_for_status()
            dataset=response.json()
            job=client.post("/api/v1/runs",headers=headers,json={"dataset_id":dataset["id"]}).json()
            processing=time.perf_counter()
            assert process_one(engine,storage)
            worker_elapsed=time.perf_counter()-processing
            run=client.get("/api/v1/runs/"+job["id"],headers=headers).json()
            elapsed=time.perf_counter()-start
            assert run["status"]=="succeeded",run
            def read(_):
                start=time.perf_counter()
                r=client.get("/api/v1/runs/"+job["id"],headers=headers)
                r.raise_for_status()
                return (time.perf_counter()-start)*1000
            start=time.perf_counter()
            with ThreadPoolExecutor(max_workers=concurrency) as pool:
                latency=sorted(pool.map(read, range(requests)))
            read_elapsed=time.perf_counter()-start
            return {"environment":{"python":platform.python_version(),"os":platform.system(),"machine":platform.machine(),
                                    "database":"SQLite WAL","transport":"in-process ASGI TestClient","storage":"local filesystem"},
                    "generated_base_rows":rows,"input_bytes":dataset["bytes"],"stats":run["stats"],
                    "worker_seconds":round(worker_elapsed,3),"end_to_end_seconds":round(elapsed,3),
                    "end_to_end_rows_per_second":round(run["stats"]["total"]/elapsed,2),
                    "metadata_read":{"requests":requests,"threads":concurrency,
                        "median_ms":round(statistics.median(latency),3),
                        "p95_ms":round(latency[min(len(latency)-1,int(.95*len(latency)))],3),
                        "requests_per_second":round(requests/read_elapsed,2)}}
if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--rows",type=int,default=100000)
    parser.add_argument("--requests",type=int,default=200)
    parser.add_argument("--concurrency",type=int,default=8)
    args=parser.parse_args()
    print(json.dumps(benchmark(args.rows,args.requests,args.concurrency),indent=2))
