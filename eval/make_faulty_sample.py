"""The cabinet behind "Try a sample cabinet": three planted faults, plus a photo of the repaired cabinet for the re-check demo.

    python -m eval.make_faulty_sample        # writes assets/test-inputs/set0/"""
from __future__ import annotations

from pathlib import Path

from .synth import Faults, files_for, make_spec

OUT = Path(__file__).resolve().parents[1] / "assets" / "test-inputs" / "set0"
SEED = 6


def main() -> None:
    spec = make_spec(SEED)
    spec.name = "Line 3 cabinet"
    (a, b), wrong, gone = (spec.rails[0][1], spec.rails[0][2]), spec.rails[1][0], spec.rails[1][2]
    faults = Faults(real=True, swap=[(a, b)], wrong_label={wrong: wrong[:-1] + ("9" if wrong[-1] != "9" else "4")}, remove=[gone])
    OUT.mkdir(parents=True, exist_ok=True)
    for role, (_, data) in files_for(spec, faults).items():
        ext = {"photo": "photo.jpg", "ga": "ga_drawing.pdf", "wire_list": "wire_list.xlsx", "label_list": "label_list.xlsx"}[role]
        (OUT / f"set0_{ext}").write_bytes(data)
    (OUT / "set0_photo_repaired.jpg").write_bytes(files_for(spec, Faults(real=True))["photo"][1])
    print(f"swapped {a} and {b}, {wrong} mislabelled, {gone} missing -> {OUT}")


if __name__ == "__main__":
    main()
