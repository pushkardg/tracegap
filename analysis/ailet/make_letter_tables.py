"""Regenerate the AI Letters tables and number macros from released result files, or check them.

Inputs (all shipped): results/results.json, results/generated/results.json, results/HISTORY.md,
analysis/out/analysis.json (per-surface bootstrap intervals) and results/ailet/*.json written by the
scripts in this directory. Outputs: paper/ailet/gen/tab_main.tex, tab_eval.tex and extra.tex.
Optional inputs (llm_judge.json, real_model/replay_real.json, batch_generated.json) switch the
corresponding sentences of the letter on through \\ifljdone, \\ifreplaydone and \\ifbatchgen.

  python analysis/ailet/make_letter_tables.py            # write paper/ailet/gen/*
  python analysis/ailet/make_letter_tables.py --check    # regenerate in memory and diff; exit 1 on mismatch

numbers.tex (shared with the long version) is produced by analysis/make_tables.py; --check also verifies
that every macro the letter uses is defined.
"""
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tracegap.report import tiered  # noqa: E402
from tracegap.tiers import tiers_for  # noqa: E402

R = ROOT / "results" / "ailet"
G = ROOT / "paper" / "ailet" / "gen"
WORDS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen".split()


def J(name):
    return json.loads((R / name).read_text())


def num(n):
    return f"{n:,}".replace(",", "{,}")


def f1(x):
    return f"{x:.1f}"


macros = {}


def M(k, v):
    macros[k] = str(v)


core = json.loads((ROOT / "results/results.json").read_text())
gen = json.loads((ROOT / "results/generated/results.json").read_text())
t = tiered(core, gen)
tc, tg = tiers_for(core), tiers_for(gen)
an = json.loads((ROOT / "analysis/out/analysis.json").read_text())
cs, sup, ev, cond = J("contract_sensitivity.json"), J("supplementary.json"), J("evaluators.json"), J("condition_table.json")

# ------------------------------------------------------------------ Table 1
nofail = {s: v["calls_recorded_without_error"] for s, v in sup["no_err"].items()}
NOARGS, NOSTATUS = {"autogen/otel"}, {"smolagents/memory"}
rows = []
for k in t["order"]:
    r = t["rows"][k]
    c, f, n = r["stable"]
    sc, _, sn = r["stress"]
    lo, hi = an["bootstrap"]["ci"][k]["lo"] * 100, an["bootstrap"]["ci"][k]["hi"] * 100
    cf = [x["complete"] and x["faithful"] for d, tr in ((core, tc), (gen, tg)) for x in d["results"]
          if x["adapter"] == k and tr[x["scenario"]] == "stable"]
    cells = [f"{100 * c / n:.1f} [{lo:.0f}, {hi:.0f}]"]
    cells += [f1(cond[k][g]["pct"]) for g in ("accepted", "rejected", "cancelled", "err_limit")]
    cells += [f1(100 * sc / sn)]
    name = f"\\texttt{{{k}}}" + ("$^\\ddagger$" if k in NOSTATUS else "") + ("$^\\dagger$" if k in NOARGS else "")
    rows.append(name + " & " + " & ".join(cells) + " \\\\")
tab_main = "\n".join(rows) + "\n"

# ------------------------------------------------------------------ Table 2
Q = [("succeeded", "Every requested call succeeded?"), ("failed", "Which tools failed, how often?"),
     ("executions", "How many tool executions?"), ("tools_run", "Which tools ran?")]
bt = ev["by_tier"]
erows = []
for q, label in Q:
    v = [100 * bt[tr][q][m] for m in ("wrong", "undetermined_ideal", "lost") for tr in ("stable", "stress")]
    erows.append(label + " & " + " & ".join(f1(x) for x in v) + " \\\\")
erows.append("\\midrule")
a = [100 * bt[tr]["any"][m] for m in ("wrong", "lost") for tr in ("stable", "stress")]
erows.append(f"Any of the above & {f1(a[0])} & {f1(a[1])} & -- & -- & {f1(a[2])} & {f1(a[3])} \\\\")
tab_eval = "\n".join(erows) + "\n"

# ------------------------------------------------------------------ macros
# contract sensitivity
M("csStableCI", "{:.1f}, {:.1f}".format(*cs["full"]["stable"]["ci"]))
M("csStressCI", "{:.1f}, {:.1f}".format(*cs["full"]["stress"]["ci"]))
M("csNoCThree", f1(cs["no_C3"]["stable"]["complete_pct"]))
M("csNoCThreeCI", "{:.1f}, {:.1f}".format(*cs["no_C3"]["stable"]["ci"]))
M("csTauNoCThree", f"{cs['no_C3']['kendall_tau_vs_full']:.2f}")
M("csNoCTwo", f1(cs["no_C2"]["stable"]["complete_pct"]))
M("csTauNoCTwo", f"{cs['no_C2']['kendall_tau_vs_full']:.2f}")
M("csNoBoth", f1(cs["no_C2_C3"]["stable"]["complete_pct"]))
M("csCapable", f1(cs["capable_only"]["stable"]["complete_pct"]))
M("recallNoCThree", f1(cs["no_C3"]["recall_only_pass_pct"]))
# conditions
for g, name in (("accepted", "Accepted"), ("rejected", "Rejected"), ("cancelled", "Cancelled"), ("err_limit", "ErrLimit")):
    M(f"cond{name}", f1(cond["_pooled_pct"][g]))
for g, name in (("accepted", "Accepted"), ("rejected", "Rejected"), ("cancelled", "Cancelled"), ("err_limit", "ErrLimit")):
    M(f"cond{name}CI", "{:.1f}, {:.1f}".format(*cond["_pooled_ci95"][g]))
sp = cond["_scenarios_per_group"].values()
M("condScenMin", str(min(sp)))
M("condScenMax", str(max(sp)))
surf = [k for k in cond if not k.startswith("_")]
M("condAccFull", WORDS[sum(cond[k]["accepted"]["pct"] == 100.0 for k in surf)])
# supplementary
nj = sup["naive_success_judge"]["stable"]
M("naiveAll", f1(nj["false_success_pct_of_all"]))
M("naiveOfFailed", f1(nj["false_success_pct_of_those"]))
M("naiveFailedCases", num(nj["cases_with_a_failed_or_unrun_call"]))
M("naiveAllStress", f1(sup["naive_success_judge"]["stress"]["false_success_pct_of_all"]))
M("naiveAllRan", f1(nj["false_success_pct_all_ran"]))
M("naiveAllRanCases", num(nj["all_ran_cases_with_a_failed_call"]))
M("macroFull", f1(sup["framework_macro_stable"]["full"]))
M("macroNoCThree", f1(sup["framework_macro_stable"]["no_C3"]))
eff, eci = sup["rejected_effect_pp_by_surface"], sup["rejected_effect_pp_ci95"]
M("rejEffMin", f"{-min(v for v in eff.values() if v is not None):.0f}")
M("rejEffAdkCI", "{:.0f}, {:.0f}".format(*eci["google-adk/otel"]).replace("-", "$-$"))
M("rejEffLiCI", "{:.0f}, {:.0f}".format(*eci["llamaindex/events"]).replace("-", "$-$"))
# regression
rg = J("regress.json")
for key, name in (("rejected", "regRej"), ("parallel", "regPar"), ("cancelled", "regCanc"), ("raising_tool", "regRaise")):
    o = rg["odds_ratios"][key]
    M(name, f"{o['or_']:.2f} [{o['lo']:.2f}, {o['hi']:.2f}]")
M("regN", num(rg["n"]))
# evaluators
M("evAnyStable", f1(100 * bt["stable"]["any"]["lost"]))
M("evWrongStable", f1(100 * bt["stable"]["any"]["wrong"]))
M("evWrongStress", f1(100 * bt["stress"]["any"]["wrong"]))
M("evIdealUndet", f"{100 * bt['stable']['executions']['undetermined_ideal']:.0f}")
# identifiability
idf = J("identifiability.json")["blind_T4"]
M("idConflictCases", num(idf["cases_in_conflicting_groups"]))
M("idConflictGroups", num(idf["conflicting_groups"]))
# audit (current releases)
au = J("audit.json")["current_only"]
pc = lambda x: f"{100 * x:.0f}"  # noqa: E731
M("auditCur", pc(au["budget_for_90pct_recall"]))
M("auditCurMin", pc(au["minimum_budget_for_90pct_recall"]))
M("auditCurRules", pc(au["rules_budget_for_90pct_recall"]))
M("auditGainRule", WORDS[int(pc(au["rules_budget_for_90pct_recall"])) - int(pc(au["budget_for_90pct_recall"]))])
M("auditCurFwMin", pc(au["per_framework_budget_range"][0]))
M("auditCurFwMax", pc(au["per_framework_budget_range"][1]))
M("auditCurFwGapMin", pc(au["per_framework_gap_to_minimum_range"][0]))
M("auditCurFwGapMax", pc(au["per_framework_gap_to_minimum_range"][1]))
pf = J("audit.json")["per_framework"]
M("auditPoolPyd", pc(pf["pydantic-ai"]["budget_for_90pct_recall"]))
M("auditPoolPydMin", pc(pf["pydantic-ai"]["minimum_budget_for_90pct_recall"]))
M("auditPoolAdk", pc(pf["google-adk"]["budget_for_90pct_recall"]))
M("auditPoolAdkMin", pc(pf["google-adk"]["minimum_budget_for_90pct_recall"]))
M("auditCurCalls", pc(au["gbt_calls_for_90pct"]))
M("auditCurCallsMin", pc(au["minimum_calls_for_90pct"]))
# paired comparison (T1)
pd_ = J("paired.json")["summary"]["T1"]
M("pdWinsTOne", WORDS[pd_["gbt_wins"]])
M("pdFwTOne", WORDS[pd_["frameworks"]])
M("pdDiffTOne", f"{pd_['mean_diff']:+.2f}".replace("+", "$+$").replace("-", "$-$"))
M("pdCITOne", "{:.2f}, {:.2f}".format(*pd_["ci95"]).replace("-", "$-$"))
# history
hs = (ROOT / "results/HISTORY.md").read_text()
m = re.search(r"(\d+) case verdicts regressed and (\d+) improved", hs)
M("histReg", m.group(1))
M("histImp", m.group(2))
# cancellation routes
ct = J("cancel_triggers.json")
M("ctGen", WORDS[len([s for s in ct["scenarios"] if not s.startswith("S")])] if len(ct["scenarios"]) - 2 <= 15
  else str(len([s for s in ct["scenarios"] if not s.startswith("S")])))
same = sum(v["stable_same_verdict"] for v in ct["summary"].values())
cases = sum(v["stable_cases"] for v in ct["summary"].values())
M("ctStableSame", num(same))
M("ctStableCases", num(cases))
# delivery
se = J("sensitivity.json")
M("batchCoreFail", num(se["batch50"]["changed"]))
otel_surfaces = [s for s in t["order"] if s.endswith("/otel") or s.endswith("/openinference")]
M("batchCoreCases", num(44 * len(otel_surfaces)))
bg = R / "batch_generated.json"
if bg.exists():
    b = json.loads(bg.read_text())
    M("batchGenFail", num(b["changed"]))
    M("batchGenCases", num(b["cases"]))
# existing metrics
et = J("existing_tools.json")
M("etDeFlipStable", f1(et["deepeval"]["stable"]["flip_pct"]))
M("etDeFlipStress", f1(et["deepeval"]["stress"]["flip_pct"]))
M("etRaFlipStable", f1(et["ragas"]["stable"]["flip_pct"]))
M("etRaFlipStress", f1(et["ragas"]["stress"]["flip_pct"]))
rs_ = et["ragas"]["stable"]
M("etRaFlips", num(sum(rs_["flip_reasons"].values())))
M("etRaFlipsIncomplete", num(rs_["flip_reasons"].get("incomplete", 0)))
M("etRaFlipsOrder", num(rs_["flip_reasons"].get("order_only", 0)))
M("etRaFlipsUnfaithful", num(rs_["flips_on_complete_unfaithful"]))
M("etRaPassFailed", f1(rs_["pass_although_a_call_failed_pct"]))
M("etDeCases", num(et["deepeval"]["stable"]["cases"]))
M("etRaCases", num(rs_["cases"]))
dx, dxs = et["deepeval"]["stable"]["vs_executed"], et["deepeval"]["stress"]["vs_executed"]
M("etDeExecStable", f1(dx["fail_pct"]))
M("etDeExecStress", f1(dxs["fail_pct"]))
M("etDeDistortion", num(dx["flips_distortion"]))
M("etDeDefinitional", num(dx["flips_definitional"]))
M("etDeFlips", num(dx["flips_distortion"] + dx["flips_definitional"]))
M("etDePassFailed", f1(et["deepeval"]["stable"]["pass_although_a_call_failed_pct"]))
# replay
rs = J("real_model/replay_synthetic.json")
M("rpSynthDiff", num(rs["cases"] - rs["pattern_match"]["same_completeness_verdict"]))
M("rpSynthCases", num(rs["cases"]))
rr = R / "real_model/replay_real.json"
if rr.exists():
    d = json.loads(rr.read_text())
    M("rpModel", "\\texttt{" + d["model"][0] + "}")
    M("rpScen", str(len(d["pattern_match"]["scenarios"]) + len(d["pattern_differs"]["scenarios"])))
    M("rpMatchScen", str(len(d["pattern_match"]["scenarios"])))
    M("rpMatchSame", num(d["pattern_match"]["same_completeness_verdict"]))
    M("rpMatchCases", num(d["pattern_match"]["cases"]))
# LLM judge
lj = R / "llm_judge.json"
if lj.exists():
    d = json.loads(lj.read_text())
    M("ljModel", "\\texttt{" + d["model"] + "}")
    M("ljN", num(d["trace"]["stable"]["cases"]))
    M("ljFlipStable", f1(d["trace"]["stable"]["flip_pct"]))
    M("ljFlipIncomplete", f1(d["trace"]["stable"]["flip_pct_incomplete"]))
    M("ljFlipReqStable", f1(d["requests"]["stable"]["flip_pct"]))
    M("ljFalseYesRec", f1(d["trace"]["stable"]["false_yes_rec_pct"]))
    M("ljFalseYesIdeal", f1(d["trace"]["stable"]["false_yes_ideal_pct"]))
# determinism
dt = J("determinism.json")
M("detCoreRuns", WORDS[dt["core_runs"]])
M("detGenRuns", WORDS[dt["generated_runs"]])

bgf = bg.exists() and json.loads(bg.read_text()).get("flushed_changed_stable") == 0
if bgf:
    M("batchGenFlushStress", num(json.loads(bg.read_text())["flushed_changed"]))
flags = (f"\\newif\\ifbatchgenflush\\batchgenflush{'true' if bgf else 'false'}\n"
         f"\\newif\\ifljdone\\ljdone{'true' if lj.exists() else 'false'}\n"
         f"\\newif\\ifreplaydone\\replaydone{'true' if rr.exists() else 'false'}\n"
         f"\\newif\\ifbatchgen\\batchgen{'true' if bg.exists() else 'false'}\n")
extra = ("% Generated by analysis/ailet/make_letter_tables.py from results/ailet/*.json; do not edit.\n" + flags
         + "".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in sorted(macros.items())))
outputs = {"tab_main.tex": tab_main, "tab_eval.tex": tab_eval, "extra.tex": extra}

if "--check" in sys.argv:
    bad = [n for n, txt in outputs.items() if (G / n).read_text() != txt]
    tex = (ROOT / "paper/ailet/tracegap_ailet.tex").read_text()
    defined = set(re.findall(r"\\newcommand\{\\(\w+)\}", extra + (G / "numbers.tex").read_text()))
    used = set(re.findall(r"\\([a-zA-Z]+)(?=[\\{}\s%.,;:)\]$'-])", tex))
    known_ok = set(re.findall(r"\\newcommand\{\\(\w+)\}", tex))
    candidates = {u for u in used if re.match(r"^(cs|cond|naive|macro|rej|reg|ev|id|audit|pd|hist|ct|batch|et|rp|lj|det|abl|stable|stress|ns|n[A-Z]|mut|lo|ll|ds|gen|total)", u)}
    missing = sorted(u for u in candidates - defined - known_ok
                     if u not in {"stableCases", "stressCases"} and not u.startswith(("label", "lj", "rp", "batchGen")))
    if bad or missing:
        print("MISMATCH:", bad, "undefined macros:", missing)
        sys.exit(1)
    print("OK: tab_main.tex, tab_eval.tex and extra.tex match the released results; all macros defined.")
else:
    for n, txt in outputs.items():
        (G / n).write_text(txt)
    print("wrote", ", ".join(outputs))
