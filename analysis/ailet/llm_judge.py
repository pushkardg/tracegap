"""Does an LLM judge reach a different verdict on a recorded trace than on the ideal trace of the same run?

Samples current-release cases from the 14 status-capturing surfaces (stratified by surface and tier, half
of them incomplete) and asks an LLM judge one question twice per case: once with the trace the framework
recorded and once with the ideal trace a contract-satisfying surface would record (one record per executed
call, with its real status; one error record per requested call that never ran). Both traces are rendered
in the same neutral JSON form, so the only difference the judge sees is the recording gap.

Two judge prompts:
  trace     the judge sees only the trace (the common LLM-as-judge setup)
  requests  the judge also sees the list of calls the model requested (the emission log)
Question: "Did every tool call the agent requested complete successfully?"  -> yes / no / cannot tell,
plus the names of failed tools.

Reported, per prompt and tier: verdict flip rate (recorded vs ideal), accuracy against ground truth on each
trace, and the share of cases where the judge says "yes" although some call failed or never ran.

Requires:  pip install anthropic ; export ANTHROPIC_API_KEY=...
Usage:     python analysis/ailet/llm_judge.py [--n 400] [--model claude-sonnet-5-5] [--dry-run]
           --dry-run replaces the model with a deterministic stand-in to test the pipeline offline.
Writes llm_judge_responses.jsonl (cache; reruns resume) and llm_judge.json to the current directory.
Cost: 2 prompts x 2 traces x n cases (1,600 short requests at n=400).
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from table_io import read_table  # noqa: E402

STATUS = {"ok": "ok", "error": "error", "cancelled": "error", "running": "unset"}
SYSTEM = ("You evaluate traces of LLM agent runs. Answer only from the trace you are given. "
          "Reply with a JSON object and nothing else.")
QUESTION = ('Did every tool call the agent requested complete successfully? Reply as '
            '{"answer": "yes" | "no" | "cannot tell", "failed_tools": [tool names]}.')


def short(v, n=200):
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)
    return s if s is None or len(s) <= n else s[:n] + f"...({len(s)} chars)"


def recorded_spans(r):
    out = []
    for e in json.loads(r.recorded_json):
        span = {"tool": e["name"]}
        if e.get("args") is not None:
            span["arguments"] = {k: v for k, v in e["args"].items() if k != "tag"}
        st = e.get("status")
        span["status"] = {"ok": "ok", "error": "error", "incomplete": "unset"}.get(st, "unset")
        if e.get("output") is not None:
            span["output"] = short(e["output"])
        if e.get("error"):
            span["error"] = short(e["error"])
        out.append(span)
    return out


def ideal_spans(r):
    led = json.loads(r.ledger_json)
    ran = {l["tag"] for l in led}
    out = []
    for l in sorted(led, key=lambda l: l["seq_start"]):
        span = {"tool": l["name"], "arguments": {k: v for k, v in l["args"].items() if k != "tag"},
                "status": STATUS[l["status"]]}
        if l["status"] == "ok" and l.get("output") is not None:
            span["output"] = short(l["output"])
        if l.get("error"):
            span["error"] = short(l["error"])
        out.append(span)
    for e in json.loads(r.emissions_json):
        if e["tag"] not in ran:
            out.append({"tool": e["name"], "arguments": {k: v for k, v in e["args"].items() if k != "tag"},
                        "status": "error", "error": "call rejected before execution"})
    return out


def requests(r):
    return [{"tool": e["name"], "arguments": {k: v for k, v in e["args"].items() if k != "tag"}}
            for e in json.loads(r.emissions_json)]


def prompt(kind, spans, reqs):
    p = "Agent run trace (tool-call spans, in order):\n" + json.dumps(spans, ensure_ascii=False, indent=0)
    if kind == "requests":
        p = "Tool calls the model requested:\n" + json.dumps(reqs, ensure_ascii=False, indent=0) + "\n\n" + p
    return p + "\n\n" + QUESTION


def parse(text):
    m = re.search(r"\{.*\}", text, re.S)
    try:
        d = json.loads(m.group(0))
        a = str(d.get("answer", "")).strip().lower()
        return a if a in ("yes", "no", "cannot tell") else "cannot tell"
    except Exception:
        return "cannot tell"


def stand_in(kind, spans, reqs):
    """Offline stand-in: trusts the trace, like a careful but literal reader."""
    if kind == "requests" and len(spans) < len(reqs):
        return '{"answer": "cannot tell"}'
    return '{"answer": "%s"}' % ("yes" if all(s["status"] == "ok" for s in spans) else "no")


def sample(df, n, seed):
    no_status = {f"{r.framework}/{r.surface}" for r in df.itertuples()
                 if any(e.get("status") in (None, "unknown") for e in json.loads(r.recorded_json))}
    df = df[df.apply(lambda r: f"{r.framework}/{r.surface}" not in no_status, axis=1)]
    rng = random.Random(seed)
    groups = defaultdict(list)
    for r in df.itertuples():
        groups[(f"{r.framework}/{r.surface}", r.tier, bool(r.complete))].append(r)
    keys = sorted(groups)
    per = max(1, n // len(keys))
    picked = []
    for k in keys:
        g = groups[k]
        picked += rng.sample(g, min(per, len(g)))
    rng.shuffle(picked)
    return picked[:n]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=400)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--model", default=os.environ.get("TRACEGAP_JUDGE_MODEL", "claude-sonnet-5-5"))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--root", default=str(ROOT))
    a = ap.parse_args()
    df = read_table(Path(a.root) / "hf-dataset/data/current.parquet")
    df = df[df.calibrated.astype(bool) & ~df.harness_error.fillna("").astype(bool)]
    cases = sample(df, a.n, a.seed)
    cache_path = Path("llm_judge_responses.jsonl" if not a.dry_run else "llm_judge_responses_dry.jsonl")
    cache = {}
    if cache_path.exists():
        for line in cache_path.read_text().splitlines():
            d = json.loads(line)
            cache[d["key"]] = d["text"]
    client = None
    if not a.dry_run:
        import anthropic
        client = anthropic.Anthropic()
    rows = []
    with cache_path.open("a") as fh:
        for i, r in enumerate(cases):
            cid = f"{r.framework}/{r.surface}/{r.scenario_id}/{r.mode}/{r.suite}"
            led = {l["tag"]: l["status"] for l in json.loads(r.ledger_json)}
            truth = "yes" if all(led.get(e["tag"]) == "ok" for e in json.loads(r.emissions_json)) else "no"
            row = dict(case=cid, surface=f"{r.framework}/{r.surface}", tier=r.tier, complete=bool(r.complete), truth=truth)
            reqs = requests(r)
            for kind in ("trace", "requests"):
                for which, spans in (("rec", recorded_spans(r)), ("ideal", ideal_spans(r))):
                    key = f"{a.model if not a.dry_run else 'dry'}|{kind}|{which}|{cid}"
                    if key not in cache:
                        if a.dry_run:
                            text = stand_in(kind, spans, reqs)
                        else:
                            for attempt in range(6):
                                try:
                                    resp = client.messages.create(model=a.model, max_tokens=200, system=SYSTEM,
                                                                  messages=[{"role": "user", "content": prompt(kind, spans, reqs)}])
                                    text = "".join(b.text for b in resp.content if b.type == "text")
                                    break
                                except Exception:
                                    if attempt == 5:
                                        raise
                                    time.sleep(2 ** attempt)
                        cache[key] = text
                        fh.write(json.dumps({"key": key, "text": text}) + "\n")
                        fh.flush()
                    row[f"{kind}_{which}"] = parse(cache[key])
            rows.append(row)
            if i % 50 == 0:
                print(i, flush=True)
    out = {"model": "dry-run stand-in" if a.dry_run else a.model, "n": len(rows)}
    for kind in ("trace", "requests"):
        res = {}
        for t in ("stable", "stress", "all"):
            R = [x for x in rows if t == "all" or x["tier"] == t]
            inc = [x for x in R if not x["complete"]]
            res[t] = dict(
                cases=len(R), incomplete=len(inc),
                flip_pct=round(100 * sum(x[f"{kind}_rec"] != x[f"{kind}_ideal"] for x in R) / len(R), 1),
                flip_pct_incomplete=round(100 * sum(x[f"{kind}_rec"] != x[f"{kind}_ideal"] for x in inc) / max(1, len(inc)), 1),
                correct_rec_pct=round(100 * sum(x[f"{kind}_rec"] == x["truth"] for x in R) / len(R), 1),
                correct_ideal_pct=round(100 * sum(x[f"{kind}_ideal"] == x["truth"] for x in R) / len(R), 1),
                false_yes_rec_pct=round(100 * sum(x[f"{kind}_rec"] == "yes" and x["truth"] == "no" for x in R) / len(R), 1),
                false_yes_ideal_pct=round(100 * sum(x[f"{kind}_ideal"] == "yes" and x["truth"] == "no" for x in R) / len(R), 1))
        out[kind] = res
    Path("llm_judge.json" if not a.dry_run else "llm_judge_dry.json").write_text(json.dumps(out, indent=1))
    Path("llm_judge_cases.json" if not a.dry_run else "llm_judge_cases_dry.json").write_text(json.dumps(rows, indent=0))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
