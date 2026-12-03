"""Artifact table of the learned-validator results (moved out of the letter): results/ailet/validators.md.

Reads paired.json (rule vs GBT per held-out framework, framework and scenarios unseen) and rules_t4.json.
Two summaries of the same predictions appear, and they differ: the per-framework mean weights each
framework once, while the pooled figure weights each trace once (frameworks differ in size and
prevalence; CrewAI has only 6 incomplete traces, all from past releases, so its T1 F1 rests on 6 positives).
Usage: python analysis/ailet/validators_table.py [ROOT]
"""
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
R = ROOT / "results/ailet"
pd_ = json.loads((R / "paired.json").read_text())
t4 = json.loads((R / "rules_t4.json").read_text())
per, summ = pd_["per_framework"], pd_["summary"]
names = {"T1": "T1 incomplete trace (F1)", "T2": "T2 unfaithful trace (F1)", "T3": "T3 defect types (macro F1)",
         "T4": "T4 exact reconstruction (case exact match)"}
L = ["# Learned validators, framework and scenarios unseen", "",
     "Mean ± s.d. over held-out frameworks (each framework weighted once); paired difference GBT − rule with a",
     "bootstrap 95% CI over frameworks. T2 is scored only on the frameworks with unfaithful traces.", "",
     "| Task | Frameworks | Rule | GBT | GBT wins | Mean difference [95% CI] | GBT loses on |", "|---|---|---|---|---|---|---|"]
for t in ("T1", "T2", "T3", "T4"):
    g = [v[t]["gbt"] for v in per.values() if v[t]]
    r = [v[t]["rule"] for v in per.values() if v[t]]
    s = summ[t]
    L.append(f"| {names[t]} | {s['frameworks']} | {np.mean(r):.3f} ± {np.std(r):.3f} | {np.mean(g):.3f} ± {np.std(g):.3f} | "
             f"{s['gbt_wins']}/{s['frameworks']} | {s['mean_diff']:+.3f} [{s['ci95'][0]:+.3f}, {s['ci95'][1]:+.3f}] | "
             f"{', '.join(s['losses']) or '—'} |")
L += ["", "## Per framework", "", "| Framework | T1 rule | T1 GBT | T1 positives | T3 rule | T3 GBT | T4 rule | T4 GBT |",
      "|---|---|---|---|---|---|---|---|"]
for f, v in per.items():
    c = lambda t, k: f"{v[t][k]:.3f}" if v[t] else "—"  # noqa: E731
    L.append(f"| {f} | {c('T1','rule')} | {c('T1','gbt')} | {v['T1']['n_pos'] if v['T1'] else 0} | {c('T3','rule')} | {c('T3','gbt')} | "
             f"{c('T4','rule')} | {c('T4','gbt')} |")
p = summ["T4_pooled"]
k = t4["t4_lofo_scen"]
m = t4["t4_lofo_scen_framework_mean_sd"]
L += ["", "## T4: pooled versus per-framework summaries", "",
      f"Pooled over all held-out traces, T4 exact match is {p['gbt']:.3f} for GBT and {p['rule']:.3f} for the rule. "
      f"Split by trace label and pooled, GBT reaches {k['gbm']['complete'][0]:.3f} on complete and {k['gbm']['incomplete'][0]:.3f} on incomplete traces "
      f"(rule {k['rules']['complete'][0]:.3f} and {k['rules']['incomplete'][0]:.3f}); "
      f"as means over frameworks the same predictions give {m['gbm']['complete'][0]:.3f} and {m['gbm']['incomplete'][0]:.3f}. "
      "The per-framework mean is higher on incomplete traces because CrewAI's 6 incomplete traces are all reconstructed exactly "
      "and count as much as Semantic Kernel's hundreds.", ""]
(R / "validators.md").write_text("\n".join(L))
print("\n".join(L))
