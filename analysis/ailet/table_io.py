"""Read a Parquet table, or its JSONL export (same path, .jsonl) when pyarrow is unavailable."""
import json
from pathlib import Path

import pandas as pd


def read_table(path):
    path = Path(path)
    jsonl = path.with_suffix(".jsonl")
    try:
        import pyarrow  # noqa: F401
        if path.exists():
            return pd.read_parquet(path)
    except ImportError:
        pass
    if not jsonl.exists():
        raise FileNotFoundError(f"need {path} (with pyarrow) or {jsonl}")
    return pd.DataFrame([json.loads(x) for x in jsonl.read_text().splitlines() if x.strip()])
