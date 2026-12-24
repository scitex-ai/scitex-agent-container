#!/bin/sh
# Use the installed packages the way customers and SciTeX Hub do; stops the
# build when a number or an entry point is wrong. Needs requirements.txt.
set -e
python - <<'EOF'
from pathlib import Path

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
