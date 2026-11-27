from __future__ import annotations
import argparse
from pathlib import Path
import boto3


def stage_files(bucket: str, prefix: str, files: list[Path], s3_client=None) -> list[str]:
    """Upload raw source files to an S3 staging prefix and return object keys."""
    client = s3_client or boto3.client("s3")
    keys = []
    for path in files:
        key = f"{prefix.rstrip('/')}/{path.name}"
        client.put_object(Bucket=bucket, Key=key, Body=path.read_bytes())
        keys.append(key)
    return keys


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--bucket", required=True)
    p.add_argument("--prefix", default="raw/retail")
    p.add_argument("files", nargs="+", type=Path)
    args = p.parse_args()
    print(stage_files(args.bucket, args.prefix, args.files))
