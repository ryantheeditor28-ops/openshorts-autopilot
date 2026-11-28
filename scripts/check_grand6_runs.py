#!/usr/bin/env python3
"""Find grand6-loop Actions runs around Nov 19-21 and what the logs say."""
import json
import subprocess

out = subprocess.run(
    ["gh", "api", "repos/ryantheeditor28-ops/grand6-loop/actions/runs?per_page=100"],
    capture_output=True, text=True, timeout=120,
).stdout
data = json.loads(out.splitlines()[0]) if out.lstrip().startswith("{") else json.loads(out)
for r in data.get("workflow_runs", []):
    d = r["created_at"]
    if "2026-11-18" <= d <= "2026-11-23":
        print(d, r["event"], r["conclusion"], r["id"])
