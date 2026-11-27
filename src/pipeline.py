from __future__ import annotations
import argparse
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Tuple
import pandas as pd
from sqlalchemy import create_engine, text

VALID_STATUSES = {"completed", "pending", "cancelled", "refunded"}
VALID_CHANNELS = {"web", "mobile", "partner"}

@dataclass
class RunStats:
    extracted: int
    incremental: int
    valid: int
    quarantined: int
    loaded: int
    elapsed_seconds: float


def _read_state(path: Path) -> dict:
    if not path.exists():
        return {"last_updated_at": None}
    return json.loads(path.read_text())


def _write_state(path: Path, updated_at: pd.Timestamp) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"last_updated_at": updated_at.isoformat()}, indent=2))


def extract(raw_dir: Path) -> Dict[str, pd.DataFrame]:
    customers = pd.read_csv(raw_dir / "customers.csv", parse_dates=["created_at"])
    products = pd.read_csv(raw_dir / "products.csv")
    orders = pd.read_csv(raw_dir / "orders.csv", parse_dates=["order_ts", "updated_at"])
    return {"customers": customers, "products": products, "orders": orders}


def apply_incremental_filter(orders: pd.DataFrame, state_path: Path) -> pd.DataFrame:
    state = _read_state(state_path)
    if state.get("last_updated_at"):
        watermark = pd.Timestamp(state["last_updated_at"])
        orders = orders.loc[orders["updated_at"] > watermark].copy()
    return orders


def validate_and_quarantine(orders: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame]:
    required = ["order_id", "customer_id", "product_id", "quantity", "discount_pct", "status", "channel", "order_ts", "updated_at"]
    missing = [c for c in required if c not in orders.columns]
    if missing:
        raise ValueError(f"Missing required columns: {missing}")

    reasons = pd.Series("", index=orders.index, dtype="object")
    def add(mask: pd.Series, reason: str) -> None:
        nonlocal reasons
        reasons.loc[mask] = reasons.loc[mask].apply(lambda x: f"{x};{reason}".strip(";"))

    add(orders["order_id"].isna(), "missing_order_id")
    add(orders["customer_id"].isna(), "missing_customer_id")
    add(orders["product_id"].isna(), "missing_product_id")
    add(orders["quantity"].fillna(0) <= 0, "invalid_quantity")
    add(~orders["status"].isin(VALID_STATUSES), "invalid_status")
    add(~orders["channel"].isin(VALID_CHANNELS), "invalid_channel")
    add((orders["discount_pct"].fillna(-1) < 0) | (orders["discount_pct"].fillna(2) > 1), "invalid_discount")

    quarantined = orders.loc[reasons.ne("")].copy()
    quarantined["error_reason"] = reasons.loc[reasons.ne("")]
    valid = orders.loc[reasons.eq("")].copy()
    valid = valid.sort_values("updated_at").drop_duplicates("order_id", keep="last")
    return valid, quarantined


def transform(valid_orders: pd.DataFrame, customers: pd.DataFrame, products: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    fact = valid_orders.merge(customers[["customer_id", "segment", "region"]], on="customer_id", how="left", validate="many_to_one")
    fact = fact.merge(products[["product_id", "category", "unit_price"]], on="product_id", how="left", validate="many_to_one")
    fact["gross_revenue"] = fact["quantity"] * fact["unit_price"]
    fact["net_revenue"] = (fact["gross_revenue"] * (1 - fact["discount_pct"])).round(2)
    fact["order_date"] = fact["order_ts"].dt.date.astype(str)
    fact["order_month"] = fact["order_ts"].dt.to_period("M").astype(str)
    fact["is_completed"] = fact["status"].eq("completed")
    dim_customer = customers.drop_duplicates("customer_id").copy()
    dim_product = products.drop_duplicates("product_id").copy()
    return dim_customer, dim_product, fact


def data_quality_checks(dim_customer: pd.DataFrame, dim_product: pd.DataFrame, fact: pd.DataFrame) -> None:
    checks = {
        "customer_pk_unique": dim_customer["customer_id"].is_unique,
        "product_pk_unique": dim_product["product_id"].is_unique,
        "order_pk_unique": fact["order_id"].is_unique,
        "order_customer_fk_complete": fact["segment"].notna().all(),
        "order_product_fk_complete": fact["unit_price"].notna().all(),
        "net_revenue_nonnegative": fact["net_revenue"].fillna(-1).ge(0).all(),
    }
    failed = [k for k, ok in checks.items() if not bool(ok)]
    if failed:
        raise ValueError(f"Data quality checks failed: {failed}")


def load(engine_url: str, dim_customer: pd.DataFrame, dim_product: pd.DataFrame, fact: pd.DataFrame, quarantine: pd.DataFrame, stats: RunStats) -> None:
    engine = create_engine(engine_url)
    with engine.begin() as conn:
        dim_customer.to_sql("dim_customer", conn, if_exists="replace", index=False, chunksize=5000)
        dim_product.to_sql("dim_product", conn, if_exists="replace", index=False, chunksize=5000)
        fact.to_sql("fact_orders", conn, if_exists="append", index=False, chunksize=5000)
        quarantine.to_sql("quarantine_orders", conn, if_exists="append", index=False, chunksize=5000)
        pd.DataFrame([stats.__dict__]).to_sql("pipeline_run_audit", conn, if_exists="append", index=False)
        for ddl in [
            "CREATE INDEX IF NOT EXISTS idx_fact_orders_date ON fact_orders(order_date)",
            "CREATE INDEX IF NOT EXISTS idx_fact_orders_customer ON fact_orders(customer_id)",
            "CREATE INDEX IF NOT EXISTS idx_fact_orders_status ON fact_orders(status)",
        ]:
            try:
                conn.execute(text(ddl))
            except Exception:
                pass


def run(raw_dir: Path, state_path: Path, db_url: str) -> RunStats:
    started = time.perf_counter()
    data = extract(raw_dir)
    extracted = len(data["orders"])
    incremental_orders = apply_incremental_filter(data["orders"], state_path)
    valid, quarantine = validate_and_quarantine(incremental_orders)
    dims = transform(valid, data["customers"], data["products"])
    data_quality_checks(*dims)
    max_updated = valid["updated_at"].max() if len(valid) else None
    stats = RunStats(extracted, len(incremental_orders), len(valid), len(quarantine), len(dims[2]), 0.0)
    stats.elapsed_seconds = round(time.perf_counter() - started, 3)
    load(db_url, *dims, quarantine, stats)
    if max_updated is not None:
        _write_state(state_path, max_updated)
    return stats


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--raw-dir", type=Path, default=Path("data/raw"))
    p.add_argument("--state", type=Path, default=Path("data/processed/state.json"))
    p.add_argument("--db-url", default=os.environ.get("DATABASE_URL", "sqlite:///data/processed/warehouse.db"))
    args = p.parse_args()
    print(run(args.raw_dir, args.state, args.db_url))
