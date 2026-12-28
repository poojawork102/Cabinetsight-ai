# Running CabinetSight

## Docker Compose (nginx, API, PostgreSQL)
```bash
cp .env.example .env                      # set POSTGRES_PASSWORD
docker compose up --build                 # http://localhost:8080, this computer only
```
There is no login, so the port is bound to this computer. To let others on a trusted network connect, set `CABINETSIGHT_BIND=0.0.0.0` in `.env`.
The image is CPU-only, runs as a non-root user and has the OCR weights baked in, so the running container needs no internet.
One inspection peaks at about 2 GB of memory: give Docker 4 GB.

## Day to day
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

## Without Docker
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt          # first OCR run downloads EasyOCR weights once (~100 MB); offline afterwards
sudo apt-get install tesseract-ocr        # optional OCR fallback
npm --prefix frontend ci && npm --prefix frontend run build   # builds the React + TypeScript UI
python run.py                             # http://127.0.0.1:8000
# UI development with hot reload: python run.py  +  npm --prefix frontend run dev  (http://localhost:5173)
```

## Capture guide
Square-on, panel filling the frame, even light, no glare on labels. Add a close-up per terminal block to check ferrules; name the file after the block (`X3_closeup.jpg`).
