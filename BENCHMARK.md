# Local benchmark

Reproducible benchmark using the built-in synthetic retail generator.

- Generated input: 251,250 rows (250,000 base orders + 1,250 updated duplicate versions)
- Valid deduplicated rows retained: 249,500
- Malformed rows quarantined: 503
- Core transform/validation stage: ~1.23 seconds in the captured run
- End-to-end local SQLite demo: ~7.04 seconds in the captured run
- Immediate incremental rerun: 0 new rows loaded, demonstrating watermark/idempotency behavior
- Python tests: 3 passing

Hardware and environment affect runtime; these figures are local-development measurements, not production benchmarks.
