#!/bin/sh
# Japanese fonts as the default of xeCJK, then one English and one Japanese
# paper to PDF, and the text read back. A program that prints its version can
# still lack a style file or a font: until 2026-12-25 xelatex was here,
# xeCJK.sty was not, and no Japanese paper could be compiled.
#
# xeCJK takes Chinese fonts (Fandol) unless a paper names others. They lack
# Japanese forms such as U+8133, and the character is dropped from the PDF
# with a line in the log only. So Japanese fonts are the default here; a
# paper that names its own font still gets it. The test names no font and
# has such a character in it.
set -e
TEXCFG=/usr/local/share/texmf/tex/xelatex/xecjk
mkdir -p "$TEXCFG"
cat > "$TEXCFG/xeCJK.cfg" <<'EOF'
\ProvidesFile{xeCJK.cfg}[2026/12/25 Japanese fonts by default]
\setCJKmainfont{Noto Serif CJK JP}
\setCJKsansfont{Noto Sans CJK JP}
\setCJKmonofont{Noto Sans Mono CJK JP}
EOF
mktexlsr /usr/local/share/texmf
PAPERS=$(mktemp -d)
cat > "$PAPERS/english.tex" <<'EOF'
\documentclass{article}
\usepackage{natbib,siunitx,tikz}
\begin{document}
The quick brown fox
\end{document}
EOF
cat > "$PAPERS/japanese.tex" <<'EOF'
\documentclass{article}
\usepackage{xeCJK}
\begin{document}
日本語の論文、脳波
\end{document}
EOF
# "&&", not "set -e", which does nothing before "||".
(
    cd "$PAPERS" &&
    latexmk -pdf -interaction=nonstopmode -halt-on-error english.tex &&
    latexmk -xelatex -interaction=nonstopmode -halt-on-error japanese.tex &&
    pdftotext english.pdf - | grep -q "quick brown fox" &&
    pdftotext japanese.pdf - | grep -q "日本語の論文、脳波"
) > "$PAPERS/log" 2>&1 \
    || { tail -40 "$PAPERS/log"; echo "FATAL: this image cannot turn a paper into a PDF (see above)" >&2; exit 1; }
rm -rf "$PAPERS"
