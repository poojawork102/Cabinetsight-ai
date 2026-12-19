"""Fault planting (FR-90): labelled faulty variants of correct cabinets. Usage: python -m eval.plant_faults OUTDIR [N]"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .synth import Faults, files_for, make_spec


def variants(spec):
    t = [x for r in spec.rails for x in r]
    r0 = spec.rails[0]
    return {
        "remove_device": Faults(remove=[t[5]]),
        "swap_breakers": Faults(swap=[(r0[1], r0[2])]),
        "wrong_label": Faults(wrong_label={t[2]: t[2][:-1] + ("9" if t[2][-1] != "9" else "7")}),
        "no_label": Faults(no_label=[t[6]]),
        "no_ferrule_closeup": Faults(no_ferrule=[spec.wires[1][3]]),
        "wrong_colour": Faults(wrong_colour={spec.wires[0][0]: "yellow" if spec.wires[0][2] != "yellow" else "red"}),
    }


def main(out: Path, n: int = 2):
    out.mkdir(parents=True, exist_ok=True)
    for seed in range(n):
        spec = make_spec(seed)
        for name, f in variants(spec).items():
            d = out / f"cab{seed}_{name}"
            d.mkdir(exist_ok=True)
            for role, (fn, data) in files_for(spec, f).items():
                (d / fn).write_bytes(data)
            (d / "faults.json").write_text(json.dumps(f.__dict__, default=list, indent=1))
    print(f"wrote {n * 6} faulty variants to {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "data/planted"), int(sys.argv[2]) if len(sys.argv) > 2 else 2)
