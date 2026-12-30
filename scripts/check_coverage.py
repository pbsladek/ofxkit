import json
from pathlib import Path

totals = json.loads(Path("coverage.json").read_text(encoding="utf-8"))["totals"]
branches = totals["covered_branches"] / totals["num_branches"]
print(f"Branch coverage {branches:.2%}")
if branches < 0.90:
    raise SystemExit("Branch coverage must reach 90%")
