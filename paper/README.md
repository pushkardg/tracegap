# Paper

The paper is in `tmlr/` (TMLR format). A short research-letter version for ACM AI Letters is in `ailet/` (see below).

| File | What it is |
|---|---|
| `tmlr/tracegap_tmlr.tex` / `.pdf` | Anonymous version for double-blind submission (`\usepackage{tmlr}`); the code link points to an anonymized mirror (`\codeurl`) |
| `tmlr/tracegap_preprint.tex` / `.pdf` | Named preprint for arXiv (`\usepackage[preprint]{tmlr}`, code link to GitHub). Generated from the submission source by `tmlr/make_preprint.sh` |
| `tmlr/gen/` | All tables and most data-derived numbers, written by `analysis/make_tables.py` (do not edit by hand) |
| `tmlr/figures/` | Figures, copied from `analysis/out/` |

Rebuild everything from the released results with the commands in [`analysis/README.md`](../analysis/README.md), then:

```bash
paper/tmlr/make_preprint.sh      # regenerates the preprint source and builds both PDFs
```

An earlier short version of the paper (v0.2) is in the git history; it is superseded and its numbers are out of date.

## ACM AI Letters version (`ailet/`)

| File | What it is |
|---|---|
| `ailet/tracegap_ailet.tex` | Research letter in ACM `acmart` (`acmsmall`). Set `\anonymoustrue` (default) for the anonymous submission or `\anonymousfalse` for the named copy |
| `ailet/gen/numbers.tex` | Copy of `tmlr/gen/numbers.tex` |
| `ailet/gen/extra.tex`, `tab_main.tex`, `tab_eval.tex` | Numbers and tables for the letter, written by `analysis/ailet/make_letter_tables.py` from `results/ailet/*.json` and `results/HISTORY.md` (do not edit by hand; `--check` verifies them) |

Build it on Overleaf or any TeX installation that has `acmart`. Sentences that report model-dependent results (LLM judge, replayed model responses) appear only once their result files exist; `make_letter_tables.py` switches them on.

