#!/bin/sh
# usage: japanese-figures.sh PYTHON
# Matplotlib's default font has no Japanese and does not look for another
# one, so labels became boxes even with the font installed. Naming both
# families keeps DejaVu Sans for Latin text and uses Noto for the rest.
set -e
MPLRC=$("$1" -c 'import matplotlib; print(matplotlib.get_data_path())')/matplotlibrc
sed -i 's/^#font\.family:.*/font.family: DejaVu Sans, Noto Sans CJK JP/' "$MPLRC"
"$1" -c 'import matplotlib as m; f=m.rcParamsDefault["font.family"]; assert f == ["DejaVu Sans", "Noto Sans CJK JP"], f'
