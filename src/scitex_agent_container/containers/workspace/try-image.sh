#!/bin/sh
# Use the installed packages the way customers and SciTeX Hub do; stops the
# build when a number or an entry point is wrong. Needs requirements.txt.
set -e

# SciTeX Hub gives a PATH to an instance, not to every later command; a login
# shell sets its own. Programs must be found, at the same place, in all cases.
# /usr/local/bin/scitex is written into the settings of projects.
SHORT=/usr/local/bin:/usr/bin:/bin:/usr/local/sbin:/usr/sbin:/sbin
FIND='for name in python python3 pip3 scitex scitex-dev jupyter; do
    [ "$(command -v $name)" = /usr/local/bin/$name ] || { echo "FATAL: $name is not in /usr/local/bin; PATH=$PATH" >&2; exit 1; }
done'
/bin/sh -c "$FIND"
env -i PATH="$SHORT" /bin/sh -c "$FIND"
env -i HOME=/root /bin/bash -l -c "$FIND"

python - <<'EOF'
from pathlib import Path

import fastmcp  # noqa: F401
import mcp  # noqa: F401
import numpy as np
import scipy.stats
import scitex_stats
from scitex._mcp import get_server
from scitex_writer.workspace_layout import engine_root

rng = np.random.default_rng(1)
a, b, c = (rng.normal(mean, 1.0, 12) for mean in (0.0, 0.8, 1.0))
tukey = scitex_stats.posthoc.posthoc_tukey([a, b, c], ["a", "b", "c"])
numbers = {
    "Student's t-test": (
        scitex_stats.run_test("ttest_ind", data=a, data2=b)["pvalue"],
        scipy.stats.ttest_ind(a, b).pvalue,
    ),
    # Wrong up to scitex-stats 1.3.0.
    "Tukey's test": (
        tukey["pvalue"].iloc[0],
        scipy.stats.tukey_hsd(a, b, c).pvalue[0, 1],
    ),
}
for name, (mine, right) in numbers.items():
    # Printed values are rounded; three digits tell right from wrong.
    if not np.isclose(float(mine), right, atol=1e-3):
        raise SystemExit(f"FATAL: {name}: scitex-stats says p = {mine}, scipy {right}")
if not callable(get_server):
    raise SystemExit("FATAL: scitex._mcp.get_server is not callable")
if not Path(engine_root()).is_dir():
    raise SystemExit("FATAL: scitex-writer has no compile engine")
EOF

# The paper every customer starts from, through all of scitex-writer: its
# scripts need more programs than TeX.
PAPER=$(mktemp -d)
PDF=$PAPER/paper/.scitex/writer/01_manuscript/manuscript.pdf
make_paper() {
    # "&&", not "set -e", which does nothing inside "if".
    export HOME="$PAPER"
    scitex-writer check-deps &&
        scitex-writer create-project "$PAPER/paper" --git-strategy none &&
        rm -f "$PDF" &&
        scitex-writer compile-manuscript --project "$PAPER/paper" --yes &&
        pdftotext "$PDF" - | grep -q "[A-Za-z]"
}
if ! (make_paper) > "$PAPER/log" 2>&1; then
    tail -60 "$PAPER/log"
    echo "FATAL: scitex-writer cannot make a PDF (see above)" >&2
    exit 1
fi
rm -rf "$PAPER"
