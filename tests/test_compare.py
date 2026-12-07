"""CI baseline comparison: regressions, missing cases, harness errors and deliberate exclusions."""
from tracegap.compare import compare, failed


def res(*rows):
    return {"results": [dict(adapter=a, scenario=s, mode=m, complete=c, faithful=True, failures=[],
                             fidelity_failures=[], run_outcome=o) for a, s, m, c, o in rows]}


OLD = res(("x/y", "S01", "invoke", True, "completed"), ("x/y", "S02", "invoke", True, "completed"),
          ("x/y", "S03", "invoke", True, "completed"))


def test_regression_fails():
    new = res(("x/y", "S01", "invoke", False, "completed"), ("x/y", "S02", "invoke", True, "completed"),
              ("x/y", "S03", "invoke", True, "completed"))
    d = compare(OLD, new)
    assert d["regressions"] and failed(d) and failed(d, strict=False)


def test_missing_case_fails_in_strict_mode_only():
    new = res(("x/y", "S01", "invoke", True, "completed"), ("x/y", "S02", "invoke", True, "completed"))
    d = compare(OLD, new)
    assert d["removed_cases"] == [("x/y", "S03", "invoke")]
    assert failed(d) and not failed(d, strict=False)


def test_deliberate_exclusion_does_not_fail():
    new = res(("x/y", "S01", "invoke", True, "completed"), ("x/y", "S02", "invoke", True, "completed"))
    d = compare(OLD, new, exclude=["x/y:S03:*"])
    assert not d["removed_cases"] and d["excluded_cases"] == [("x/y", "S03", "invoke")] and not failed(d)


def test_harness_error_fails_in_strict_mode():
    new = res(("x/y", "S01", "invoke", True, "completed"), ("x/y", "S02", "invoke", True, "completed"),
              ("x/y", "S03", "invoke", False, "harness-error"))
    d = compare(OLD, new)
    assert d["harness_errors"] == [("x/y", "S03", "invoke")] and failed(d)


def test_unchanged_run_passes():
    assert not failed(compare(OLD, OLD))


def test_exclude_globs_match_every_surface_of_a_framework():
    old = res(("crewai/events", "S01", "invoke", True, "completed"),
              ("crewai/otel", "S01", "stream", True, "completed"),
              ("x/y", "S01", "invoke", True, "completed"))
    new = res(("x/y", "S01", "invoke", True, "completed"))
    d = compare(old, new, exclude=["crewai/*"])
    assert d["removed_cases"] == [] and len(d["excluded_cases"]) == 2 and not failed(d)


def test_exclude_glob_does_not_hide_other_frameworks():
    new = res(("x/y", "S01", "invoke", True, "completed"), ("x/y", "S02", "invoke", True, "completed"))
    d = compare(OLD, new, exclude=["crewai/*"])
    assert d["removed_cases"] == [("x/y", "S03", "invoke")] and failed(d)
