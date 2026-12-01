"""Run an alignment audit for a course, wait for it and print the findings.

Usage:
  python run_audit.py MWI-DL
  python run_audit.py MWI-DL --save          # also save the full result as JSON in your home folder
"""
import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

p = argparse.ArgumentParser()
p.add_argument("course_code")
p.add_argument("--save", action="store_true", help="save the full result as JSON (~/audit_<code>_<time>.json)")
p.add_argument("--poll", type=int, default=10, help="seconds between status checks")
p.add_argument("--url", default="http://localhost:8000")
p.add_argument("--email", default="admin@lectio.ac.za")
p.add_argument("--password", default="Admin@Lectio2025!")
a = p.parse_args()
base = a.url.rstrip("/") + "/api/v1"
state = {"h": {}}


def login():
    r = requests.post(f"{base}/auth/login", json={"email": a.email, "password": a.password}, timeout=60)
    r.raise_for_status()
    state["h"] = {"Authorization": f"Bearer {r.json()['access_token']}"}


def call(method, path, **kw):
    r = requests.request(method, f"{base}{path}", headers=state["h"], timeout=120, **kw)
    if r.status_code == 401:          # access token lasts 15 minutes
        login()
        r = requests.request(method, f"{base}{path}", headers=state["h"], timeout=120, **kw)
    return r


login()
r = call("GET", "/courses")
r.raise_for_status()
data = r.json()
items = data if isinstance(data, list) else (data.get("courses") or data.get("items") or [])
match = [c for c in items if str(c.get("code", "")).upper() == a.course_code.upper()]
if not match:
    sys.exit("Course not found. Codes: " + ", ".join(str(c.get("code")) for c in items))
cid = match[0]["id"]

r = call("POST", f"/courses/{cid}/run-audit")
if r.status_code != 202:
    sys.exit(f"Could not start the audit: {r.status_code} {r.text[:300]}")
run_id = r.json()["run_id"]
print(f"Audit started (run {run_id[:8]}). Waiting...")

t0 = time.time()
run = {}
while time.time() - t0 < 3600:
    time.sleep(a.poll)
    r = call("GET", f"/runs/{run_id}")
    if r.status_code != 200:
        print(f"  status check failed: {r.status_code}")
        continue
    run = r.json()
    print(f"  {int(time.time() - t0):>4}s  {run.get('status')}")
    if run.get("status") not in ("running", "pending", "queued"):
        break
else:
    sys.exit("Timed out after 60 minutes. Check: docker compose logs backend --tail=50")

print(f"\nRun finished: {run.get('status')} in {int(time.time() - t0)}s, tokens used: {run.get('total_tokens')}")
if run.get("error_message"):
    print(f"Error: {run['error_message']}")

r = call("GET", f"/courses/{cid}/reports")
r.raise_for_status()
reports = r.json()
try:
    started = datetime.fromisoformat(run["started_at"])
    fresh = [x for x in reports if datetime.fromisoformat(x["generated_at"]) >= started]
except Exception:  # noqa: BLE001
    fresh = reports[:6]
if not fresh:
    print("No reports were created by this run.")
    sys.exit(1)

full = []
print(f"\n{len(fresh)} report(s):")
for rep in fresh:
    d = call("GET", f"/reports/{rep['id']}").json()
    full.append(d)
    print(f"\n=== {d['report_type']}   score {d['overall_score']*100:.0f}%   gaps {len(d['gaps'])}   status {d['status']}")
    order = {"critical": 0, "warning": 1, "info": 2}
    for g in sorted(d["gaps"], key=lambda g: order.get(g["severity"], 3))[:8]:
        print(f"  [{g['severity']:<8}] {g['gap_type']:<24} {g['score']*100:.0f}%  {g['description'][:150]}")
    if len(d["gaps"]) > 8:
        print(f"  ... and {len(d['gaps']) - 8} more")

if a.save:
    out = Path.home() / f"audit_{a.course_code}_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.write_text(json.dumps({"run": run, "reports": full}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSaved: {out}")
