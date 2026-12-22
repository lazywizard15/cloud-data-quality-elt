"""Retail order validation; reuse the original pipeline's business rules."""
import io
import json
import pandas as pd
from pydantic import BaseModel, Field, model_validator
from src.pipeline import validate_and_quarantine

MAX_ROWS = 250_000
MAX_BYTES = 25 * 1024 * 1024
REQUIRED = ["order_id", "customer_id", "product_id", "quantity", "discount_pct",
            "status", "channel", "order_ts", "updated_at"]

class InvalidDataset(ValueError):
    pass

class Rules(BaseModel):
    min_quantity: int = Field(1, ge=1)
    max_quantity: int = Field(10000, ge=1)
    max_discount: float = Field(1, ge=0, le=1)
    max_failure_rate: float = Field(0.05, ge=0, le=1)

    @model_validator(mode="after")
    def check_bounds(self):
        if self.min_quantity > self.max_quantity:
            raise ValueError("min_quantity must be <= max_quantity")
        return self

def read_dataset(data, fmt):
    try:
        if fmt == "csv":
            frame = pd.read_csv(io.BytesIO(data), nrows=MAX_ROWS + 1)
        elif fmt == "json":
            records = json.loads(data)
            if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
                raise InvalidDataset("JSON must be an array of objects")
            frame = pd.DataFrame(records)
        else:
            raise InvalidDataset("Unsupported dataset format")
    except (ValueError, UnicodeError, TypeError) as exc:
        raise InvalidDataset("Invalid CSV or JSON dataset") from exc
    if len(frame) > MAX_ROWS:
        raise InvalidDataset(f"Dataset exceeds {MAX_ROWS:,} rows")
    if frame.empty:
        raise InvalidDataset("Dataset contains no records")
    missing = sorted(set(REQUIRED) - set(frame.columns))
    if missing:
        raise InvalidDataset("Missing columns: " + ", ".join(missing))
    return frame[REQUIRED].copy()

def validate(data, fmt, rules):
    raw = read_dataset(data, fmt)
    frame = raw.copy()
    for name in ["quantity", "discount_pct"]:
        frame[name] = pd.to_numeric(frame[name], errors="coerce")
    for name in ["order_ts", "updated_at"]:
        frame[name] = pd.to_datetime(frame[name], errors="coerce", utc=True, format="mixed")
    # Treat malformed types, missing timestamps, and custom thresholds as quarantined
    # before calling the existing validation function.
    checks = {
        "invalid_order_ts": frame.order_ts.isna(),
        "invalid_updated_at": frame.updated_at.isna(),
        "quantity_outside_rule": ~frame.quantity.between(rules.min_quantity, rules.max_quantity),
        "non_integer_quantity": frame.quantity.mod(1).ne(0),
        "discount_outside_rule": ~frame.discount_pct.between(0, rules.max_discount),
    }
    for name in ["order_id", "customer_id", "product_id"]:
        checks["invalid_" + name] = frame[name].isna() | frame[name].astype(str).str.strip().eq("")
    failures = {}
    for reason, mask in checks.items():
        for index in frame.index[mask]:
            failures.setdefault(int(index), []).append(reason)
    valid, bad = validate_and_quarantine(frame.drop(index=list(failures)))
    for index, reason in bad.error_reason.items():
        failures[int(index)] = reason.split(";")
    # Preserve original values for investigation, including malformed timestamps.
    originals = json.loads(raw.to_json(orient="records", date_format="iso"))
    evidence = [{"row_number": index + 1, "reasons": reasons, "record": originals[index]}
                for index, reasons in sorted(failures.items())]
    counts = {}
    for item in evidence:
        for reason in item["reasons"]:
            counts[reason] = counts.get(reason, 0) + 1
    total, failed = len(raw), len(evidence)
    stats = {
        "total": total, "valid": len(valid), "quarantined": failed,
        "duplicates": total - failed - len(valid),
        "failure_rate": failed / total,
        "alert": failed / total > rules.max_failure_rate,
        "reason_counts": counts,
    }
    return stats, evidence
