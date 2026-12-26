"""Evaluation harness (FR-91): TP / FP / FN, UNREADABLE rate and runtime per check.

Golden cabinets (no faults) must produce ZERO FAIL - also under tilt, blur, low light and glare (NFR-01).
Planted-fault cabinets measure recall of MUST faults. Cabinets are independent specs (split by cabinet, never by image: NFR-03).
Exit code 1 if any false alarm -> CI gate "FP = 0 or no merge".

    python -m eval.run_eval [--quick] [--json out.json]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from collections import Counter, defaultdict

from .plant_faults import variants
from .synth import Faults, files_for, make_spec, truth_for

AUG = {"tilt+6": Faults(tilt=6), "tilt-8": Faults(tilt=-8), "blur": Faults(blur=1.4), "dark": Faults(dark=0.55), "glare": Faults(glare=True),
       "real": Faults(real=True),
       "real+phone": Faults(real=True, persp=0.04, noise=6, jpeg=55, shadow=True, cast=0.08, tilt=3),
       "phone": Faults(persp=0.04, noise=6, jpeg=55, shadow=True, cast=0.08, tilt=3),
       "phone_harsh": Faults(persp=0.07, noise=12, jpeg=35, shadow=True, cast=0.15, blur=0.8, tilt=-5)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--json")
    ap.add_argument("--real", action="store_true", help="render every case in the realistic style")
    ap.add_argument("--cabinets", type=int, default=None)
    a = ap.parse_args(argv)
    os.environ.setdefault("CABINETSIGHT_DATA", tempfile.mkdtemp(prefix="cs-eval-"))
    from backend.engine import runs as R
    n = a.cabinets or (2 if a.quick else 6)
    aug = dict(list(AUG.items())[:2]) if a.quick else AUG
    stats = Counter()
    per_check: dict[str, Counter] = defaultdict(Counter)
    check_tp, check_fp, check_fn = Counter(), Counter(), Counter()
    check_time: dict[str, list[float]] = defaultdict(list)
    times = defaultdict(list)
    false_alarms, missed = [], []
    cases = []
    for seed in range(n):
        spec = make_spec(seed)
        cases.append((f"cab{seed}:golden", spec, Faults()))
        for k, f in aug.items():
            cases.append((f"cab{seed}:golden+{k}", spec, f))
        for k, f in variants(spec).items():
            cases.append((f"cab{seed}:{k}", spec, f))
    if a.real:
        from dataclasses import replace
        cases = [(lb, sp, replace(f, real=True)) for lb, sp, f in cases]
    t_start = time.time()
    for label, spec, f in cases:
        files = files_for(spec, f)
        t0 = time.perf_counter()
        run = R.create_run(files, [], label, None, "conservative", None)
        dt = time.perf_counter() - t0
        times["run"].append(dt)
        truth = truth_for(spec, f)
        faulty = f.any_fault()
        for cid, sec in (run.get("timings", {}).get("checks") or {}).items():
            check_time[cid].append(sec)
        for r in sorted(run["results"], key=lambda r: r["item"] != "shortage"):
            key = (r["check_id"], r["item"])
            v = r["verdict"]
            cc = per_check[r["check_id"]]
            cc[v] += 1
            exp = truth.get(key)
            if r["item"] == "shortage":                       # "at least N of these are missing": right if that many really are
                named = sum(x["verdict"] == "FAIL" and x["item"] in f.remove for x in run["results"])
                n = len(f.remove) - named
                right = n > 0 and (r["found"] == f"At least {n} missing" or (r["found"].endswith("missing") and sum(t in r["found"] for t in f.remove) == n))
                stats["TP" if right else "FP"] += 1
                (check_tp if right else check_fp)[r["check_id"]] += 1
                if right:
                    truth = {k: v for k, v in truth.items() if not (k[0] == "ga_presence" and k[1] in f.remove)}
                else:
                    false_alarms.append((label, r["check_id"], r["name"], r["found"], r.get("reason_code")))
                continue
            if not faulty and not (f.tilt or f.blur or f.dark != 1 or f.glare or f.real or f.persp or f.noise or f.jpeg or f.shadow or f.cast):
                stats["golden_items"] += 1
                stats["golden_unreadable"] += v == "UNREADABLE"
            if v == "FAIL":
                if exp == "FAIL":
                    stats["TP"] += 1
                    check_tp[r["check_id"]] += 1
                else:
                    stats["FP"] += 1
                    check_fp[r["check_id"]] += 1
                    false_alarms.append((label, r["check_id"], r["name"], r["found"], r.get("reason_code")))
            elif exp == "FAIL":
                stats["FN"] += 1
                check_fn[r["check_id"]] += 1
                missed.append((label, r["check_id"], r["name"], v))
        for key, exp in truth.items():
            if exp == "FAIL" and not any((x["check_id"], x["item"]) == key for x in run["results"]):
                stats["FN"] += 1
                check_fn[key[0]] += 1
                missed.append((label, key[0], key[1], "no row"))
    tp, fp, fn = stats["TP"], stats["FP"], stats["FN"]
    rep = {"cases": len(cases), "TP": tp, "FP": fp, "FN": fn,
           "fail_precision": (tp / (tp + fp)) if tp + fp else 1.0, "fault_recall": (tp / (tp + fn)) if tp + fn else 1.0,
           "unreadable_rate_on_golden": stats["golden_unreadable"] / max(1, stats["golden_items"]),
           "run_seconds_mean": sum(times["run"]) / len(times["run"]), "run_seconds_max": max(times["run"]),
           "per_check": {k: dict(v) for k, v in per_check.items()},
           "per_check_metrics": {k: {"TP": check_tp[k], "FP": check_fp[k], "FN": check_fn[k],
                                      "unreadable_rate": round(per_check[k]["UNREADABLE"] / max(1, sum(per_check[k].values())), 3),
                                      "mean_seconds": round(sum(check_time[k]) / max(1, len(check_time[k])), 3)} for k in per_check}, "false_alarms": false_alarms, "missed": missed[:40],
           "wall_seconds": round(time.time() - t_start, 1)}
    print("=" * 64)
    print(f"CabinetSight evaluation - {len(cases)} cabinets/variants")
    print("=" * 64)
    print(f"FAIL true positives : {tp}\nFalse alarms (FP)   : {fp}   <- target 0\nMissed faults (FN)  : {fn}")
    print(f"FAIL precision      : {rep['fail_precision']:.1%}   (target 100%)")
    print(f"Fault recall        : {rep['fault_recall']:.1%}   (target >= 80%)")
    print(f"UNREADABLE on golden: {rep['unreadable_rate_on_golden']:.1%}   (target <= 20%)")
    print(f"Run time mean / max : {rep['run_seconds_mean']:.1f}s / {rep['run_seconds_max']:.1f}s   (target <= 60s CPU)")
    print(f"  {'check':12s} {'TP':>4s} {'FP':>4s} {'FN':>4s} {'UNREAD%':>8s} {'sec/run':>8s}")
    for k, m in rep["per_check_metrics"].items():
        print(f"  {k:12s} {m['TP']:4d} {m['FP']:4d} {m['FN']:4d} {m['unreadable_rate']:8.1%} {m['mean_seconds']:8.2f}")
    for fa in false_alarms:
        print("FALSE ALARM:", fa)
    for m in missed[:15]:
        print("missed:", m)
    if a.json:
        open(a.json, "w").write(json.dumps(rep, indent=1, default=str))
    return 1 if fp else 0


if __name__ == "__main__":
    sys.exit(main())
