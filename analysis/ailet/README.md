# Analyses added for the ACM AI Letters version

Run from the repository root; each script writes its JSON output (if any) to the current directory. Pass a different repo root as the first argument if needed.

| Script | Numbers in the letter | Time |
|---|---|---|
| `breakdowns.py` | Stable/Stress aggregates; per-surface C1-C5 violation rates and complete-and-faithful % (Table 1; writes `percond.json`) | seconds |
| `percall.py` | Per-call failure rate by scenario size, each emitted call counted once; completeness predicted by pooled and per-surface independent models | seconds |
| `regress.py` | Logistic regression of case completeness with scenario-clustered 95% CIs and odds ratios; excludes surfaces with no outcome variation (crewai/events), whose fixed effect would be perfectly separated (needs `statsmodels`) | seconds |
| `rules_t4.py` | Rule baseline under every protocol; T4 exact match on complete vs incomplete traces (needs `pyarrow`) | ~6 min |
| `scen_split.py [gbm] [logreg]` | Scenario-held-out and leave-one-framework-and-scenario-out baselines (Table 3; needs `pyarrow`) | ~45 min per model on 2 cores |

Release-history counts (strict execution-equivalence rule) come from `scripts/history_report.py`, summarized at the top of `results/HISTORY.md`.
