# CabinetSight

**Computer vision that inspects electrical control cabinets, and proves every fault it reports.**

Give it a cabinet photo and the engineering documents. It finds missing, swapped and mislabelled devices, shows where each one is, and closes the fault once a new photo confirms the repair.

[![CI](https://github.com/poojawork102/Cabinetsight-ai/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/poojawork102/Cabinetsight-ai/actions/workflows/ci.yml)
[![Docker](https://img.shields.io/docker/v/pooja102/cabinetsight?sort=semver&label=Docker%20Hub)](https://hub.docker.com/r/pooja102/cabinetsight)

[![A cabinet is scanned, three faults are found, and all three close after the repair](docs/images/demo.gif)](https://youtu.be/-tPAl0qW9so)

**[▶ Watch the 90-second demo](https://youtu.be/-tPAl0qW9so)** <sub>· real app, generated sample cabinet</sub>

## Try it

```bash
docker run -p 127.0.0.1:8080:8000 pooja102/cabinetsight:1.0.1
```
Open http://localhost:8080 and click **Try a sample cabinet**. It runs on the CPU and needs no internet once downloaded.

## How it works

```mermaid
flowchart LR
  A[Cabinet photo] --> B[Rectify<br/>and tile]
  B --> C[Neural OCR<br/>CRAFT + CRNN]
  B --> D[Device detection<br/>OpenCV]
  G[GA drawing<br/>label and wire lists] --> P[Vector PDF and<br/>Excel parsing]
  C --> M[Match<br/>Hungarian + RANSAC]
  D --> M
  P --> M
  M --> V{Evidence<br/>gate}
  V --> R[PASS / FAIL / UNREADABLE<br/>with proof]
```

| Problem | Technique |
|---|---|
| Read small labels in large photos | EasyOCR (CRAFT detector, CRNN recogniser) on overlapping tiles, then a second pass with CLAHE and upscaling on weak reads |
| Decide which device is which | Globally optimal **Hungarian assignment** on text similarity |
| Prove a device is missing | **RANSAC** fits the drawing onto the photo through the devices already identified, then checks each empty position for bare back plate |
| Detect swapped devices | **Longest increasing subsequence** over the expected rail order |
| Tell a misread from a wrong label | Look-alike model (`O/Q`, `8/B`, `5/S`) plus confidence thresholds |
| Verify a repair | ORB / AKAZE / SIFT registration aligns the new photo with the old one |

## It would rather say "unreadable" than be wrong

In quality control, one false alarm costs trust. So a FAIL needs a location in the photo, and blur, glare or a mismatched drawing lead to UNREADABLE with advice on what to photograph again. Neural networks read the labels; explicit, testable rules make the decision. No generative model is involved, so every verdict can be reproduced and explained.

## Results

| 192 generated cabinets | Plain style | Realistic style |
|---|---|---|
| False alarms | **0** | **0** |
| Planted faults caught | **24 / 24** | **23 / 24** |

The set includes tilt, perspective, blur, noise, glare and shadow. These cabinets come from this repository's own generator and were also used for tuning. **Accuracy on real cabinets has not been measured yet.**

## Engineering

- **Stack:** Python, FastAPI, PyTorch (EasyOCR), OpenCV, SciPy, PostgreSQL, React, TypeScript, Docker, nginx
- **A false alarm fails the build:** CI re-runs a quick version of the evaluation on every change
- **Tested end to end:** about 130 automated tests, browser tests against the real container, and an offline run with the network removed
- **Security:** secret scanning, dependency audits, SBOMs and Trivy image scans in CI
- **Traceable reports:** PDF and Excel, with input hashes, thresholds and check versions
- **Extensible:** a new check is one Python file and one line in [`checks.yaml`](backend/checks.yaml)

```bash
pip install -r requirements-dev.txt
python -m pytest tests -q
python -m eval.run_eval --quick           # exits non-zero on any false alarm
```

## More

[Install and operate](docs/OPERATIONS.md) · [Requirements and known gaps](docs/PRD_TRACEABILITY.md) · [Sample documents](assets/test-inputs)

Built by team **null set** for the Emerson "Project EAGLE EYE" problem statement.
