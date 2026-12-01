"""Upload course materials into a LECTIO course (creates the course if it does not exist).

Folder layout (use only the folders you need):
  FOLDER/
    module_manual/  module description / handbook  -> "module_manual"
    syllabus/       syllabus                        -> "syllabus"
    slides/         lecture slides                  -> "slides"
    assignment/     exercises and exams             -> "assignment"
    transcript/     lecture transcripts             -> "transcript"
    other/          anything else                   -> "other"

Usage:
  python upload_materials.py FOLDER --course MWI-DL --title "Deep Learning" --dry-run
  python upload_materials.py FOLDER --course MWI-DL --title "Deep Learning"
"""
import argparse
import sys
from pathlib import Path

import requests

TYPES = ["module_manual", "syllabus", "slides", "assignment", "transcript", "other"]
EXTS = {".pdf", ".docx", ".pptx", ".txt", ".vtt"}

p = argparse.ArgumentParser()
p.add_argument("folder")
p.add_argument("--course", required=True, help="course code, e.g. MWI-DL")
p.add_argument("--title", help="course title; used to create the course if it does not exist")
p.add_argument("--dry-run", action="store_true", help="only list what would be uploaded")
p.add_argument("--url", default="http://localhost:8000")
p.add_argument("--email", default="admin@lectio.ac.za")
p.add_argument("--password", default="Admin@Lectio2025!")
a = p.parse_args()

root = Path(a.folder).expanduser()
if not root.is_dir():
    sys.exit(f"Folder not found: {root}")

files = []
for t in TYPES:
    d = root / t
    if not d.is_dir():
        continue
    for f in sorted(d.rglob("*")):
        if f.is_file() and not f.name.startswith(".") and f.suffix.lower() in EXTS:
            files.append((t, f))
if not files:
    sys.exit("No files found. Put PDFs into the folders module_manual/, slides/, assignment/, transcript/.")

print("Found: " + ", ".join(f"{t}={sum(1 for x, _ in files if x == t)}" for t in TYPES if any(x == t for x, _ in files)))
if a.dry_run:
    for t, f in files:
        print(f"  would upload [{t}] {f.name}")
    sys.exit(0)

base = a.url.rstrip("/") + "/api/v1"
state = {"headers": {}}


def login():
    r = requests.post(f"{base}/auth/login", json={"email": a.email, "password": a.password}, timeout=30)
    r.raise_for_status()
    state["headers"] = {"Authorization": f"Bearer {r.json()['access_token']}"}


def list_courses():
    r = requests.get(f"{base}/courses", headers=state["headers"], timeout=30)
    r.raise_for_status()
    data = r.json()
    return data if isinstance(data, list) else (data.get("courses") or data.get("items") or [])


login()
match = [c for c in list_courses() if str(c.get("code", "")).upper() == a.course.upper()]
if match:
    cid = match[0]["id"]
    print(f"Using existing course {a.course}")
else:
    if not a.title:
        sys.exit(f"Course {a.course} does not exist. Add --title \"...\" to create it.")
    r = requests.post(f"{base}/courses", headers=state["headers"],
                      json={"code": a.course.upper(), "title": a.title}, timeout=30)
    if r.status_code != 201:
        sys.exit(f"Could not create course: {r.status_code} {r.text[:200]}")
    cid = r.json()["id"]
    print(f"Created course {a.course.upper()} - {a.title}")


def upload(path, artifact_type):
    def send():
        with open(path, "rb") as fh:
            return requests.post(
                f"{base}/courses/{cid}/artifacts",
                headers=state["headers"],
                files={"file": (path.name, fh)},
                data={"artifact_type": artifact_type},
                timeout=600,
            )
    r = send()
    if r.status_code == 401:  # token lasts 15 minutes
        login()
        r = send()
    return r


ok = dup = failed = 0
for t, f in files:
    r = upload(f, t)
    if r.status_code == 201:
        ok += 1
        print(f"  OK   [{t}] {f.name}")
    elif r.status_code == 409:
        dup += 1
        print(f"  DUP  [{t}] {f.name} (already uploaded)")
    else:
        failed += 1
        print(f"  FAIL [{t}] {f.name}: {r.status_code} {r.text[:200]}")
print(f"\nDone. uploaded={ok}, duplicates={dup}, failed={failed}")
