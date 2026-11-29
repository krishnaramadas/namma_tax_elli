# Nanna Tax Elli? 🏙️ — Where Does Bengaluru's Money Go? (Version 2)

> **Public Civic Transparency Web App (Version 2.0)**  
> *Hosted web application — no downloads or local setup required for citizens. Just open the app and ask.*  
> *(Version 2.0 is a ground-up real-data hardening & redesign of the Version 1.0 hackathon prototype originally built with **IBM Bob**.)*

**Nanna Tax Elli?** lets Bengaluru citizens inspect how public money is allocated and spent — across all five **Greater Bengaluru Authority (GBA) 2026-27 corporations** and **17,233 real BBMP/GBA ward-level work orders** — with live charts, source citations, and strict numeric grounding.

> 🌐 **Live Web App:** `https://nanna-tax-elli.onrender.com` *(update with your deployed Render URL once live)*

---

## What You Can Ask

- **City & Corporation Budgets:** *"How is Bengaluru's ₹20,216 Cr budget split?"*
- **Ward Spending:** *"Roads spending in Jakkur"* or *"Sanctioned vs paid in Hebbal"*
- **Work Orders:** *"Show drain works in Yelahanka"*
- **Contractors:** *"Who are the top contractors?"* or *"Works by [contractor name]"*
- **Spending Gaps:** *"Which works in Jakkur need review?"* *(flags >30% payment deviation or zero-payment sanctioned works — always labelled **"worth reviewing"**, never allegations)*
- **Data Freshness & Provenance:** *"Which data sources are loaded and verified?"*

Every answer displays the **🔧 Agent steps** used to query the data, a matching chart, and verified source provenance.

---

## Why Version 2? (From IBM Bob Prototype to Public Web App)

**Version 1.0** was rapidly prototyped with **IBM Bob** for a hackathon ([docs/BOB_USAGE.md](docs/BOB_USAGE.md)). Before opening it to the public as a hosted web app, an audit identified critical limitations in v1 that **Version 2.0** resolves:

| Area | Version 1.0 (IBM Bob Prototype) Limitation | Version 2.0 (Hosted Web App) |
|---|---|---|
| **Delivery** | Local hackathon repo you had to download and run on your own machine | **Hosted web application** — citizens access it directly in the browser; admin ingestion is locked behind auth |
| **Ward Works Data** | Fell back to `works_sample.csv` (40 fake rows) and later an AI-generated 235-row file | Quarantined all fake/AI data in `archive/ai_generated_DO_NOT_USE/`; serves **only** verified `data/published/` (**17,233** real OpenCity BBMP work orders across FY 2024-25 & 2025-26) |
| **GBA 2026-27 Budget** | Missing **Bengaluru Central** (`BCCC`); East revenue split hardcoded in code | All **5 GBA corporations** (`₹20,216.43 Cr` total, including Central `₹3,426.56 Cr`) from official 2026-27 books; East revenue verified against BECC PDF Pages 4–5, 7–23 |
| **Ward Regimes** | Mixed or unlabelled ward boundaries | Explicit `ward_regime` tracking (`BBMP-198`, `BBMP-225`, `BBMP-243`, `GBA-COMMON`) — never silently merged; old BBMP boundaries labelled |
| **LLM & Grounding** | watsonx.ai loop with no numeric verification; LLM could invent figures or answer off-topic queries | OpenAI (`gpt-4o-mini`) native function-calling + **code-level number post-check** (regenerates once on ungrounded numbers, then falls back to deterministic tool templates) + polite off-topic refusal |
| **Admin Security** | `/ingest` and `/review` had no authentication | HTTP Basic Auth (`ADMIN_USER` / `ADMIN_PASSWORD`) protects `/ingest` and `/review`; public users access `/` and `/provenance` only |
| **Verification** | Zero automated tests | `pytest` suite (`13` tests) with independent `csv.DictReader` reconciliation against OpenCity's FY 2024-25 total (`₹7,528.13 Cr` gross vs `₹7,528.00 Cr` published) and 5-corp GBA totals |
| **UI** | Basic prototype UI | Gen-Z dark/light bento UI (`static/index.html`) with live status pill and red `DEMO MODE` safeguard banner |

---

## Data Sources & Responsible Use

- **Ward Work Orders:** [OpenCity Bengaluru](https://data.opencity.in) (FY 2024-25 & FY 2025-26 across BBMP-198, BBMP-225, BBMP-243, and GBA-COMMON regimes)
- **Corporation Budgets:** Official GBA 2026-27 Budget Books (Bengaluru Central, East, North, South, West)
- **Official Verification Portals:** [Mahiti Kanaja](https://mahitikanaja.karnataka.gov.in) · [KPPP Karnataka](https://kppp.karnataka.gov.in)

> **Note on Responsible Use:** Flagged items indicate numerical gaps (>30% payment deviation or ₹0 paid on sanctioned work) that are **worth reviewing** through official channels — this app makes **no allegation** of corruption or fraud.

---

## Architecture

```
Public Browser (static/index.html)
  │  Gen-Z Bento UI (Vanilla JS + Chart.js + Dark/Light toggle)
  ▼
FastAPI Service (main.py)
  │  POST /chat  →  run_agent(message, ward)
  ▼
Grounded Agent Loop (agent.py)
  ├─ OpenAI GPT (gpt-4o-mini) native function-calling
  └─ Code-level number post-check + deterministic tool-template fallback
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

<details>
<summary><strong>For Operators & Developers: Cloud Hosting (Render / Docker) & Local Setup</strong></summary>

### 1. Environment Variables (`.env.example`)

Copy `.env.example` to `.env` (for local) or set these in your hosting dashboard (e.g. Render → **Environment**):

| Variable | Description | Example |
|---|---|---|
| `OPENAI_API_KEY` | API key for OpenAI, Groq, or Gemini | `gsk_...` or `sk-...` |
| `OPENAI_BASE_URL` | Optional base URL for free OpenAI-compatible providers | Leave blank for OpenAI |
| `OPENAI_MODEL` | Model name | `llama-3.3-70b-versatile` (Groq) / `gpt-4o-mini` (OpenAI) |
| `MOCK_MODE` | `false` for live LLM; `true` for offline rule-based demo (shows red `DEMO MODE` banner) | `false` |
| `ADMIN_USER` | Basic Auth username for `/ingest` and `/review` | `admin` |
| `ADMIN_PASSWORD` | Basic Auth password for `/ingest` and `/review` (fail-closed if unset) | `your-strong-password` |

**Free LLM Options (No Credit Card Required):**
- **Groq (Recommended):** Get a free key at [console.groq.com/keys](https://console.groq.com/keys) and set:
  - `OPENAI_BASE_URL=https://api.groq.com/openai/v1`
  - `OPENAI_MODEL=llama-3.3-70b-versatile`
- **Google Gemini:** Get a free key at [aistudio.google.com/apikey](https://aistudio.google.com/apikey) and set:
  - `OPENAI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/`
  - `OPENAI_MODEL=gemini-2.0-flash`

---

### 2. Cloud Deployment (Free Tier — Render / Docker)

- **Render Blueprint (`render.yaml`):** Connect `krishnaramadas/namma_tax_elli` (`main` or `master`), set the environment variables above in Render's **Environment** tab, and click **Save, rebuild, and deploy**.
- **Docker (`Dockerfile` + `start.sh`):** On container boot, `start.sh` automatically publishes `budget/` into `data/published/` if empty, then starts `uvicorn main:app --host 0.0.0.0 --port $PORT`.

---

### 3. Running Locally (Optional)

If you want to run your own local instance:

```bash
git clone https://github.com/krishnaramadas/namma_tax_elli.git
cd namma_tax_elli
pip install -r requirements.txt
cp .env.example .env          # fill in your API key & ADMIN_PASSWORD
python -m ingest.publish_local_real_data
uvicorn main:app --reload --port 8000
```

Open **http://localhost:8000** (citizen UI), **http://localhost:8000/ingest**, or **http://localhost:8000/review**.

---

### 4. Automated Verification (`tests/`)

```bash
python -m pytest tests/ -v -s
```
Runs unit, guardrail, Basic Auth, and independent `csv.DictReader` reconciliation tests (`13` tests).

</details>
