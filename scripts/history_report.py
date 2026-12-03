#!/usr/bin/env python3
"""Summarise the version matrix: per framework/surface, how completeness and
fidelity changed across releases, and which scenarios changed verdict.

A verdict change is attributed to tracing only when the framework executed the
scenario identically in both releases: the same number of executed calls and
of emitted-but-never-executed calls, and the same run outcome (completed,
cancelled, raised). Otherwise the framework itself behaved differently, and the
change is listed as coinciding with an execution change.

    python scripts/history_report.py > results/HISTORY.md
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VDIR = ROOT / "results" / "versions"


def vkey(v: str):
    return tuple(int(x) if x.isdigit() else 0 for x in v.replace("post", ".").split("."))


def execution(r) -> tuple:
    """What the framework did, independent of what it recorded."""
    return (r["executed"], r["unexecuted"], r["run_outcome"])


def describe(ea: tuple, eb: tuple) -> str:
    parts = []
    if ea[0] != eb[0]:
        parts.append(f"executed calls {ea[0]} -> {eb[0]}")
    if ea[1] != eb[1]:
        parts.append(f"never-executed calls {ea[1]} -> {eb[1]}")
    if ea[2] != eb[2]:
        parts.append(f"run outcome {ea[2]} -> {eb[2]}")
    return "; ".join(parts)


def calibrated(rs) -> bool:
    """S01 (one successful call) is the calibration case: if a surface fails it,
    the surface is absent in that version or reports in a format the current
    adapter does not read, so the version is left out of the history."""
    s01 = [r for r in rs if r["scenario"] == "S01"]
    return bool(s01) and all(r["passed"] for r in s01)


def main() -> None:
    status = json.loads((VDIR / "status.json").read_text())
    per = defaultdict(dict)  # (adapter) -> version -> {(scn,mode): (complete, faithful)}
    released = {}
    uncalibrated = []
    for f in sorted(VDIR.glob("*/*.json")):
        fw, ver = f.parent.name, f.stem
        data = json.loads(f.read_text())
        st = status.get(f"{fw}=={ver}", {})
        if not data["results"] or st.get("harness_errors"):
            continue
        released[(fw, ver)] = st.get("released", "")
        by_adapter = defaultdict(list)
        for r in data["results"]:
            by_adapter[r["adapter"]].append(r)
        for adapter, rs in by_adapter.items():
            if not calibrated(rs):
                uncalibrated.append(f"{adapter} {ver}")
                continue
            for r in rs:
                per[adapter].setdefault(ver, {})[(r["scenario"], r["mode"])] = (
                    r["complete"], r["faithful"], execution(r))

    totals = {"tracing": [], "execution": []}
    lines = ["# TraceGap version history", ""]
    covered = sum(1 for s in status.values() if s.get("ok") and not s.get("harness_errors"))
    lines.append(f"Core suite (22 scenarios x 2 modes) run against {covered} released versions of 9 frameworks. "
                 "Each version's dependencies were resolved as of one day after its release where that still "
                 "installs; see results/versions/status.json for the resolution used per version.")
    lines.append("")
    missing = [k for k, s in status.items() if not s.get("ok") or s.get("harness_errors")]
    if missing:
        lines.append("Not covered: " + ", ".join(sorted(missing)) + ".")
        lines.append("")
    if uncalibrated:
        lines.append("Left out because the calibration case S01 (one successful call) fails, meaning the surface "
                     "is absent in that version or reports in a format the current adapter does not read: "
                     + ", ".join(sorted(uncalibrated)) + ".")
        lines.append("")
    for adapter in sorted(per):
        fw = adapter.split("/")[0]
        vers = sorted(per[adapter], key=vkey)
        lines.append(f"## {adapter}")
        lines.append("")
        lines.append("| Version | Released | Complete | Faithful |")
        lines.append("|---|---|---|---|")
        fwdir = {"openai-agents": "openai-agents", "pydantic-ai": "pydantic-ai", "langgraph": "langgraph",
                 "autogen": "autogen", "smolagents": "smolagents", "llamaindex": "llamaindex",
                 "semantic-kernel": "semantic-kernel", "google-adk": "google-adk", "crewai": "crewai"}[fw]
        for v in reversed(vers):
            cells = per[adapter][v]
            c = sum(x[0] for x in cells.values())
            fa = sum(x[1] for x in cells.values())  # noqa: F841
            lines.append(f"| {v} | {released.get((fwdir, v), '')} | {c}/{len(cells)} | {fa}/{len(cells)} |")
        lines.append("")
        changes = []
        for a, b in zip(vers, vers[1:]):
            for k in sorted(set(per[adapter][a]) & set(per[adapter][b])):
                (ca, fa, ea), (cb, fb, eb) = per[adapter][a][k], per[adapter][b][k]
                if (ca, fa) != (cb, fb):
                    def lab(c, f):
                        return ("complete" if c else "incomplete") + (", faithful" if f else ", unfaithful")
                    note = "" if ea == eb else (f" (execution changed: {describe(ea, eb)}; "
                                                "not attributed to tracing)")
                    if ca != cb:
                        totals["tracing" if ea == eb else "execution"].append((adapter, a, b, ca, cb))
                    changes.append(f"- {a} -> {b}: {k[0]} {k[1]}: {lab(ca, fa)} -> {lab(cb, fb)}{note}")
        if changes:
            lines.append("Verdict changes between consecutive versions:")
            lines.append("")
            lines.extend(changes)
        else:
            lines.append("No verdict changed across the versions tested.")
        lines.append("")
    tr = totals["tracing"]
    reg = sum(1 for t in tr if t[3] and not t[4])
    imp = sum(1 for t in tr if not t[3] and t[4])
    summary = [
        "## Summary", "",
        "Completeness changes between consecutive releases where the framework executed the scenario identically "
        f"(attributed to tracing): {reg} case verdicts regressed and {imp} improved, in "
        f"{len({t[:3] for t in tr})} release transitions on {len({t[0] for t in tr})} surfaces. "
        f"A further {len(totals['execution'])} completeness changes coincided with an execution change and are not "
        "attributed to tracing.", ""]
    print("\n".join(lines[:4] + summary + lines[4:]))


if __name__ == "__main__":
    main()
