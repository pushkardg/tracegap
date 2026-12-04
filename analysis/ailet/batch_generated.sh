#!/usr/bin/env bash
# Delivery check on the generated suite: export spans through a BatchSpanProcessor and score without
# flushing (what a consumer reading early sees), then with a flush (what it eventually sees), on the six
# OpenTelemetry-based surfaces (SKIP_FLUSH=1 runs only the unflushed condition; the flushed one changed no
# core verdict). Compares each with the published generated-suite verdicts and writes
# results/ailet/batch_generated.json.   Usage: ENV_DIR=venvs analysis/ailet/batch_generated.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
ENV_DIR="${ENV_DIR:-.envs}"; OUT="${OUT:-/tmp/tracegap-batchgen}"
declare -A SURF=([core]="autogen/otel pydantic-ai/otel" [smolagents]="smolagents/openinference"
                 [llamaindex]="llamaindex/openinference" [semantic-kernel]="semantic-kernel/otel" [google-adk]="google-adk/otel")
CONDS="batch batchflush"; [ "${SKIP_FLUSH:-0}" = 1 ] && CONDS="batch"
for cond in $CONDS; do
  mkdir -p "$OUT/$cond/parts"
  for env in core smolagents llamaindex semantic-kernel google-adk; do
    flush=0; [ "$cond" = batchflush ] && flush=1
    TRACEGAP_OTEL_PROCESSOR=batch TRACEGAP_FLUSH=$flush "$ENV_DIR/$env/bin/python" -m tracegap.cli \
      --adapters ${SURF[$env]} --suite generated --n 200 --seed 1 --out "$OUT/$cond/parts/$env.json" --traces ''
  done
  python3 -m tracegap.merge "$OUT/$cond/results.json" "$OUT"/$cond/parts/*.json
done
python3 - "$OUT" <<'PY'
import json, sys
from pathlib import Path
out = Path(sys.argv[1])
sys.path.insert(0, ".")
from tracegap.tiers import tiers_for
_g = json.load(open("results/generated/results.json"))
tiers = tiers_for(_g)
base = {(r["adapter"], r["scenario"], r["mode"]): r["complete"] for r in _g["results"]}
res = {}
for cond in ("batch", "batchflush"):
    if not (out / cond / "results.json").exists():
        continue
    rows = json.load(open(out / cond / "results.json"))["results"]
    changed = [r for r in rows if r["complete"] != base[(r["adapter"], r["scenario"], r["mode"])]]
    res[cond] = {"cases": len(rows), "changed": len(changed), "to_incomplete": sum(not r["complete"] for r in changed),
                 "changed_stable": sum(tiers[r["scenario"]] == "stable" for r in changed),
                 "by_surface": {s: sum(r["adapter"] == s for r in changed) for s in sorted({r["adapter"] for r in rows})}}
summary = {"cases": res["batch"]["cases"], "changed": res["batch"]["changed"], "flushed_changed": res["batchflush"]["changed"] if "batchflush" in res else None,
           "flushed_changed_stable": res["batchflush"]["changed_stable"] if "batchflush" in res else None,
           "detail": res}
Path("results/ailet/batch_generated.json").write_text(json.dumps(summary, indent=1))
print(json.dumps(summary, indent=1))
PY
