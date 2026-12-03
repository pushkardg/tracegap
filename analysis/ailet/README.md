# Analyses added for the ACM AI Letters version

Without `pyarrow`, the scripts read JSONL exports placed next to the Parquet files (`hf-dataset/data/current.jsonl`, `hf-dataset/tasks/{train,validation,test}.jsonl`). Run from the repository root; each script writes its JSON output (if any) to the current directory. Pass a different repo root as the first argument if needed.

| Script | Numbers in the letter | Time |
|---|---|---|
| `breakdowns.py` | Stable/Stress aggregates; per-surface C1-C5 violation rates and complete-and-faithful % (Table 1; writes `percond.json`) | seconds |
| `percall.py` | Per-call failure rate by scenario size, each emitted call counted once; completeness predicted by pooled and per-surface independent models | seconds |
| `regress.py` | Logistic regression of case completeness with scenario-clustered 95% CIs and odds ratios; excludes surfaces with no outcome variation (crewai/events), whose fixed effect would be perfectly separated (needs `statsmodels`) | seconds |
| `rules_t4.py` | Rule baseline under every protocol; T4 exact match on complete vs incomplete traces (needs `pyarrow`) | ~6 min |
| `evaluators.py` | Downstream-evaluator experiment (Section 5, Table 3). Four cautious evaluators answer right / wrong / undetermined from a trace plus the emission log; execution questions are graded against the tool-side log, and only an `ok` record counts as proof of execution. Lost verdicts (ideal trace right, recorded trace not), wrong verdicts, and what even the ideal trace leaves undetermined; scenario-clustered CIs; per-surface results (writes `evaluators.json`) | ~2 min |
| `identifiability.py` | Observationally identical cases with different labels; accuracy ceilings for the full observation (with and without surface identity) and the 24 features (writes `identifiability.json`; needs `pyarrow`) | ~1 min |
| `audit.py` | Selective auditing: held-out LOFO+scenario GBT probabilities; recall/precision at audit budgets, average precision, Brier, budget for 90% recall vs rules and random; cost weighted by calls, per framework, current releases only (writes `audit.json`) | ~5 min |
| `scen_split.py [gbm] [logreg]` | Scenario-held-out and leave-one-framework-and-scenario-out baselines (Table 3; needs `pyarrow`) | ~45 min per model on 2 cores |

Release-history counts (strict execution-equivalence rule) come from `scripts/history_report.py`, summarized at the top of `results/HISTORY.md`.

## Details referenced by the letter

- **Observation boundary and cleanup** (`tracegap/harness.py`, `run_case`): once every run of a case has returned, been cancelled or raised, the harness waits 50 ms, then snapshots and scores the recorded trace and both logs. After scoring it polls the tool-side log every 50 ms for up to 5 s until no tool is still `running`, then waits up to 15 s for the adapter's own `drain()`, so cancelled-but-still-running tools cannot leak records into the next case.
- **Transformer baseline** (`analysis/sequence_baselines.py`, `transformer()`): 2-layer encoder, model width 64, 4 heads, learning rate 2e-3, batch 64, 6 epochs (3 with `--quick`), trained from scratch over per-call token sequences.
