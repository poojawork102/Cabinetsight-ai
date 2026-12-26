# CabinetSight — precision-first control-cabinet QC (Project EAGLE EYE)

CabinetSight checks a photo of a wired control cabinet against its engineering documents (GA drawing, label list, wire list)
and returns one verdict per item: **PASS**, **FAIL** (always with evidence) or **UNREADABLE** (with a recapture instruction).
Design rule from the PRD: *never a false FAIL* — when unsure, it abstains and says why.

## Quick start (no Docker)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt          # first OCR run downloads EasyOCR weights once (~100 MB); offline afterwards
sudo apt-get install tesseract-ocr        # optional OCR fallback
npm --prefix frontend ci && npm --prefix frontend run build   # builds the React + TypeScript UI
python run.py                             # http://127.0.0.1:8000
# UI development with hot reload: python run.py  +  npm --prefix frontend run dev  (http://localhost:5173)
```
Click **Try a sample cabinet**: it has three planted faults (a missing device, two swapped breakers, a wrong label). Then use **Re-check with new photo** with `assets/test-inputs/set0/set0_photo_repaired.jpg` to see all three close. You can also use the other bundled sets, or upload your own photo (+ GA PDF, label/wire lists).

## Docker

```bash
cp .env.example .env && $EDITOR .env      # set POSTGRES_PASSWORD
docker compose up --build                 # http://localhost:8080  (nginx → api → postgres), this computer only
```
There is no login, so the port is bound to this computer. To let others on a trusted network connect, set `CABINETSIGHT_BIND=0.0.0.0` in `.env`.
The image builds the UI in a Node stage, is CPU-only, runs as a non-root user and has the OCR weights baked in, so the running container needs no internet.

### Running it day to day
| Task | Command |
|---|---|
| Use a published image instead of building | set `CABINETSIGHT_IMAGE=pooja102/cabinetsight` and `CABINETSIGHT_TAG=1.0.1` in `.env`, then `docker compose pull api` and `docker compose up -d --no-build` |
| Go back to an earlier version | set the older `CABINETSIGHT_TAG`, then `docker compose up -d --no-build --wait`. Runs are kept: the database layout has not changed between versions |
| Back up (photos, reports, history) | `docker compose run --rm backup` writes `backups/cabinetsight-<time>.tar.gz` and keeps the newest 7 |
| Restore | `docker compose run --rm backup restore <file name>`. The current state is saved first as `before-restore-…` |
| Response times (p50/p95/p99) | `docker compose logs --no-log-prefix api \| docker compose exec -T api python -m backend.latency`. `OVER` marks endpoints above the PRD budget |
| Read the logs | `docker compose logs api`: one JSON object per line; `request_id` matches the reference shown in an error message |

To back up automatically, run the backup command daily from Windows Task Scheduler or cron, in the project folder. You can lose at most the runs since the last backup.
Backups are **not encrypted** and hold cabinet photos: copy them to another drive you trust.

## What is implemented

| PRD area | Status |
|---|---|
| Verdicts PASS / FAIL / UNREADABLE / CLOSED / NOT_AUTOMATED with reason codes, evidence snippet, bbox, confidence, recapture action | ✅ |
| GA PDF parsing (PyMuPDF vector boxes + text, rails, expected order); raster-OCR fallback | ✅ (fallback is low-confidence by design) |
| Label / wire list parsing with automatic column mapping (xlsx, csv) | ✅ |
| Hungarian matching, rail-slot attribution, swap / order detection, extra-device detection | ✅ |
| Checks as YAML-registered plug-ins; a crashing plug-in yields UNREADABLE `CHECK_ERROR`, others still run | ✅ `backend/checks.yaml` |
| Checks: GA presence + order, labels, ferrules (close-ups), device layout vs drawing | ✅ |
| Wire colour (CIELAB + gray-world) | ⚠️ implemented, **disabled by default** (experimental) |
| Re-check as child run (FAIL→CLOSED with before/after), immutable run history | ✅ |
| Excel (optionally into the organiser template) + PDF report with tool declaration | ✅ |
| REST API `/api/runs`, `/runs/{id}`, `/recheck`, `report.xlsx|pdf`, `evidence/…`, `/checks`, `/health` | ✅ |
| Column-mapping confirmation + reuse (FR-15), offline replay demo (FR-82), energy/time per run via CodeCarbon (NFR-13), OpenAPI-generated TS types (NFR-15) | ✅ |
| Conservative / balanced profiles; upload validation; CSP + security headers; fully offline UI | ✅ |
| Eval harness with fault planting and a zero-false-alarm gate | ✅ `python -m eval.run_eval --quick` |
| Docker Compose, nginx, CI (pytest, precision gate, gitleaks, pip-audit, Trivy, SBOM) | ✅ |
| React + TypeScript + Vite front end (light, minimal, animated) | ✅ `frontend/` |
| YOLO device detector | ❌ not used at inference; devices are found by classical CV + OCR. `requirements-train.txt` is kept for future training only |

### Measured on generated cabinets
Full run, 192 cabinets in two drawing styles (plain and realistic), including tilt, perspective, blur, noise, glare, shadow and planted faults:

| | Plain | Realistic |
|---|---|---|
| False alarms | **0** | **0** |
| Planted faults caught | 24 of 24 | 23 of 24 |

Reproduce with `python -m eval.run_eval` and `python -m eval.run_eval --real` (about 15 minutes each).
**These cabinets are generated by this repository.** No accuracy has been measured on real cabinets yet, so expect real results to be lower.

How a missing device is proven: the drawing is fitted onto the photo using the devices that were read by name; the place of every other device is then
inspected. Only a place that looks like bare back plate counts as "missing". If the photo does not follow the drawing's layout, devices are counted instead
("at least 2 of these 3 are missing"). A drawing that does not belong to the cabinet never produces a "missing" verdict.

### Real-photo validation
Synthetic runs now include phone-style degradation (perspective, sensor noise, JPEG artefacts, shadows, colour cast): still 0 false alarms.
To score your own cabinets: `python -m eval.real_eval <folder>` (layout in the script header). Exit code 1 on any false alarm.

Full requirement-by-requirement status (with the honest gaps): [`docs/PRD_TRACEABILITY.md`](docs/PRD_TRACEABILITY.md).

## Pipeline (`.github/workflows/ci.yml`)
`frontend` (typecheck, build, `npm audit`, JS SBOM) → `backend` (ruff, pytest, UI-vs-OpenAPI contract, zero-false-alarm gates on plain and realistic synthetic cabinets)
and `security` (gitleaks, pip-audit, Python SBOM, Trivy) → `docker` (build image, start it, start it again on a network with no internet, run the browser E2E, Trivy image scan).
Any high-severity finding or false alarm blocks the build.

## Capture guide
Square-on, panel filling the frame, even light, no glare on labels. Add a close-up per terminal block to check ferrules; name the file after the block (`X3_closeup.jpg`).

## Tool & model declaration
Classical computer vision (OpenCV), EasyOCR (primary) / Tesseract (fallback), PyMuPDF, SciPy Hungarian matching. No generative model is used.
Every report lists inputs (SHA-256), thresholds, plug-in versions and a config hash.

## Development
```bash
pip install -r requirements-dev.txt
python -m pytest tests -q
python -m eval.run_eval --quick           # exits non-zero on any false alarm
```
Secrets: none are stored in the repo; `.env` is git-ignored.
