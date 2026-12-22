"""Submit a CSV/JSON file to the platform and optionally wait for the run."""
import argparse
import os
import time
from pathlib import Path
import httpx

def submit(base_url, token, path, wait=True):
    headers = {"Authorization": "Bearer " + token}
    with httpx.Client(base_url=base_url.rstrip("/")+"/api/v1", headers=headers, timeout=60) as client:
        with Path(path).open("rb") as file:
            response=client.post("datasets",files={"file":(Path(path).name,file)})
        response.raise_for_status()
        dataset=response.json()
        response=client.post("runs",json={"dataset_id":dataset["id"]})
        response.raise_for_status()
        run=response.json()
        if not wait:
            return run
        deadline=time.monotonic()+900
        while time.monotonic()<deadline:
            response=client.get("runs/"+run["id"])
            response.raise_for_status()
            run=response.json()
            if run["status"]=="succeeded":
                return run
            if run["status"]=="failed":
                raise RuntimeError("Validation job failed: "+str(run["error"]))
            time.sleep(2)
        raise TimeoutError("Validation job did not finish in 15 minutes")

if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("path")
    parser.add_argument("--no-wait",action="store_true")
    args=parser.parse_args()
    print(submit(os.environ["DQ_API_URL"],os.environ["DQ_OPERATOR_TOKEN"],args.path,not args.no_wait))
