# RefEval — Reference Evaluation System

Automated extraction and quality evaluation of bibliographic references from PDF documents.

## What it does

- Extracts references from PDF files using GROBID
- Validates them against Crossref and OpenAlex databases
- Scores each reference (0–100, grade A–F) based on completeness, recency, verification, and source reputation
- Enriches results with SCImago Journal Rank quartiles (Q1–Q4)

## Requirements

- Docker Engine 24.0+ and Docker Compose 2.20+
- 4 GB RAM minimum
- 2 GB free disk space
- NVIDIA GPU (optional, speeds up extraction)


## Getting started

```bash
git clone https://git.kpi.fei.tuke.sk/kpi-zp/2026/bp.illia.ponomarenko/workspace/referenceeval.git
cd referenceeval
docker compose up
```

First run downloads the GROBID image (~1.5 GB) and builds the backend and frontend — allow 5–15 minutes.

The app is ready when you see:
```
grobid        | Grobid server is ready
reference-api | Grobid is running
```

Then open **http://localhost:5173** in your browser.

## Usage

1. Upload a PDF file (max 50 MB)
2. Enable **Validate references online** and enter your email (used only for Crossref API priority access, never stored)
3. Click **Submit** and watch the progress through three stages: *Extracting → Validating → Scoring*
4. View results or download the JSON report

## Configuration

Key environment variables (set in `compose.yaml` or `backend/.env` / `frontend/.env`):

| Variable | Default | Description |
|---|---|---|
| `MAX_FILE_SIZE_MB` | `50` | Max upload size |
| `MAX_JOBS` | `200` | Max active jobs in memory |
| `JOB_TTL_SECONDS` | `3600` | Result retention time |
| `EMAIL` | — | Email for Crossref polite pool |
| `VITE_API_URL` | `http://localhost:8000` | Backend URL for the client |

## Setup

1. Copy the example env file:
   cp .env.example .env

2. Edit `.env` and fill in your credentials:
   - OPENALEX_API_KEY: get free key at https://openalex.org/settings/api
   - EMAIL: your email for Crossref polite pool

## GPU support (optional)

Install [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/) on Linux. Without a GPU, remove the `deploy.resources` block from `compose.yaml` before first run.

## Useful commands

```bash
# Stop (data preserved)
docker compose down

# Stop and remove volumes
docker compose down -v

# Rebuild after code changes
docker compose up --build
```

## Scoring

| Grade | Score |
|---|---|
| A | ≥ 90 |
| B | 78–89 |
| C | 65–77 |
| D | 50–64 |
| F | < 50 |

Score components: Source quality 35% · External verification 30% · Metadata completeness 25% · Recency 10%

## Troubleshooting

| Problem | Solution |
|---|---|
| `Grobid service is not running` | GROBID is still starting (JVM takes ~60s). Check `http://localhost:8070/api/isalive` |
| Processing is slow | No GPU detected. Set up NVIDIA Container Toolkit for acceleration |
| Low validation rate | Check your internet connection and email address |
| File rejected | Only valid PDF files are accepted |
| Blank page in browser | Run `docker compose up --build` to rebuild the frontend |

> **Note:** Edits made in the UI are stored only in browser session storage and are lost on tab close. Download the JSON report before leaving.