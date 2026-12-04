#!/usr/bin/env bash
# Build the Word version of the letter from the same LaTeX source and generated numbers.
#   paper/ailet/docx/make_docx.sh            -> tracegap_ailet_anonymous.docx
#   paper/ailet/docx/make_docx.sh --named    -> tracegap_ailet.docx
# Needs pandoc >= 3. fig1.png is the TikZ overview figure rendered at 300 dpi.
set -euo pipefail
cd "$(dirname "$0")"
name=tracegap_ailet_anonymous; [ "${1:-}" = "--named" ] && name=tracegap_ailet
python3 build.py .. /tmp/$name.tex ${1:-}
pandoc /tmp/$name.tex -f latex -t docx --citeproc --bibliography refs_docx.bib --csl acm-numeric.csl \
  --reference-doc reference.docx --resource-path . -o /tmp/raw_$name.docx
python3 post.py /tmp/raw_$name.docx $name.docx
echo "wrote paper/ailet/docx/$name.docx"
