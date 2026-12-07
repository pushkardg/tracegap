"""Compare two results.json files: ``python -m tracegap.compare OLD NEW``.

A regression is a case that was complete (or faithful) in OLD and is not in
NEW. Used by CI to fail only when trace quality gets worse. Four kinds of
change are reported separately:

* regressions: recording got worse on a case present in both runs;
* removed cases: a case in OLD is absent from NEW (a scenario, mode or whole
  adapter silently stopped running); strict mode, the default, fails on these
  unless they are listed as deliberate exclusions;
* harness errors: the case ran but the harness or adapter failed, so nothing
  was measured; strict mode fails on these too;
* excluded cases: removed cases the caller declared deliberate.
"""

from __future__ import annotations

import argparse
import json
import fnmatch
import sys
from pathlib import Path


def _index(data: dict) -> dict:
    return {(r["adapter"], r["scenario"], r["mode"]): r for r in data["results"]}


def _matches(key, patterns) -> bool:
    """A pattern is ADAPTER:SCENARIO:MODE. Each field is a shell-style glob, so '*' matches
    anything and 'crewai/*' matches every CrewAI surface. Missing fields match anything."""
    for p in patterns:
        parts = (p.split(":") + ["*", "*", "*"])[:3]
        if all(fnmatch.fnmatchcase(k, q) for q, k in zip(parts, key)):
            return True
    return False


def compare(old: dict, new: dict, exclude=()) -> dict:
    a, b = _index(old), _index(new)
    regressions, improvements = [], []
    for key in sorted(set(a) & set(b)):
        for axis in ("complete", "faithful"):
            if a[key][axis] and not b[key][axis]:
                regressions.append((key, axis, b[key]["failures"] + b[key]["fidelity_failures"]))
            elif not a[key][axis] and b[key][axis]:
                improvements.append((key, axis))
    removed = sorted(set(a) - set(b))
    return {
        "regressions": regressions,
        "improvements": improvements,
        "new_cases": sorted(set(b) - set(a)),
        "removed_cases": [k for k in removed if not _matches(k, exclude)],
        "excluded_cases": [k for k in removed if _matches(k, exclude)],
        "harness_errors": sorted(k for k, r in b.items() if r.get("run_outcome") == "harness-error"),
    }


def failed(d: dict, strict: bool = True) -> bool:
    """Regressions always fail; in strict mode, missing cases and harness errors fail too."""
    return bool(d["regressions"]) or (strict and bool(d["removed_cases"] or d["harness_errors"]))


def render_comparison(d: dict) -> str:
    lines = [f"TraceGap comparison: {len(d['regressions'])} regression(s), {len(d['improvements'])} improvement(s), "
             f"{len(d['new_cases'])} new case(s), {len(d['removed_cases'])} missing case(s), "
             f"{len(d.get('harness_errors', []))} harness error(s), {len(d.get('excluded_cases', []))} excluded case(s)"]
    for (ad, s, m), axis, why in d["regressions"]:
        lines.append(f"  REGRESSED {ad} {s} {m} ({axis})" + (f": {why[0]}" if why else ""))
    for ad, s, m in d["removed_cases"]:
        lines.append(f"  MISSING   {ad} {s} {m} (in the baseline, not in this run)")
    for ad, s, m in d.get("harness_errors", []):
        lines.append(f"  ERROR     {ad} {s} {m} (harness or adapter failure; nothing measured)")
    for (ad, s, m), axis in d["improvements"]:
        lines.append(f"  improved  {ad} {s} {m} ({axis})")
    return "\n".join(lines)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("old")
    p.add_argument("new")
    p.add_argument("--allow-missing", action="store_true", help="do not fail on missing cases or harness errors")
    p.add_argument("--exclude", nargs="*", default=[], help="deliberately excluded cases, ADAPTER:SCENARIO:MODE ('*' wildcards)")
    a = p.parse_args()
    d = compare(json.loads(Path(a.old).read_text()), json.loads(Path(a.new).read_text()), a.exclude)
    print(render_comparison(d))
    sys.exit(1 if failed(d, strict=not a.allow_missing) else 0)


if __name__ == "__main__":
    main()
