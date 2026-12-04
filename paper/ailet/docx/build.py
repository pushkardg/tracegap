"""Resolve the AI Letters LaTeX source into plain LaTeX that pandoc converts faithfully to .docx.

Every number comes from the same generated macro files LaTeX uses (gen/numbers.tex, gen/extra.tex,
gen/tab_*.tex); conditionals are resolved with the same flags. Usage: build.py SRC_DIR OUT.tex [--named]
"""
import re
import sys
from pathlib import Path

src, out = Path(sys.argv[1]), Path(sys.argv[2])
named = "--named" in sys.argv
tex = (src / "tracegap_ailet.tex").read_text()
gen = (src / "gen/numbers.tex").read_text() + (src / "gen/extra.tex").read_text()

# ---- flags
flags = {"anonymous": not named}
for name, val in re.findall(r"\\newif\\if(\w+)\\\1(true|false)", gen):
    flags[name] = val == "true"


def resolve_ifs(s):
    pat = re.compile(r"\\if(" + "|".join(sorted(flags, key=len, reverse=True)) + r")(?![A-Za-z])")
    while True:
        m = pat.search(s)
        if not m:
            return s
        depth, i, else_at = 1, m.end(), None
        tok = re.compile(r"\\(if[A-Za-z]+|else|fi)(?![A-Za-z])")
        while depth:
            t = tok.search(s, i)
            if t.group(1).startswith("if") and t.group(1) not in ("ifnum",):
                depth += 1
            elif t.group(1) == "else" and depth == 1:
                else_at = t
            elif t.group(1) == "fi":
                depth -= 1
            i = t.end()
        fi = t
        body_true = s[m.end(): else_at.start() if else_at else fi.start()]
        body_false = s[else_at.end(): fi.start()] if else_at else ""
        keep = body_true if flags[m.group(1)] else body_false
        keep = re.sub(r"^\{\}", "", keep)
        after = s[fi.end():]
        after = re.sub(r"^\{\}", "", after)
        s = s[: m.start()] + keep + after


# remove the \newif / \anonymoustrue header and documentclass switch
tex = re.sub(r"\\newif\\ifanonymous\n\\anonymoustrue\n", "", tex)
tex = resolve_ifs(tex)

# ---- macros
macros = {}
for k, v in re.findall(r"\\newcommand\{\\(\w+)\}\{((?:[^{}]|\{[^{}]*\})*)\}", gen):
    macros[k] = v
macros["codeurl"] = (r"\url{https://github.com/pushkardg/tracegap}" if named
                     else r"\url{https://anonymous.4open.science/r/tracegap}")


def expand(s):
    for _ in range(5):
        new = re.sub(r"\\(" + "|".join(sorted(macros, key=len, reverse=True)) + r")(?![A-Za-z])(\{\})?",
                     lambda m: macros[m.group(1)].replace("\\", "\\\\"), s)
        new = re.sub(r"\\\\", r"\\", new) if False else new
        if new == s:
            return s
        s = new
    return s


# the regex replacement above escapes backslashes; do a safe manual expansion instead
def expand_safe(s):
    names = sorted(macros, key=len, reverse=True)
    rx = re.compile(r"\\(" + "|".join(names) + r")(?![A-Za-z])(\{\})?")
    for _ in range(5):
        out_, last = [], 0
        for m in rx.finditer(s):
            out_.append(s[last:m.start()])
            out_.append(macros[m.group(1)])
            last = m.end()
        out_.append(s[last:])
        new = "".join(out_)
        if new == s:
            return s
        s = new
    return s


tables = {n: (src / "gen" / n).read_text() for n in ("tab_main.tex", "tab_eval.tex")}
tex = re.sub(r"\\inputtable\{gen/(tab_\w+\.tex)\}", lambda m: tables[m.group(1)], tex)
tex = expand_safe(tex)

# ---- front matter
body = tex[tex.index("\\begin{document}") + len("\\begin{document}"): tex.index("\\end{document}")]
title = re.search(r"\\title\{(.*?)\}\n", body).group(1)
abstract = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", body, re.S).group(1).strip()
keywords = re.search(r"\\keywords\{(.*?)\}", body).group(1)
ccs = "; ".join(x.replace("~", " → ") for x in re.findall(r"\\ccsdesc\[\d+\]\{(.*?)\}", body))
body = body[body.index("\\maketitle") + len("\\maketitle"):]
body = body.replace("\\bibliographystyle{ACM-Reference-Format}\n\\bibliography{refs}", "")

# ---- figure
body = re.sub(r"\\begin\{tikzpicture\}.*?\\end\{tikzpicture\}", r"\\includegraphics[width=4.8in]{fig1.png}", body, flags=re.S)

# ---- numbering of sections, tables, figures; resolve \ref
labels, sec = {}, 0
for m in re.finditer(r"\\section\{(.*?)\}(\s*\\label\{(.*?)\})?", body):
    sec += 1
    if m.group(3):
        labels[m.group(3)] = str(sec)
for n, m in enumerate(re.finditer(r"\\label\{(tab:\w+)\}", body), 1):
    labels[m.group(1)] = str(n)
for n, m in enumerate(re.finditer(r"\\label\{(fig:\w+)\}", body), 1):
    labels[m.group(1)] = str(n)
body = re.sub(r"\\S\\ref\{(sec:\w+)\}", lambda m: "Section " + labels[m.group(1)], body)
body = re.sub(r"Table~\\ref\{(tab:\w+)\}", lambda m: "Table " + labels[m.group(1)], body)
body = re.sub(r"Section~\\ref\{(sec:\w+)\}", lambda m: "Section " + labels[m.group(1)], body)
body = re.sub(r"Figure~\\ref\{(fig:\w+)\}", lambda m: "Figure " + labels[m.group(1)], body)
assert "\\ref{" not in body, re.findall(r".{30}\\ref\{.*?\}", body)
sec = 0


def number_section(m):
    global sec
    sec += 1
    return f"\\section*{{{sec}. {m.group(1)}}}"


body = re.sub(r"\\section\{(.*?)\}", number_section, body)
body = re.sub(r"\\label\{[^}]*\}", "", body)

# ---- tables: flatten headers, drop layout-only commands, caption above
def flatten_table(tbl, header):
    tbl = re.sub(r"\\begin\{adjustbox\}\{[^}]*\}|\\end\{adjustbox\}", "", tbl)
    tbl = re.sub(r"\\setlength\{\\tabcolsep\}\{[^}]*\}|\\centering\\small|\\centering", "", tbl)
    tbl = re.sub(r"\\cmidrule\([^)]*\)\{[^}]*\}", "", tbl)
    rows = tbl.split("\\midrule", 1)
    head_end = tbl.index("\\midrule")
    start = tbl.index("\\toprule") + len("\\toprule")
    tbl = tbl[:start] + "\n" + header + " \\\\\n" + tbl[head_end:]
    return tbl


def table_block(m):
    block = m.group(0)
    cap = re.search(r"\\caption\{((?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*)\}", block).group(1)
    tab = re.search(r"\\begin\{tabular\}.*?\\end\{tabular\}", block, re.S).group(0)
    if "Surface &" in tab:
        hdr = r"Surface & Stable [95\% CI] & Acc. & Rej. & Canc. & Err. & Stress"
    else:
        hdr = r"Evaluator & Wrong, Stable & Wrong, Stress & Ideal und., Stable & Ideal und., Stress & Lost, Stable & Lost, Stress"
    tab = flatten_table(tab, hdr)
    n = "1" if "Surface &" in tab else "2"
    return f"\n\n\\textbf{{Table {n}.}} {cap}\n\n{tab}\n\n"


body = re.sub(r"\\begin\{table\}\[t\].*?\\end\{table\}", table_block, body, flags=re.S)
body = re.sub(r"\\begin\{figure\}\[t\](.*?)\\caption\{(.*?)\}\s*\\end\{figure\}",
              lambda m: m.group(1).replace("\\centering", "") + "\n\n\\textbf{Figure 1.} " + m.group(2) + "\n\n",
              body, flags=re.S)
body = body.replace("\\hfill\\rule{0.5em}{0.5em}", "")
body = body.replace("$^\\dagger$", "\\textsuperscript{†}").replace("$^\\ddagger$", "\\textsuperscript{‡}")
body = body.replace("\\rule{0.5em}{0.5em}", "")

MATH = {
    "$'$": "′", "$+$": "+", "$-$": "−",
    r"$G\in\mathcal{G}$": r"\emph{G} ∈ 𝒢", r"$G_1, G_2\in\mathcal{G}$": r"\emph{G}₁, \emph{G}₂ ∈ 𝒢",
    "$O$": r"\emph{O}", "$O=(M,T,R)$": r"\emph{O} = (\emph{M}, \emph{T}, \emph{R})", "$P$": r"\emph{P}",
    "$P(G)$": r"\emph{P}(\emph{G})", r"$P(G_1)\neq P(G_2)$": r"\emph{P}(\emph{G}₁) ≠ \emph{P}(\emph{G}₂)",
    r"$\mathcal{G}$": "𝒢", r"$\tau=0.46$": "τ = 0.46", r"$\tau=0.85$": "τ = 0.85"}
for k, v in MATH.items():
    body = body.replace(k, v)
left = re.findall(r"\$[^$]*\$", body)
assert not left, left
author = ("Anonymous Author(s)" if not named else
          "Pushkar Devanahalli Gopalakrishna, Independent Researcher, Bothell, WA, USA (pushkar87dg@gmail.com)")
doc = (
    "\\documentclass{article}\n\\usepackage{graphicx}\n\\usepackage{booktabs}\n\\usepackage{hyperref}\n"
    f"\\title{{{title}}}\n\\author{{{author}}}\n\\date{{}}\n"
    "\\begin{document}\n\\maketitle\n"
    f"\\begin{{abstract}}\n{abstract}\n\\end{{abstract}}\n\n"
    f"\\textbf{{CCS Concepts:}} {ccs}.\n\n\\textbf{{Keywords:}} {keywords}.\n\n"
    + body + "\n\\section*{References}\n\n\\end{document}\n")
leftover = sorted(set(re.findall(r"\\([A-Za-z]+)", doc)) - {
    "documentclass", "usepackage", "title", "author", "date", "begin", "end", "maketitle", "textbf", "emph",
    "cite", "section", "texttt", "textsf", "url", "includegraphics", "toprule", "midrule", "bottomrule",
    "mathcal", "neq", "in", "tau", "ldots", "quad", "_", "dagger", "ddagger", "S"})
print("commands left for pandoc:", leftover)
out.write_text(doc)
