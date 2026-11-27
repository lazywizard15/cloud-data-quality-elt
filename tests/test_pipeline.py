from pathlib import Path
import pandas as pd
from src.pipeline import validate_and_quarantine, transform, data_quality_checks


def test_quarantine_and_dedup():
    orders = pd.DataFrame([
        {"order_id":1,"customer_id":1,"product_id":1,"quantity":2,"discount_pct":0.1,"status":"completed","channel":"web","order_ts":"2026-01-01","updated_at":"2026-01-01 01:00"},
        {"order_id":1,"customer_id":1,"product_id":1,"quantity":3,"discount_pct":0.1,"status":"completed","channel":"web","order_ts":"2026-01-01","updated_at":"2026-01-01 02:00"},
        {"order_id":2,"customer_id":1,"product_id":1,"quantity":-1,"discount_pct":0.0,"status":"completed","channel":"web","order_ts":"2026-01-01","updated_at":"2026-01-01 03:00"},
    ])
    orders["order_ts"] = pd.to_datetime(orders["order_ts"])
    orders["updated_at"] = pd.to_datetime(orders["updated_at"])
    valid, bad = validate_and_quarantine(orders)
    assert len(valid) == 1
    assert valid.iloc[0]["quantity"] == 3
    assert len(bad) == 1
    assert "invalid_quantity" in bad.iloc[0]["error_reason"]


def test_transform_quality():
    customers = pd.DataFrame([{"customer_id":1,"segment":"consumer","region":"Northeast","created_at":"2025-01-01"}])
    products = pd.DataFrame([{"product_id":1,"category":"home","unit_price":20.0,"active":True}])
    orders = pd.DataFrame([{"order_id":1,"customer_id":1,"product_id":1,"quantity":2,"discount_pct":0.25,"status":"completed","channel":"web","order_ts":pd.Timestamp("2026-01-01"),"updated_at":pd.Timestamp("2026-01-01")}])
    dims = transform(orders, customers, products)
    data_quality_checks(*dims)
    assert dims[2].iloc[0]["net_revenue"] == 30.0


def test_s3_staging_with_stub(tmp_path):
    import boto3
    from botocore.stub import Stubber
    from src.s3_stage import stage_files
    sample = tmp_path / "orders.csv"
    sample.write_text("order_id\n1\n")
    client = boto3.client("s3", region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="y")
    stubber = Stubber(client)
    stubber.add_response("put_object", {}, {"Bucket": "demo-bucket", "Key": "raw/retail/orders.csv", "Body": sample.read_bytes()})
    stubber.activate()
    keys = stage_files("demo-bucket", "raw/retail", [sample], s3_client=client)
    assert keys == ["raw/retail/orders.csv"]
    stubber.assert_no_pending_responses()
