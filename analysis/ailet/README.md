# Analyses added for the ACM AI Letters version

Without `pyarrow`, the scripts read JSONL exports placed next to the Parquet files (`hf-dataset/data/current.jsonl`, `hf-dataset/tasks/{train,validation,test}.jsonl`). Run from the repository root; each script writes its JSON output (if any) to the current directory. Pass a different repo root as the first argument if needed.

| Script | Numbers in the letter | Time |
|---|---|---|
| `make_letter_tables.py [--check]` | Rebuilds Tables 1 and 2 and every number macro in `paper/ailet/gen/extra.tex` from the JSON files in `results/ailet/`; `--check` regenerates them in memory, diffs against the committed files and fails on any mismatch or undefined macro | seconds |
| `condition_table.py` | Table 1 condition columns: per-surface Stable completeness for accepted, rejected, cancelled and error/limit cases (writes `condition_table.json`) | seconds |
| `breakdowns.py` | Stable/Stress aggregates; per-surface C1-C5 violation rates and complete-and-faithful % (artifact; writes `percond.json`) | seconds |
| `percall.py` | Per-call failure rate by scenario size, each emitted call counted once; completeness predicted by pooled and per-surface independent models | seconds |
| `regress.py` | (writes `regress.json`) Logistic regression of case completeness with scenario-clustered 95% CIs and odds ratios; excludes surfaces with no outcome variation (crewai/events), whose fixed effect would be perfectly separated (needs `statsmodels`) | seconds |
| `rules_t4.py` | Rule baseline under every protocol; T4 exact match on complete vs incomplete traces (needs `pyarrow`) | ~6 min |
| `evaluators.py` | Downstream-evaluator experiment (Section 5, Table 2). Four cautious evaluators answer right / wrong / undetermined from a trace plus the emission log; execution questions are graded against the tool-side log, and only an `ok` record counts as proof of execution. Lost verdicts (ideal trace right, recorded trace not), wrong verdicts, and what even the ideal trace leaves undetermined; scenario-clustered CIs; per-surface results (writes `evaluators.json`) | ~2 min |
| `identifiability.py` | Observationally identical cases with different labels; accuracy ceilings for the full observation (with and without surface identity) and the 24 features (writes `identifiability.json`; needs `pyarrow`) | ~1 min |
| `audit.py` | Selective auditing: held-out LOFO+scenario GBT probabilities; recall/precision at audit budgets, average precision, Brier, budget for 90% recall vs rules and random; cost weighted by calls, per framework, current releases only (writes `audit.json`) | ~5 min |
| `supplementary.py` | Lost = incompleteness identity check, a naive success judge not defined by the contract, framework-level macro averages, per-contract ranking table (`contract_rankings.md`), No-err denominators, per-surface rejected-call effects, parallel/raising co-occurrence | ~1 min |
| `contract_sensitivity.py` | Completeness, recall-only share and Stable ranking with the full contract, without C3, without C2, without both, and on capability-complete surfaces only; scenario-clustered 95% intervals; Kendall tau against the published ranking | seconds |
| `regress_penalized.py` | Ridge-penalized logit keeping crewai/events, scenario-clustered bootstrap CIs; correlations between scenario conditions | ~1 min |
| `cancel_probe.py SURFACE` | Raw spans for S01 (success) and S17 (cancelled during a tool): status, attributes, events, parent chain. Run in the surface's pinned env (see docstring) | seconds |
| `sensitivity_compare.py BASE NAME=DIR ...` | Compares scoring-boundary runs with a baseline run (see below) | seconds |
| `scen_split.py [gbm] [logreg]` | Scenario-held-out and leave-one-framework-and-scenario-out baselines (artifact table of T1-T4; needs `pyarrow`) | ~45 min per model on 2 cores |
| `paired.py` | Rule vs GBT per held-out framework (framework and scenarios unseen): wins, paired differences with bootstrap CIs, pooled vs per-framework T4 (writes `paired.json`) | ~20 min |
| `existing_tools.py` | DeepEval ToolCorrectness and Ragas ToolCallAccuracy on each recorded trace and its ideal trace; verdict flips (writes `existing_tools.json`; run in an env with `deepeval` and `ragas`, no API key) | ~10 min |
| `llm_judge.py [--n 400] [--model M] [--dry-run]` | LLM judge on recorded vs ideal traces, with and without the requested calls (writes `llm_judge.json`; needs `anthropic` and `ANTHROPIC_API_KEY`) | depends on API |
| `real_model/record_claude.py` | Records a real model's tool calls for 19 core tasks (needs `anthropic` and `ANTHROPIC_API_KEY`) | a few minutes |
| `real_model/replay_recorded.py run\|merge` | Replays recorded (or, with `--synthetic`, provider-id) responses through every surface and compares with the scripted verdicts (writes `replay_real.json` / `replay_synthetic.json`) | minutes per env |
| `cancel_triggers.py SURFACE... \| --merge FILES` | Cancellation scenarios under four routes (harness `task.cancel`, `asyncio.wait_for`, `asyncio.timeout`, failing `TaskGroup` sibling); run per env, then merge (writes `cancel_triggers.json`) | ~10 min per env |
| `batch_generated.sh` | Batch span export on the generated suite, unflushed and flushed, for the six OpenTelemetry-based surfaces (writes `batch_generated.json`) | ~20 min |
| `determinism.py` | Verdict agreement across all stored full runs of each suite (writes `determinism.json`) | seconds |

Release-history counts (strict execution-equivalence rule) come from `scripts/history_report.py`, summarized at the top of `results/HISTORY.md`.

## Details referenced by the letter

- **Observation boundary and cleanup** (`tracegap/harness.py`, `run_case`): once every run of a case has returned, been cancelled or raised, the harness waits 50 ms, then snapshots and scores the recorded trace and both logs. After scoring it polls the tool-side log every 50 ms for up to 5 s until no tool is still `running`, then waits up to 15 s for the adapter's own `drain()`, so cancelled-but-still-running tools cannot leak records into the next case.
- **Transformer baseline** (`analysis/sequence_baselines.py`, `transformer()`): 2-layer encoder, model width 64, 4 heads, learning rate 2e-3, batch 64, 6 epochs (3 with `--quick`), trained from scratch over per-call token sequences.

## Scoring-boundary sensitivity

The harness reads three environment variables; the defaults reproduce the published results.
`TRACEGAP_SETTLE_MS` (wait after the runs end, default 50), `TRACEGAP_OTEL_PROCESSOR=batch` (OpenTelemetry's
BatchSpanProcessor with its default schedule instead of the simple processor) and `TRACEGAP_FLUSH=1`
(force-flush queued spans before reading). To reproduce `results/ailet/sensitivity.json`:

    OUT=/tmp/s/base scripts/run_all.sh
    TRACEGAP_SETTLE_MS=0   OUT=/tmp/s/settle0   scripts/run_all.sh
    TRACEGAP_SETTLE_MS=500 OUT=/tmp/s/settle500 scripts/run_all.sh
    TRACEGAP_OTEL_PROCESSOR=batch OUT=/tmp/s/batch50 scripts/run_all.sh
    TRACEGAP_OTEL_PROCESSOR=batch TRACEGAP_FLUSH=1 OUT=/tmp/s/batchflush scripts/run_all.sh
    python analysis/ailet/sensitivity_compare.py /tmp/s/base settle0=/tmp/s/settle0 settle500=/tmp/s/settle500 batch50=/tmp/s/batch50 batchflush=/tmp/s/batchflush

The baseline run reproduced all 660 published core verdicts in fresh environments (Python 3.13).
Outputs of every analysis in this folder are saved in `results/ailet/`.

## Reproducing the letter's numbers

    cd results/ailet
    for s in condition_table supplementary contract_sensitivity evaluators identifiability regress determinism; do
        python ../../analysis/ailet/$s.py ../..; done
    python ../../analysis/ailet/audit.py ../..; python ../../analysis/ailet/paired.py ../..
    cd ../.. && python analysis/ailet/make_letter_tables.py --check

`--check` exits non-zero if any table cell or number in the letter differs from what the shipped results give.
The model-dependent results (`llm_judge.json`, `real_model/replay_real.json`) are optional: when present,
`make_letter_tables.py` switches the corresponding sentences of the letter on.

## Running the model-dependent experiments

    pip install anthropic && export ANTHROPIC_API_KEY=...
    python analysis/ailet/real_model/record_claude.py --model claude-sonnet-5-5   # writes results/ailet/real_model/recorded/
    for env in core semantic-kernel google-adk smolagents llamaindex crewai; do  # adapters per env as in scripts/run_all.sh
        venvs/$env/bin/python analysis/ailet/real_model/replay_recorded.py run <adapters of $env>; done
    (cd results/ailet/real_model && python ../../../analysis/ailet/real_model/replay_recorded.py merge /path/to/replay_real_*.json)
    (cd results/ailet && python ../../analysis/ailet/llm_judge.py --n 400 --model claude-sonnet-5-5)
    python analysis/ailet/make_letter_tables.py

## Scorer: never-executed calls with an unknown status

The contract's C2 requires a never-executed call to carry an error or incomplete status on surfaces that
capture status. The scorer used to accept any non-`ok` status there; it now flags `unknown` as a C2
violation (`tracegap/harness.py`, tests in `tests/test_scorer.py`). No published verdict changes: across
the whole corpus (current and past releases) the only surface that records never-executed calls with an
unknown status is `smolagents/memory`, which captures no status and is exempt from C2, and a core-suite
rerun with the stricter scorer (`results/runs/run11.json`) reproduces all 660 verdicts.
