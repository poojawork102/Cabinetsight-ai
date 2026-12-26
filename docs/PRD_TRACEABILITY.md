# PRD v1.2 traceability

Status: ✅ implemented and verified · 🟡 implemented with a documented difference · ❌ not implemented.
"Test" names a test in `tests/test_prd_traceability.py` (or another test / the browser E2E `frontend/e2e/smoke.mjs`).
All numbers come from synthetic cabinets; nothing here has been validated on real Emerson photos yet.

## 8.1 Input and reference parsing
| ID | Status | Where / test |
|---|---|---|
| FR-01 run with unique ID | ✅ | `POST /api/runs` · `test_api` |
| FR-02 name, size, upload time, SHA-256 per input | ✅ | `test_FR02_*` |
| FR-03 reject missing/corrupt/oversize/unsupported, name the file | ✅ | `test_FR03_*`, `test_uploads` |
| FR-04 fill organiser template in place | ✅ | `test_FR04_*` |
| FR-05 close-ups tagged with block ID | ✅ | `test_FR05_*` (file name starts with the block id) |
| FR-10 GA text layer → tags, position, rail | ✅ | `test_parsers` |
| FR-11 expected order per rail | ✅ | `test_parsers` |
| FR-12 no text layer → raster OCR, parse confidence LOW | ✅ | `test_FR12_*` |
| FR-13 non-matching drawing text listed as UNPARSED | ✅ | `test_FR13_*` (run notes + `perception.ga_unparsed/ga_other_text`) |
| FR-14 auto-map columns | ✅ | `test_parsers` |
| FR-15 confirm weak mapping, save for reuse | ✅ | `test_FR14_FR15_*` + browser E2E |
| FR-16 every checklist row → plug-in or NOT_AUTOMATED | ✅ | `test_FR16_*` |

## 8.2 Perception, comparison, verdict
| ID | Status | Where / test |
|---|---|---|
| FR-20 detect PSUs, breakers, terminal blocks, controllers, earth bars, labels, ferrules | 🟡 | Classical CV (device boxes) + OCR + tag-type heuristics; **no trained YOLO detector** (none trained, no labelled data) |
| FR-21 bbox + confidence on every detection/OCR read | ✅ | `test_FR21_FR35_FR36_*` |
| FR-22 OCR + normalise against tag patterns | ✅ | `textutil.py` |
| FR-23 compare positions with the drawing | ✅ | `engine/layout.py`, `test_shortage` (positions of named devices; no pixel rectification) |
| FR-24 group into rails and order | ✅ | `assign.py`, `test_FR32_*` |
| FR-30 Hungarian matching | ✅ | `assign.py` (text distance + rail-slot attribution) |
| FR-31 Missing | ✅ | `test_shortage`, eval (never under blur, glare, a wrong drawing or an unexplained object) |
| FR-32 swapped pair named | ✅ | `test_FR32_*` |
| FR-33 wrong label | ✅ | eval |
| FR-34 UNREADABLE with reason + recapture, never FAIL | ✅ | `test_FR34_*`, `test_engine` |
| FR-35 exactly one verdict per item | ✅ | `test_FR21_FR35_FR36_*` |
| FR-36 FAIL stores expected, found, bbox, snippet, confidence | ✅ | same test |

## 8.3 Plug-ins, ferrules, wiring
| ID | Status | Where / test |
|---|---|---|
| FR-40 plug-ins from YAML registry | ✅ | `backend/checks.yaml` |
| FR-41 / NFR-06 new check = one file + one registry line | ✅ | `test_FR41_NFR06_*` (`cls` optional) |
| FR-42 plug-in versions recorded | ✅ | `test_FR42_*` |
| FR-43 crashing plug-in → UNREADABLE CHECK_ERROR, run completes | ✅ | `test_engine` |
| FR-50 ferrule OCR vs wire list | ✅ | `ferrule_check.py` |
| FR-51 "No ferrule" FAIL | 🟡 | Only with a sharp close-up of the block (otherwise UNREADABLE by design) |
| FR-52 unreadable ferrule → close-up request | ✅ | `ferrule_check.py` |
| FR-55 wire colour (CIELAB, white balance) | 🟡 | Implemented, **disabled by default** (experimental, priority "Could") |

## 8.4 Re-check, report, UI, evaluation
| ID | Status | Where / test |
|---|---|---|
| FR-60 child run linked to parent | ✅ | `test_FR61_FR62_FR73_*` |
| FR-61 re-run only open items | 🟡 | Whole photo is re-evaluated; PASS items are carried forward unchanged, FAIL/UNREADABLE re-decided |
| FR-62 CLOSED with before/after evidence | ✅ | same test |
| FR-63 immutable runs | ✅ | `test_api::test_runs_are_immutable_history` |
| FR-64 unregistrable new photo → full inspection, stated in report | ✅ | `test_FR64_*` |
| FR-70 Excel + PDF without manual editing | ✅ | `test_FR70_FR72_FR74_*` |
| FR-71 annotated photo numbers = row numbers | ✅ | `report/evidence.py` |
| FR-72 snippet + expected-vs-found per FAIL | ✅ | same test |
| FR-73 before-vs-after per re-checked item | ✅ | `test_FR61_FR62_FR73_*` |
| FR-74 tools, models, versions declared | ✅ | report appendix/Tools sheet (versions read from the installed packages), README |
| FR-80 upload→review→evidence→re-check→history→export in one flow | ✅ | browser E2E |
| FR-81 row selection highlights box, shows snippet + reason | ✅ | browser E2E |
| FR-82 offline replay demo, visibly labelled | ✅ | browser E2E (`DEMO DATA` banner; recorded by `eval/make_demo_replay.py`) |
| FR-83 checks listed from the registry | ✅ | `test_FR83_*`, E2E |
| FR-84 evidence boxes scale with the image | 🟡 | DOM overlay positioned in % of the image (exact at any size) instead of a Konva canvas |
| FR-90 fault-planting tool | ✅ | `eval/plant_faults.py`, `test_FR90_FR91_*` |
| FR-91 TP/FP/FN/UNREADABLE rate/runtime **per check** | ✅ | `python -m eval.run_eval` (per-check table + JSON) |

## 8.5 Non-functional
| ID | Status | Evidence |
|---|---|---|
| NFR-01 zero false FAILs on the golden set | ✅ (synthetic) | CI gate: `eval.run_eval --quick` and `--quick --real` exit non-zero on any false alarm |
| NFR-02 ≥80% planted faults caught | 🟡 | 75–100% on synthetic sets; abstains instead of guessing |
| NFR-03 split by cabinet | ✅ | No training; every case is a whole cabinet |
| NFR-04 UNREADABLE ≤20% on guide-compliant photos | ✅ (synthetic) | 9–11% on clean cabinets |
| NFR-05 ≤60 s full run, ≤20 s re-check, CPU only | 🟡 | Measured on 4 vCPU: 1.4 MP photo 6–12 s; **12 MP photo 23 s full, 20.5 s re-check** (re-check is right at the 20 s target because the new photo is fully re-read) |
| NFR-07 no data off the machine, no telemetry | ✅ | browser E2E asserts no off-origin requests; CodeCarbon runs in offline mode |
| NFR-08 every MUST feature offline | ✅ | Docker image bakes the OCR weights; CI starts the container on an internal (no-internet) network. A plain `pip` install downloads the OCR weights once on first run |
| NFR-09 one-command Docker Compose start | 🟡 | `docker compose up --build`; compose file validated, image built in CI; only Linux exercised here |
| NFR-10 deterministic | ✅ | `test_NFR10_*` |
| NFR-11 reason on every verdict | ✅ | `test_FR21_FR35_FR36_*` |
| NFR-12 reject executables / failed sniffing | ✅ | `test_uploads`, `test_NFR12_*` |
| NFR-13 energy + time per inspection (CodeCarbon) | ✅ | `test_NFR13_*`; stored on the run and printed in both reports |
| NFR-14 CI blocks on Trivy / gitleaks / pip-audit / npm audit; SBOM every build | ✅ | `.github/workflows/ci.yml` (one documented pip-audit ignore, see file) |
| NFR-15 TypeScript types generated from the OpenAPI schema | ✅ | `npm run gen:api`; CI type-checks the UI against the live schema |

## Stack differences from PRD section 10
| PRD | Here | Why |
|---|---|---|
| YOLO (ONNX) detector | none | no labelled cabinet data; AGPL licence note in the PRD |
| PaddleOCR primary, EasyOCR fallback | EasyOCR primary, Tesseract fallback, PaddleOCR optional | EasyOCR installs cleanly on CPU/Windows |
| SQLModel + PostgreSQL | SQLAlchemy 2 + PostgreSQL (SQLite for dev/tests) | same engine, fewer moving parts; Postgres path verified against PG 16 |
| Tailwind + Konva | hand-written CSS + DOM overlay, Framer Motion | no external font/CDN; boxes scale in % |
| Playwright E2E in CI | ✅ `frontend/e2e/smoke.mjs`, run against the container in CI | |
| Local LLM assist (optional) | not implemented | optional in the PRD; never decides a verdict |
