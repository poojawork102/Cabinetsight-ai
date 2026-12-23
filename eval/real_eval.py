"""Score CabinetSight on REAL photos.

Layout (one folder per cabinet):  <root>/<name>/{photo.jpg, ga.pdf, wire_list.xlsx, label_list.xlsx, truth.csv}
truth.csv columns: check_id,item_or_name,expected   (expected = PASS | FAIL ; rows you did not label are ignored)
`item_or_name` matches either the result's item key or its display name.

    python -m eval.real_eval path/to/root [--profile conservative]

Prints false alarms (FAIL where truth is PASS - must be 0), missed faults and the UNREADABLE rate. Exit 1 on any false alarm.
Nothing leaves the machine.
"""
from __future__ import annotations

import argparse
import csv
import sys
import tempfile
import os
from pathlib import Path

ROLES = {"photo": "photo", "ga": "ga", "wire_list": "wire_list", "label_list": "label_list", "checklist": "checklist"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--profile", default="conservative")
    a = ap.parse_args(argv)
    os.environ.setdefault("CABINETSIGHT_DATA", tempfile.mkdtemp(prefix="cs-real-"))
    from backend.engine import runs as R
    tp = fp = fn = unr = tot = 0
    for d in sorted(p for p in Path(a.root).iterdir() if p.is_dir()):
        files = {}
        for role in ROLES:
            for f in d.glob(f"{role}.*"):
                files[role] = (f.name, f.read_bytes())
        if "photo" not in files:
            print(f"skip {d.name}: no photo.*")
            continue
        closeups = [(f.name, f.read_bytes()) for f in d.glob("closeup_*")]
        run = R.create_run(files, closeups, d.name, None, a.profile, None)
        truth = {}
        t = d / "truth.csv"
        if t.exists():
            for row in csv.DictReader(t.open()):
                truth[(row["check_id"], row["item_or_name"])] = row["expected"].strip().upper()
        for r in run["results"]:
            tot += 1
            unr += r["verdict"] == "UNREADABLE"
            exp = truth.get((r["check_id"], r["item"])) or truth.get((r["check_id"], r["name"]))
            if r["verdict"] == "FAIL" and exp == "PASS":
                fp += 1
                print(f"FALSE ALARM {d.name}: {r['check_id']} {r['name']} -> {r['reason_code']} | {r['detail']}")
            elif r["verdict"] == "FAIL" and exp == "FAIL":
                tp += 1
            elif exp == "FAIL":
                fn += 1
                print(f"missed {d.name}: {r['check_id']} {r['name']} -> {r['verdict']}")
    print(f"\nTP {tp}  FP {fp}  FN {fn}  UNREADABLE {unr}/{tot} ({unr / max(tot, 1):.0%})")
    return 1 if fp else 0


if __name__ == "__main__":
    sys.exit(main())
