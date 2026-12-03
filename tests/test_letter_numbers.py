"""The AI Letters tables and number macros must match what the shipped result files give."""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(not (ROOT / "analysis/out/analysis.json").exists(), reason="analysis outputs not present")
def test_letter_numbers_match_results():
    r = subprocess.run([sys.executable, str(ROOT / "analysis/ailet/make_letter_tables.py"), "--check"],
                       capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stdout + r.stderr
