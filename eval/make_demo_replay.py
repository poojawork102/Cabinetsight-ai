"""Record a bundled sample run as static assets for the UI's offline replay demo (FR-82).

    python -m eval.make_demo_replay        # writes frontend/public/demo/{run.json,photo.jpg,evidence/*.png}
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "frontend" / "public" / "demo"


def main() -> None:
    os.environ.setdefault("CABINETSIGHT_DATA", tempfile.mkdtemp(prefix="cs-demo-"))
    from backend.engine import runs as R
    d = ROOT / "assets" / "test-inputs" / "set1"
    files = {"photo": ("set1_photo.jpg", (d / "set1_photo.jpg").read_bytes()),
             "ga": ("set1_ga_drawing.pdf", (d / "set1_ga_drawing.pdf").read_bytes()),
             "wire_list": ("set1_wire_list.xlsx", (d / "set1_wire_list.xlsx").read_bytes()),
             "label_list": ("set1_label_list.xlsx", (d / "set1_label_list.xlsx").read_bytes())}
    run = R.create_run(files, [], "Demo replay (recorded sample cabinet)", None, "conservative", None, persist=True)
    src = R.run_dir(run["run_id"])
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "evidence").mkdir(parents=True)
    shutil.copy(src / "photo.jpg", OUT / "photo.jpg")
    for f in (src / "evidence").glob("*.png"):
        shutil.copy(f, OUT / "evidence" / f.name)
    run["run_id"] = "DEMO-REPLAY"
    run["photo_url"] = "/demo/photo.jpg"
    run["inputs"] = [{**i, "filename": i["filename"]} for i in run["inputs"]]
    (OUT / "run.json").write_text(json.dumps(run, indent=1), encoding="utf-8")
    print(f"wrote demo replay to {OUT} ({len(list((OUT / 'evidence').glob('*.png')))} evidence images)")


if __name__ == "__main__":
    main()
