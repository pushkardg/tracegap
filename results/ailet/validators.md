# Learned validators, framework and scenarios unseen

Mean ± s.d. over held-out frameworks (each framework weighted once); paired difference GBT − rule with a
bootstrap 95% CI over frameworks. T2 is scored only on the frameworks with unfaithful traces.

| Task | Frameworks | Rule | GBT | GBT wins | Mean difference [95% CI] | GBT loses on |
|---|---|---|---|---|---|---|
| T1 incomplete trace (F1) | 9 | 0.744 ± 0.274 | 0.817 ± 0.188 | 7/9 | +0.073 [+0.019, +0.147] | openai-agents, semantic-kernel |
| T2 unfaithful trace (F1) | 3 | 0.220 ± 0.125 | 0.629 ± 0.445 | 2/3 | +0.410 [-0.387, +0.879] | openai-agents |
| T3 defect types (macro F1) | 9 | 0.360 ± 0.171 | 0.693 ± 0.194 | 9/9 | +0.333 [+0.251, +0.412] | — |
| T4 exact reconstruction (case exact match) | 9 | 0.632 ± 0.093 | 0.808 ± 0.105 | 9/9 | +0.176 [+0.099, +0.262] | — |

## Per framework

| Framework | T1 rule | T1 GBT | T1 positives | T3 rule | T3 GBT | T4 rule | T4 GBT |
|---|---|---|---|---|---|---|---|
| autogen | 0.915 | 0.933 | 285 | 0.431 | 0.937 | 0.528 | 0.849 |
| crewai | 0.000 | 0.333 | 6 | 0.000 | 0.333 | 0.497 | 0.935 |
| google-adk | 0.682 | 0.760 | 322 | 0.376 | 0.780 | 0.598 | 0.704 |
| langgraph | 0.876 | 0.931 | 162 | 0.661 | 0.839 | 0.732 | 0.825 |
| llamaindex | 0.874 | 0.914 | 310 | 0.382 | 0.867 | 0.710 | 0.769 |
| openai-agents | 0.823 | 0.811 | 186 | 0.333 | 0.451 | 0.710 | 0.916 |
| pydantic-ai | 0.740 | 0.750 | 321 | 0.294 | 0.559 | 0.548 | 0.738 |
| semantic-kernel | 0.939 | 0.938 | 476 | 0.255 | 0.664 | 0.762 | 0.923 |
| smolagents | 0.844 | 0.980 | 738 | 0.507 | 0.811 | 0.605 | 0.610 |

## T4: pooled versus per-framework summaries

Pooled over all held-out traces, T4 exact match is 0.792 for GBT and 0.632 for the rule. Split by trace label and pooled, GBT reaches 0.861 on complete and 0.586 on incomplete traces (rule 0.703 and 0.423); as means over frameworks the same predictions give 0.869 and 0.637. The per-framework mean is higher on incomplete traces because CrewAI's 6 incomplete traces are all reconstructed exactly and count as much as Semantic Kernel's hundreds.
