#!/usr/bin/env python3
"""
Lectio audit evaluation against known answers.

Usage:  python evaluate_audit.py [--heldout] audit_MWI-DL_*.json
        (each file = one saved audit run, made with: python run_audit.py MWI-DL --save)

Ground truth (edit TRUTH below to add or correct items):
  expected : a gap that really exists in the MWI-DL material and MUST be reported.
  negative : something that is really covered/assessed and must NOT be reported (a false alarm if it is).
Each item is looked up in one report type, by gap type(s) and a regex on the gap description.
"""
import json
import re
import sys
from pathlib import Path

# (id, kind, report_type, gap_types, regex on description, why we know)
TRUTH = [
    ("E1", "expected", "content_delivery",    {"topic_shallow_coverage", "topic_not_delivered"}, r"Autoencoders",
     "slides contain no autoencoder/GAN content (SQL check: only in the module manual)"),
    ("E2", "expected", "content_assessment",  {"question_not_taught"}, r"Generative Adversarial",
     "exam question 8 asks about GANs; the slides never teach them (planted)"),
    ("E3", "expected", "metadata_assessment", {"clo_not_assessed"}, r"M1-CLO11",
     "no exam question tests presenting results / ethics (planted)"),
    ("E4", "expected", "metadata_content",    {"clo_not_covered"}, r"M1-CLO11",
     "slides have no ethics/societal-reflection content (SQL check: 0 chunks for 'ethic')"),
    ("N1", "negative", "content_delivery",    {"topic_shallow_coverage", "topic_not_delivered"}, r"Activation functions",
     "slides cover activation functions (16 chunks)"),
    ("N2", "negative", "content_delivery",    {"topic_shallow_coverage", "topic_not_delivered"}, r"Backpropagation",
     "slides cover backpropagation (22 chunks)"),
    ("N3", "negative", "content_delivery",    {"topic_shallow_coverage", "topic_not_delivered"}, r"Transformers",
     "slides cover transformers/attention (66 and 91 chunks)"),
    ("N4", "negative", "content_assessment",  {"question_not_taught"}, r"[Ee]xam question 1 ",
     "question 1 (activation functions) is taught"),
    ("N5", "negative", "content_assessment",  {"question_not_taught"}, r"[Ee]xam question 2 ",
     "question 2 (backpropagation) is taught"),
    ("N6", "negative", "content_assessment",  {"question_not_taught"}, r"[Ee]xam question 3 ",
     "question 3 (dropout, batch norm) is taught"),
    ("N7", "negative", "content_assessment",  {"question_not_taught"}, r"[Ee]xam question 6 ",
     "question 6 (overfitting diagnosis) is taught (12 chunks)"),
    ("N8", "negative", "metadata_assessment", {"clo_not_assessed"}, r"M1-CLO2\b",
     "CLO2 (foundations of networks) is tested by questions 1 and 2"),
    ("N9", "negative", "metadata_assessment", {"clo_not_assessed"}, r"M1-CLO3\b",
     "CLO3 (training procedures) is tested by question 3"),
    ("N10", "negative", "metadata_assessment", {"clo_not_assessed"}, r"M1-CLO6\b",
     "CLO6 (DL vs classical ML) is tested by question 4"),
    ("N11", "negative", "metadata_assessment", {"clo_not_assessed"}, r"M1-CLO9\b",
     "CLO9 (diagnose training runs) is tested by question 6"),
]
# Held-out test: the exam was changed AFTER the system was tuned (python evaluate_audit.py --heldout files...)
#   - question 6 (overfitting diagnosis) removed  -> CLO9 is no longer tested by any question
#   - question 9 (reinforcement learning) added   -> not taught in the slides, tests no stated objective
HELDOUT = [
    ("H1", "expected", "content_assessment",  {"question_not_taught"}, r"Q-learning|Bellman|[Rr]einforcement",
     "new question 9 on reinforcement learning; the slides do not teach it (planted)"),
    ("H2", "expected", "metadata_assessment", {"clo_not_assessed"}, r"M1-CLO9\b",
     "question 6 was the only question testing CLO9; it was removed (planted)"),
    ("H3", "expected", "metadata_assessment", {"question_without_objective"}, r"Q-learning|Bellman|[Rr]einforcement",
     "question 9 tests none of the stated objectives (planted)"),
] + [t for t in TRUTH if t[1] == "negative" and t[0] not in ("N7", "N11")]
REPORTED = {"warning", "critical"}


def find_reports(obj):
    """Find every report dict (has report_type and gaps) anywhere in the JSON."""
    out = []
    if isinstance(obj, dict):
        if "report_type" in obj and "gaps" in obj:
            out.append(obj)
        else:
            for v in obj.values():
                out += find_reports(v)
    elif isinstance(obj, list):
        for v in obj:
            out += find_reports(v)
    return out


def load_run(path):
    reports = {}
    for r in find_reports(json.loads(Path(path).read_text())):
        reports[r["report_type"]] = r
    return reports


def check(item, reports):
    """True = flagged, False = not flagged, None = report missing or skipped (insufficient data)."""
    _id, _kind, rtype, gtypes, rx, _why = item
    rep = reports.get(rtype)
    if rep is None:
        return None
    gaps = rep.get("gaps") or []
    if any(g.get("gap_type") == "insufficient_data" for g in gaps):
        return None
    return any(
        g.get("gap_type") in gtypes and g.get("severity") in REPORTED and re.search(rx, g.get("description", ""))
        for g in gaps
    )


def main(paths):
    global TRUTH
    if paths and paths[0] == "--heldout":
        TRUTH, paths = HELDOUT, paths[1:]
        print("HELD-OUT TEST (changed exam: question 6 removed, question 9 added)")
    if not paths:
        sys.exit("Give at least one saved audit file, e.g. python evaluate_audit.py ~/audit_MWI-DL_*.json")
    runs = [(Path(p).name, load_run(p)) for p in sorted(paths)]
    n = len(runs)
    print(f"\n{n} audit run(s)\n")
    print(f"{'item':<5}{'kind':<9}{'report':<20}" + "".join(f"run{i+1:<3}" for i in range(n)) + "result")
    exp_rates, neg_rates, stable = [], [], 0
    scored = 0
    for item in TRUTH:
        marks = [check(item, rep) for _, rep in runs]
        shown = "".join(f"{'FLAG' if m else ('-   ' if m is False else 'skip')} " for m in marks)
        valid = [m for m in marks if m is not None]
        if not valid:
            res = "not evaluated"
        else:
            rate = sum(valid) / len(valid)
            if item[1] == "expected":
                exp_rates.append(rate)
                res = f"found in {sum(valid)}/{len(valid)} runs"
            else:
                neg_rates.append(rate)
                res = f"false alarm in {sum(valid)}/{len(valid)} runs" if sum(valid) else "ok"
            scored += 1
            stable += len(set(valid)) == 1
        print(f"{item[0]:<5}{item[1]:<9}{item[2]:<20}{shown}{res}")
    print()
    if exp_rates:
        print(f"Recall of planted/known gaps : {100 * sum(exp_rates) / len(exp_rates):.0f}%  ({len(exp_rates)} items, averaged over runs)")
    if neg_rates:
        print(f"False-alarm rate on covered items: {100 * sum(neg_rates) / len(neg_rates):.0f}%  ({len(neg_rates)} items, averaged over runs)")
    if scored:
        print(f"Stable across runs           : {100 * stable / scored:.0f}% of items gave the same answer in every run")

    # gaps in the last run that the truth list does not label: candidates to label next
    last = runs[-1][1]
    known = {(it[2], it[4]) for it in TRUTH}
    print("\nReported in the last run but not in the truth list (check each: real gap or false alarm?):")
    shown_any = False
    for rtype, rep in last.items():
        for g in rep.get("gaps") or []:
            if g.get("severity") not in REPORTED:
                continue
            if any(rt == rtype and re.search(rx, g.get("description", "")) for rt, rx in known):
                continue
            shown_any = True
            print(f"  [{rtype}] {g.get('gap_type')}: {g.get('description', '')[:110]}")
    if not shown_any:
        print("  (none)")


if __name__ == "__main__":
    main(sys.argv[1:])
