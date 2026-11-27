from __future__ import annotations
import argparse
from pathlib import Path
import numpy as np
import pandas as pd

STATUSES = np.array(["completed", "pending", "cancelled", "refunded"])
CHANNELS = np.array(["web", "mobile", "partner"])


def generate(out_dir: Path, rows: int, seed: int = 42) -> None:
    rng = np.random.default_rng(seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    n_customers = max(2000, rows // 20)
    n_products = max(500, rows // 100)

    customers = pd.DataFrame({
        "customer_id": np.arange(1, n_customers + 1),
        "segment": rng.choice(["consumer", "business", "vip"], n_customers, p=[0.72, 0.23, 0.05]),
        "region": rng.choice(["Northeast", "South", "Midwest", "West"], n_customers),
        "created_at": pd.Timestamp("2025-01-01") + pd.to_timedelta(rng.integers(0, 550, n_customers), unit="D"),
    })
    products = pd.DataFrame({
        "product_id": np.arange(1, n_products + 1),
        "category": rng.choice(["electronics", "home", "apparel", "sports", "beauty"], n_products),
        "unit_price": np.round(rng.uniform(5, 500, n_products), 2),
        "active": rng.choice([True, False], n_products, p=[0.96, 0.04]),
    })

    base = pd.Timestamp("2026-01-01")
    orders = pd.DataFrame({
        "order_id": np.arange(1, rows + 1),
        "customer_id": rng.integers(1, n_customers + 1, rows),
        "product_id": rng.integers(1, n_products + 1, rows),
        "quantity": rng.integers(1, 8, rows),
        "discount_pct": np.round(rng.uniform(0, 0.30, rows), 3),
        "status": rng.choice(STATUSES, rows, p=[0.78, 0.10, 0.07, 0.05]),
        "channel": rng.choice(CHANNELS, rows, p=[0.58, 0.35, 0.07]),
        "order_ts": base + pd.to_timedelta(rng.integers(0, 240 * 24 * 60, rows), unit="m"),
    })
    orders["updated_at"] = orders["order_ts"] + pd.to_timedelta(rng.integers(0, 60 * 24, rows), unit="h")

    bad = max(20, rows // 500)
    bad_idx = rng.choice(rows, bad, replace=False)
    orders.loc[bad_idx[: bad // 2], "quantity"] = -1
    orders.loc[bad_idx[bad // 2 :], "status"] = "UNKNOWN"

    dup_count = max(100, rows // 200)
    duplicates = orders.sample(dup_count, random_state=seed).copy()
    duplicates["updated_at"] = duplicates["updated_at"] + pd.Timedelta(hours=2)
    orders = pd.concat([orders, duplicates], ignore_index=True)

    customers.to_csv(out_dir / "customers.csv", index=False)
    products.to_csv(out_dir / "products.csv", index=False)
    orders.to_csv(out_dir / "orders.csv", index=False)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, default=Path("data/raw"))
    p.add_argument("--rows", type=int, default=250_000)
    p.add_argument("--seed", type=int, default=42)
    args = p.parse_args()
    generate(args.out, args.rows, args.seed)
