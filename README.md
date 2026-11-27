# VigilantAI — Regulatory Intelligence & Governance

**VigilantAI** is a local-first, human-in-the-loop regulatory compliance and governance platform built with **FastAPI**, **Next.js 14 (TypeScript / Tailwind CSS)**, **Google Gemini**, **Sentence Transformers (`BAAI/bge-small-en-v1.5`)**, **ChromaDB**, and **SQLite**.

It automates the end-to-end compliance lifecycle — from live regulatory monitoring and circular ingestion to obligation extraction, verbatim citation verification, internal policy mapping, gap analysis, corrective action & policy amendment drafting, officer approvals, remediation tracking, and employee policy Q&A — while keeping compliance officers in full control of every approval.

---

## Key Capabilities

- **3-Persona Role-Based Access (`/login`):**
  - **Chief Compliance Officer (CCO):** Full read/write + final approval authority.
  - **Risk Owner:** Read/write remediation execution and action drafting (cannot approve).
  - **Internal Auditor:** Strict read-only assurance across all pages (write endpoints enforce `403 Forbidden`).
- **Regulatory Document Ingestion & Live Monitor (`/documents`):**
  - Upload PDF circulars, bulk-ingest from `regulatory_documents/<Authority>/`, or poll **Live RBI & SEBI Notification Feeds** with 1-click **Fetch & Ingest**.
- **Obligation Extraction & Citation Verification (`/obligations`):**
  - Structured Gemini extraction with verbatim fuzzy/exact matching against source PDFs (`Exact Match`, `Probable Match`, `Unverified`).
- **Internal Policies, Controls & References (`/policy-mapping`):**
  - Semantic retrieval and LLM coverage mapping across internal policy PDFs plus structured `06_Control_Register.csv`, `07_Organization_Profile.csv`, and `08_Department_and_Owner_Role_Reference.csv`.
- **Gap Analysis & Action Plans (`/gap-analysis`, `/action-plans`):**
  - Automated severity/priority scoring, draft corrective action plans, and draft policy amendment wording for human review.
- **Employee Policy Q&A Assistant (`/policy-qa`):**
  - Grounded Q&A over indexed internal policies and controls with section/page citations, `AI Grounded` synthesis, and automatic deterministic `Extractive Policy Match` fallback when LLM quota is unavailable.
- **Deterministic Confidence Scores & Exports:**
  - Every generated obligation, mapping, gap finding, action plan, policy amendment, and Q&A answer displays a deterministic confidence badge (`≥ 85%` green, `60–84%` amber, `< 60%` red) derived from verification/similarity metrics, plus **CSV & JSON exports** on all analysis tables.
- **Review, Remediation & Audit Trail (`/review`, `/remediation`, `/traceability`):**
  - Full officer approval queue, due-date/evidence/blocker tracking, and end-to-end traceability from regulatory clause to closed remediation.

---

## Technology Stack

| Layer | Technology |
|---|---|
| Backend API | Python 3.10+, FastAPI, Uvicorn, Pydantic |
| Frontend UI | Next.js 14 (App Router), React, TypeScript, Tailwind CSS |
| LLM Provider | Google Gemini API (`google-genai`) with automatic `GEMINI_API_KEY_FALLBACK` failover on `429` |
| Embeddings & Vector Store | `sentence-transformers` (`BAAI/bge-small-en-v1.5`), ChromaDB |
| Relational Database | SQLite (with versioned SQL migrations) |
| PDF & Text Matching | PyMuPDF (`fitz`), RapidFuzz (`utils/fuzzy_compat.py` fallback) |
| Testing | `pytest`, `tsc --noEmit` |

---

## Project Structure

```text
Compliance-Copilot/
├── api/                         # FastAPI application (api/main.py)
├── frontend/                    # Next.js 14 App Router UI
│   └── src/
│       ├── app/                 # /login, /, /documents, /obligations, /policy-mapping,
│       │                        # /gap-analysis, /action-plans, /review, /remediation,
│       │                        # /traceability, /policy-qa
│       ├── components/          # AppShell, ConfidenceBadge, ExportButtons, StatusBadge
│       └── lib/                 # api.ts, persona.tsx
├── core/                        # Domain pipelines & services (ingestion, extraction,
│                                # mapping, gap analysis, actions, policy_qa,
│                                # regulator_monitor, compliance_references, llm)
├── ai/                          # Embeddings, prompt templates, response parsing
├── database/                    # SQLite connection, migrations, schemas, repositories
├── config/                      # Centralized settings & .env configuration
├── utils/                       # Logging, validation, fuzzy matching, exceptions
├── compliance_documents/        # Internal policies, Control Register, Org Profile, Dept Ref
├── regulatory_documents/        # Regulatory PDFs organized by authority (RBI, SEBI, Other)
├── tests/                       # pytest unit & pipeline test suite
├── .env.example
└── requirements.txt
```

---

## Setup & Running Locally

### 1. Environment Configuration

Copy `.env.example` to `.env` and configure your Gemini API credentials:

```env
GEMINI_API_KEY=your_primary_gemini_api_key
# Optional secondary key from a separate Google Cloud project for automatic 429 failover:
GEMINI_API_KEY_FALLBACK=
GEMINI_MODEL=gemini-3.5-flash-lite
```

### 2. Backend (FastAPI — Port `8000`)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn api.main:app --host 0.0.0.0 --port 8000
```

### 3. Frontend (Next.js — Port `3000`)

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000` in your browser and select a persona on `/login`.

---

## Verification

```powershell
# Backend unit & pipeline tests (excluding 2 legacy Streamlit AppTest files)
python -m pytest --ignore=tests/test_review_workflow.py --ignore=tests/test_remediation_pipeline.py -q

# Frontend TypeScript check
cd frontend
npx tsc --noEmit
```
