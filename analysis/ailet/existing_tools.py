"""Do recording gaps change what existing trace-evaluation metrics conclude?

Runs two widely used, non-LLM tool-use metrics on each current-release case twice: on the trace the
framework recorded and on the ideal trace a contract-satisfying surface would record (one record per
executed call plus one per requested call that never ran). The reference trajectory is the list of calls
the model requested (the emission log), as an evaluation dataset would store it.

  DeepEval  ToolCorrectnessMetric (tool names; threshold 1.0, i.e. every expected tool must be called)
  Ragas     ToolCallAccuracy      (tool names and arguments, in order; exact argument match)

Neither metric reads a call's status, so a failed or cancelled call that is recorded counts as a correct
tool call; the only way a gap changes their verdict is by a missing, extra or altered record. A verdict
FLIPS when the metric passes on one trace and fails on the other. Reported by tier, overall and among
incomplete cases, and per surface. Ragas is skipped on surfaces that capture no arguments.
The ideal trace and the reference both come from the emission log, so both metrics pass every ideal trace by
construction: the experiment measures how recording gaps distort agreement with the requested calls, not
whether the agent's task succeeded. Ragas failures on recorded traces are split by cause (see reason()).
DeepEval is also run with the executed calls (tool-side log) as reference, so that omitting a call that never
ran counts as correct: its failures are distortions (an executed call is missing from the record), and the
remaining differences against the requested calls are definitional (only never-run calls are missing).

Run in an environment with deepeval and ragas installed (no API key needed):
  python analysis/ailet/existing_tools.py [ROOT]     (writes existing_tools.json)
"""
import json
import os
import sys
import warnings
from collections import defaultdict
from pathlib import Path

warnings.filterwarnings("ignore")
os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "YES")
ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from table_io import read_table  # noqa: E402

from deepeval.metrics import ToolCorrectnessMetric  # noqa: E402
from deepeval.test_case import LLMTestCase, ToolCall  # noqa: E402
from ragas.dataset_schema import MultiTurnSample  # noqa: E402
from ragas.messages import AIMessage, HumanMessage, ToolCall as RToolCall  # noqa: E402
from ragas.metrics import ToolCallAccuracy  # noqa: E402
import asyncio  # noqa: E402


def norm(name):
    return name[len("tools-"):] if isinstance(name, str) and name.startswith("tools-") else name


def strip(args):
    return {k: v for k, v in (args or {}).items()}


def ideal(r):
    em = json.loads(r.emissions_json)
    return [(e["name"], strip(e["args"])) for e in em]  # every requested call is visible; executed ones with real args


def recorded(r):
    return [(norm(e["name"]), strip(e.get("args"))) for e in json.loads(r.recorded_json)]


from deepeval.models import DeepEvalBaseLLM  # noqa: E402


class _NoLLM(DeepEvalBaseLLM):
    """ToolCorrectness is deterministic; this stub only satisfies the constructor and fails if called."""
    def __init__(self):
        self.model = None

    def load_model(self):
        return None

    def generate(self, *a, **k):
        raise RuntimeError("LLM not used")

    async def a_generate(self, *a, **k):
        raise RuntimeError("LLM not used")

    def get_model_name(self):
        return "none"


_NL = _NoLLM()


def deepeval_pass(called, expected):
    m = ToolCorrectnessMetric(threshold=1.0, include_reason=False, async_mode=False, model=_NL)
    tc = LLMTestCase(input="task", actual_output="done",
                     tools_called=[ToolCall(name=n) for n, _ in called],
                     expected_tools=[ToolCall(name=n) for n, _ in expected])
    return m.measure(tc) >= 1.0


TCA = ToolCallAccuracy()


def ragas_pass(called, expected):
    s = MultiTurnSample(user_input=[HumanMessage(content="task"),
                                    AIMessage(content="", tool_calls=[RToolCall(name=n, args=a) for n, a in called])],
                        reference_tool_calls=[RToolCall(name=n, args=a) for n, a in expected])
    return asyncio.run(TCA.multi_turn_ascore(s)) >= 1.0


def _key(c):
    return json.dumps([c[0], c[1]], sort_keys=True, default=str)


def reason(rec, exp, complete, faithful):
    """Why Ragas fails on the recorded trace: incomplete trace; same calls in another order; same tools
    in the same order with different arguments (split by the case's TraceGap fidelity label); other."""
    if not complete:
        return "incomplete"
    if sorted(map(_key, rec)) == sorted(map(_key, exp)):
        return "order_only"
    if [n for n, _ in rec] == [n for n, _ in exp]:
        return "arguments_unfaithful" if not faithful else "arguments_normalization"
    return "other"


df = read_table(ROOT / "hf-dataset/data/current.parquet")
df = df[df.calibrated.astype(bool) & ~df.harness_error.fillna("").astype(bool)]
has_args = {f"{r.framework}/{r.surface}" for r in df.itertuples()
            if any(e.get("args") is not None for e in json.loads(r.recorded_json))}
no_args = {f"{r.framework}/{r.surface}" for r in df.itertuples()} - has_args
rows = []
for r in df.itertuples():
    s = f"{r.framework}/{r.surface}"
    exp, rec = ideal(r), recorded(r)
    row = dict(surface=s, tier=r.tier, complete=bool(r.complete), faithful=bool(r.faithful))
    row["deepeval_rec"], row["deepeval_ideal"] = deepeval_pass(rec, exp), deepeval_pass(exp, exp)
    # same metric with the executed calls (tool-side log) as reference: omitting a call that never ran is
    # then correct, so a failure here means an executed call is missing from the record (distortion)
    executed = [(l["name"], {}) for l in json.loads(r.ledger_json)]
    # DeepEval scores an empty expected list as a failure; with nothing executed, nothing can be missing
    row["deepeval_exec"] = deepeval_pass(rec, executed) if executed else True
    if s not in no_args:
        row["ragas_rec"], row["ragas_ideal"] = ragas_pass(rec, exp), ragas_pass(exp, exp)
        if row["ragas_rec"] != row["ragas_ideal"]:
            row["ragas_reason"] = reason(rec, exp, row["complete"], row["faithful"])
    # ground truth: did every requested call succeed? (what a user of these metrics usually wants to know)
    led = {l["tag"]: l["status"] for l in json.loads(r.ledger_json)}
    row["all_succeeded"] = all(led.get(e["tag"]) == "ok" for e in json.loads(r.emissions_json))
    rows.append(row)

out = {"surfaces_without_args": sorted(no_args)}
for metric in ("deepeval", "ragas"):
    res = {}
    for t in ("stable", "stress"):
        R = [x for x in rows if x["tier"] == t and f"{metric}_rec" in x]
        flips = [x for x in R if x[f"{metric}_rec"] != x[f"{metric}_ideal"]]
        inc = [x for x in R if not x["complete"]]
        res[t] = dict(cases=len(R), flip_pct=round(100 * len(flips) / len(R), 1),
                      flip_pct_of_incomplete=round(100 * sum(x[f"{metric}_rec"] != x[f"{metric}_ideal"] for x in inc) / max(1, len(inc)), 1),
                      flips_on_complete=sum(1 for x in flips if x["complete"]),
                      flips_on_complete_unfaithful=sum(1 for x in flips if x["complete"] and not x["faithful"]),
                      pass_rec_pct=round(100 * sum(x[f"{metric}_rec"] for x in R) / len(R), 1),
                      pass_ideal_pct=round(100 * sum(x[f"{metric}_ideal"] for x in R) / len(R), 1),
                      pass_although_a_call_failed_pct=round(100 * sum(x[f"{metric}_ideal"] and not x["all_succeeded"] for x in R) / len(R), 1))
    per = defaultdict(lambda: [0, 0])
    for x in rows:
        if x["tier"] == "stable" and f"{metric}_rec" in x:
            per[x["surface"]][0] += x[f"{metric}_rec"] != x[f"{metric}_ideal"]
            per[x["surface"]][1] += 1
    if metric == "ragas":
        from collections import Counter
        for t in ("stable", "stress"):
            res[t]["flip_reasons"] = dict(Counter(x["ragas_reason"] for x in rows
                                                  if x["tier"] == t and "ragas_reason" in x))
    if metric == "deepeval":
        for t in ("stable", "stress"):
            R = [x for x in rows if x["tier"] == t]
            n = len(R)
            dist = sum(not x["deepeval_exec"] and not x["deepeval_rec"] for x in R)
            defin = sum(x["deepeval_exec"] and not x["deepeval_rec"] for x in R)
            res[t]["vs_executed"] = dict(
                fail_pct=round(100 * sum(not x["deepeval_exec"] for x in R) / n, 1),
                fail_but_requested_pass=sum(not x["deepeval_exec"] and x["deepeval_rec"] for x in R),
                flips_distortion=dist, flips_definitional=defin,
                distortion_pct_of_requested_flips=round(100 * dist / max(1, dist + defin), 1))
    res["stable_flip_pct_by_surface"] = {s: round(100 * a / b, 1) for s, (a, b) in sorted(per.items())}
    out[metric] = res
Path("existing_tools.json").write_text(json.dumps(out, indent=1))
print(json.dumps(out, indent=1))
