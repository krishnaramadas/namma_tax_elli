# Nanna Tax Elli? 🏙️ — Where Does Bengaluru's Money Go? (Version 2)

> **Version 2.0** — Real-Data Hardening, Verification & UI Redesign  
> *Built as the production-ready evolution of the Version 1.0 hackathon prototype originally generated with **IBM Bob**.*

A civic transparency chat agent that helps Bengaluru citizens inspect how their tax money is allocated and spent — across all five Greater Bengaluru Authority (GBA) 2026-27 corporations and real BBMP/GBA ward-level work orders — with strict numeric grounding and human-in-the-loop provenance.

---

## Why Version 2? (From IBM Bob Prototype to Real Data)

**Version 1.0** was rapidly prototyped with **IBM Bob** for a hackathon (see [docs/BOB_USAGE.md](docs/BOB_USAGE.md)). While it proved the conversational UI and ingestion workflow, an audit before public release uncovered key limitations in v1:

| Area | Version 1.0 (IBM Bob Prototype) Limitation | Version 2.0 Fix |
|---|---|---|
| **Ward Works Data** | Fell back to `works_sample.csv` (40 fake rows) and later an AI-generated 235-row file | Quarantined all fake/AI data in `archive/ai_generated_DO_NOT_USE/`; loader reads **only** `data/published/` (17,233 real OpenCity BBMP work orders across FY 2024-25 & 2025-26) |
| **GBA 2026-27 Budget** | Missing **Bengaluru Central** (`BCCC`); East revenue split hardcoded in `tools.py` | All **5 GBA corporations** (`₹20,216.43 Cr` total, including Central `₹3,426.56 Cr`) loaded from official 2026-27 books; East revenue verified against BECC PDF Pages 4–5, 7–23 and served from `data/published/revenue.csv` |
| **Ward Regimes** | Mixed or unlabelled ward boundaries | Explicit `ward_regime` tracking (`BBMP-198`, `BBMP-225`, `BBMP-243`, `GBA-COMMON`) — never silently merged, old BBMP boundaries labelled |
| **LLM & Grounding** | watsonx.ai loop with no numeric verification; LLM could invent figures or answer off-topic queries | OpenAI (`gpt-4o-mini`) native function-calling + **code-level post-check**: every number/₹ figure is verified against that turn's tool outputs (regenerates once on mismatch, then falls back to deterministic tool templates) + polite off-topic refusal |
| **Admin Security** | `/ingest` and `/review` were open without authentication | HTTP Basic Auth (`ADMIN_USER` / `ADMIN_PASSWORD`, fail-closed if unset) on `/ingest*` and `/review*`, plus public read-only `GET /provenance` |
| **OpenCity Fetch** | Blocked with HTTP 403; no retry/backoff | Browser-like `User-Agent` + exponential backoff on `403/429/5xx` + clear browser-upload fallback instructions |
| **Testing** | Zero automated tests | `pytest` suite (`13` tests) including independent `csv.DictReader` reconciliation against OpenCity's published FY 2024-25 total (`₹7,528 Cr`) and 5-corp GBA totals |
| **UI & Hosting** | Basic prototype UI; local-only `.env` wasn't auto-loaded (`load_dotenv()` missing) | Gen-Z dark/light bento UI (`static/index.html`), red `DEMO MODE` banner when `MOCK_MODE=true`, `load_dotenv()`, and free-tier `Dockerfile` / `render.yaml` / `start.sh` |

---

## Architecture

```
Browser (static/index.html)
  │  Gen-Z Bento UI (Vanilla JS + Chart.js + Dark/Light toggle)
  ▼
FastAPI (main.py)
  │  POST /chat  →  run_agent(message, ward)
  ▼
Agent Loop (agent.py)
  ├─ MOCK_MODE=false → OpenAI GPT (gpt-4o-mini) native function-calling
  │                    + code-level number post-check & off-topic refusal
  └─ MOCK_MODE=true  → Rule-based router (tests/demo only; shows red DEMO MODE banner)
  ▼
Tools (tools.py)                   Published Data ONLY (data_loader.py)
  ├─ city_budget_overview()          data/published/city_budget.csv
  ├─ ward_summary(ward)              data/published/works.csv (regime-aware)
  ├─ list_works(ward, category)      data/published/revenue.csv
  ├─ contractor_lookup(name)
  ├─ flag_gaps(ward)
  └─ data_freshness()                reads .provenance.json + audit_log.jsonl
```

---

## Quick Start (Local)

### 1. Install dependencies
```bash
pip install -r requirements.txt
```

### 2. Configure `.env`
Copy `.env.example` to `.env` and fill in your credentials:
```bash
cp .env.example .env
```
Required keys:
- `OPENAI_API_KEY` — OpenAI API key
- `OPENAI_MODEL` — e.g. `gpt-4o-mini`
- `MOCK_MODE` — `false` for live OpenAI mode (`true` shows a red `DEMO MODE – not real data` banner)
- `ADMIN_USER` / `ADMIN_PASSWORD` — HTTP Basic Auth for `/ingest` and `/review`

### 3. Publish verified data
```bash
python -m ingest.publish_local_real_data
```
*(Or upload CSVs/PDFs interactively via **`http://localhost:8000/ingest`** and approve at **`http://localhost:8000/review`**.)*

### 4. Start the server
```bash
uvicorn main:app --reload --port 8000
```
Open **http://localhost:8000** in your browser.

---

## Running Tests & Reconciliation

```bash
python -m pytest tests/ -v -s
```
Includes:
- Published-only `data_loader` tests & ward-regime separation tests
- All 6 tool unit tests
- Guardrail tests (number post-check, OpenAI fallback, OpenCity `403/429` exponential backoff, Basic Auth)
- Independent `csv.DictReader` reconciliation against OpenCity's FY 2024-25 total (`₹7,528.13 Cr` gross vs `₹7,528.00 Cr` published) and all 5 GBA 2026-27 corporation budgets (`₹20,216.43 Cr`)

---

## Deploy for Free (Render / Docker)

- **Render (`render.yaml`)**: Connect `krishnaramadas/namma_tax_elli` (`main`) as a Blueprint/Web Service on the free plan, set `OPENAI_API_KEY` and `ADMIN_PASSWORD`, and deploy.
- **Docker (`Dockerfile` + `start.sh`)**: Auto-publishes `budget/` into `data/published/` on boot if empty, then starts `uvicorn` on `0.0.0.0:$PORT`.

---

## Project Structure

```
nanna-tax-elli/
├── main.py                  FastAPI app, /chat, /wards, /health, /provenance
├── agent.py                 OpenAI function-calling loop + number post-check
├── tools.py                 6 grounded civic-data tools + OpenAI schemas
├── data_loader.py           Published-only loader + ward regime helpers
├── ingest_api.py            HTTP Basic Auth protected /ingest & /review endpoints
├── connectors/
│   ├── opencity.py          CKAN API client (User-Agent + 403/429 backoff)
│   ├── budget_pdf.py        pdfplumber table extractor for GBA budget PDFs
│   └── manual_upload.py     Manual CSV/XLSX/PDF upload handler
├── ingest/
│   ├── normalize.py         Column mapping, unit conversion, row warnings
│   ├── staging.py           UUID batch staging + JSONL index
│   ├── publish.py           Approve, provenance JSON, audit log, rollback
│   └── publish_local_real_data.py  Batch publisher for budget/ folder
├── static/
│   ├── index.html           Gen-Z bento chat UI (Chart.js + marked.js)
│   ├── ingest.html          Admin data ingestion UI
│   └── review.html          Human-in-the-loop review UI
├── tests/                   Pytest suite + independent reconciliation
├── budget/                  Public OpenCity CSVs & GBA 2026-27 budget books
├── data/
│   └── city_budget.csv      GBA 2026-27 5-corporation allocations
├── docs/                    Version 1 (IBM Bob) hackathon docs & deck
├── archive/                 Quarantined v1 AI-generated/sample data (unused)
├── Dockerfile / start.sh / render.yaml
├── .env.example
└── requirements.txt
```
