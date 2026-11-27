# AI Regulatory Change & Compliance Copilot

## 1. Project Overview

**AI Regulatory Change & Compliance Copilot** is a local-first, human-in-the-loop compliance automation application built with Python, Streamlit, Google Gemini (free tier), Sentence Transformers, ChromaDB, and SQLite.

It helps regulated organizations process incoming regulatory circulars, extract structured compliance obligations, verify citations against source PDFs, map obligations to internal policies, detect compliance gaps, prioritize remediation, and maintain a complete audit trail under compliance officer oversight.

---

## 2. Problem Statement

Regulated organizations receive frequent regulatory updates from authorities such as **RBI**, **SEBI**, and **IRDAI**, alongside statutory obligations under India's **Digital Personal Data Protection Act, 2023 (DPDP Act)**.

Manual compliance workflows are slow and error-prone:
- Parsing dense PDF circulars to isolate actionable obligations.
- Verifying exact regulatory citations without hallucination.
- Cross-referencing obligations against dispersed internal policies and controls.
- Assessing severity, assigning corrective actions, and preserving an auditable trail of officer approvals.

This copilot automates extraction, retrieval, mapping, and draft gap analysis using Generative AI while keeping **compliance officers responsible for reviewing, editing, approving, or rejecting** every finding and recommendation.

---

## 3. Technology Stack

| Layer / Capability | Technology |
|---|---|
| Language | Python 3.10+ |
| Frontend | Streamlit (multipage application) |
| LLM Provider | Google Gemini API (`google-genai`, free tier) |
| Structured Output Validation | Pydantic |
| PDF Processing | PyMuPDF |
| Local Embeddings | Sentence Transformers (`BAAI/bge-small-en-v1.5`) |
| Vector Database | ChromaDB (local persistent storage) |
| Relational Database | SQLite |
| Citation Verification | RapidFuzz |
| Data Processing & Visualization | Pandas, Plotly |
| Environment Management | python-dotenv |
| Testing | pytest |

---

## 4. Architecture Explanation

The project uses a **modular, layered architecture** with strict separation of concerns and no circular dependencies:

1. **Presentation Layer (`app/`)**: Streamlit multipage UI (`main.py`, `pages/`, `components/`). Calls the `core` layer and never embeds business or database logic directly.
2. **Core Business Logic Layer (`core/`)**: Pure Python domain modules for ingestion, extraction, citation verification, policy mapping, gap analysis, scoring, action generation, and provider-agnostic LLM abstraction (`llm.py`). Independent of Streamlit.
3. **AI Integration Layer (`ai/`)**: Prompt templates (`ai/prompts/`) and local embedding generation (`ai/embeddings.py`).
4. **Data Access Layer (`database/`)**: SQLite connection/schema management (`db.py`, `schemas.py`) and domain repositories (`database/repositories/`).
5. **Configuration Layer (`config/`)**: Centralized `pathlib`-based settings and `.env` loading (`settings.py`), safely handling missing API credentials.
6. **Shared Utilities (`utils/`)**: Logging (`logger.py`), file/path validation (`file_utils.py`), date helpers (`date_utils.py`), and custom exceptions (`exceptions.py`).

---

## 5. Folder Structure

```text
regulatory-compliance-copilot/
│
├── app/
│   ├── __init__.py
│   ├── main.py
│   ├── pages/
│   │   ├── 1_Overview.py
│   │   ├── 2_Documents.py
│   │   ├── 3_Obligations.py
│   │   ├── 4_Gap_Analysis.py
│   │   ├── 5_Review.py
│   │   ├── 6_Traceability.py
│   │   ├── 7_Policy_Mapping.py
│   │   └── 8_Action_Plans.py
│   └── components/
│       ├── __init__.py
│       ├── sidebar.py
│       ├── metrics.py
│       └── tables.py
│
├── core/
│   ├── __init__.py
│   ├── action_generation_pipeline.py
│   ├── actions.py
│   ├── citation_verifier.py
│   ├── extract.py
│   ├── gap.py
│   ├── gap_analysis_pipeline.py
│   ├── ingest.py
│   ├── llm.py
│   ├── map.py
│   ├── obligation_classifier.py
│   ├── obligation_deduplicator.py
│   ├── obligation_extractor.py
│   ├── policy_amendment.py
│   ├── policy_chunker.py
│   ├── policy_evidence_verifier.py
│   ├── policy_ingest.py
│   ├── policy_mapper.py
│   ├── policy_mapping_pipeline.py
│   ├── gap_analysis_pipeline.py
│   ├── policy_retriever.py
│   ├── policy_vector_store.py
│   ├── review_priority.py
│   ├── scoring.py
│   └── verify.py
│
├── database/
│   ├── __init__.py
│   ├── db.py
│   ├── schemas.py
│   ├── ER_DIAGRAM.md
│   ├── migrations/
│   │   ├── 001_initial_schema.sql
│   │   ├── 002_indexes.sql
│   │   ├── 003_audit_triggers.sql
│   │   ├── 004_clauses_stage3_columns.sql
│   │   ├── 005_stage5_obligations_and_pipeline.sql
│   │   ├── 006_stage6_policy_mapping.sql
│   │   ├── 007_stage7_gap_analysis.sql
│   │   └── 008_stage8_action_plans.sql
│   └── repositories/
│       ├── __init__.py
│       ├── actions.py
│       ├── clauses.py
│       ├── documents.py
│       ├── obligations.py
│       ├── policies.py
│       ├── policy_amendments.py
│       ├── findings.py
│       └── reviews.py
│
├── ai/
│   ├── __init__.py
│   ├── embeddings.py
│   ├── llm_utils.py
│   ├── models.py
│   ├── prompt_manager.py
│   ├── response_parser.py
│   └── prompts/
│       ├── .gitkeep
│       ├── action_generation.txt
│       ├── gap_analysis.txt
│       ├── obligation_extraction.txt
│       ├── policy_amendment.txt
│       ├── policy_mapping.txt
│       └── system_base.txt
│
├── data/
│   ├── circulars/
│   ├── policies/
│   ├── processed/
│   ├── chroma_db/
│   └── answer_key/
│
├── config/
│   ├── __init__.py
│   └── settings.py
│
├── utils/
│   ├── __init__.py
│   ├── logger.py
│   ├── file_utils.py
│   ├── text_utils.py
│   ├── date_utils.py
│   └── exceptions.py
│
├── tests/
│   ├── __init__.py
│   ├── test_action_date_logic.py
│   ├── test_action_eligibility.py
│   ├── test_action_generation.py
│   ├── test_action_generation_pipeline.py
│   ├── test_action_repository.py
│   ├── test_action_validation.py
│   ├── test_citation_verifier.py
│   ├── test_clause_extraction.py
│   ├── test_database.py
│   ├── test_duplicate_upload.py
│   ├── test_embeddings.py
│   ├── test_finding_evidence.py
│   ├── test_finding_repository.py
│   ├── test_gap_aggregation.py
│   ├── test_gap_analysis.py
│   ├── test_gap_analysis_pipeline.py
│   ├── test_ingestion.py
│   ├── test_llm_cache.py
│   ├── test_llm_config.py
│   ├── test_llm_service.py
│   ├── test_obligation_classifier.py
│   ├── test_obligation_deduplicator.py
│   ├── test_obligation_extractor.py
│   ├── test_obligation_models.py
│   ├── test_obligation_pipeline.py
│   ├── test_obligation_repository.py
│   ├── test_pdf_extraction.py
│   ├── test_policy_chunker.py
│   ├── test_policy_amendment.py
│   ├── test_policy_amendment_repository.py
│   ├── test_policy_evidence_verifier.py
│   ├── test_policy_ingest.py
│   ├── test_policy_mapper.py
│   ├── test_policy_mapping_pipeline.py
│   ├── test_policy_mapping_repository.py
│   ├── test_policy_retriever.py
│   ├── test_policy_vector_store.py
│   ├── test_prompt_manager.py
│   ├── test_requirement_decomposition.py
│   ├── test_response_parser.py
│   ├── test_review_priority.py
│   ├── test_severity_scoring.py
│   └── test_structure.py
│
├── logs/
│   └── .gitkeep
│
├── .env.example
├── .gitignore
├── requirements.txt
├── README.md
└── run.py
```

---

## 6. Installation Instructions (Windows PowerShell)

Open **PowerShell** and navigate to the project directory:

```powershell
cd c:\Users\Administrator\Documents\AICopilot\regulatory-compliance-copilot
```

Ensure Python 3.10 or higher is installed:

```powershell
python --version
```

---

## 7. Virtual Environment Setup (Windows PowerShell)

Create and activate a local virtual environment:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If PowerShell blocks script execution, allow local scripts for the current session:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

---

## 8. Dependency Installation (Windows PowerShell)

Upgrade `pip` and install required dependencies:

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

---

## 9. Environment Variable Configuration (Windows PowerShell)

Copy `.env.example` to `.env`:

```powershell
Copy-Item .env.example .env
```

Edit `.env` to add your Google Gemini API key (free tier from Google AI Studio) when ready for AI stages:

```ini
GEMINI_API_KEY=your_api_key_here
GEMINI_MODEL=gemini-2.5-flash
GEMINI_TEMPERATURE=0.1
GEMINI_MAX_OUTPUT_TOKENS=4096
GEMINI_TIMEOUT_SECONDS=60
GEMINI_MAX_RETRIES=3
LLM_PROVIDER=gemini
LLM_ENABLED=true
LLM_CACHE_ENABLED=true
EMBEDDING_MODEL=BAAI/bge-small-en-v1.5
DATABASE_PATH=data/regulatory_compliance.db
CHROMA_PERSIST_DIRECTORY=data/chroma_db
CIRCULARS_DIRECTORY=data/circulars
POLICIES_DIRECTORY=data/policies
MAX_UPLOAD_SIZE_MB=20
MIN_TEXT_CHARS_PER_PAGE=30
LOG_LEVEL=INFO
```

> **Note:** Never commit `.env` to version control. The application will start cleanly even if `GEMINI_API_KEY` is not yet configured.

---

## 10. Application Startup Instructions (Windows PowerShell)

Run the Streamlit application using the launcher script:

```powershell
python run.py
```

Or invoke Streamlit directly:

```powershell
streamlit run app/main.py
```

---

## 11. Testing Instructions (Windows PowerShell)

Run all foundational and database tests (database tests use isolated temporary SQLite databases via `tmp_path`):

```powershell
pytest -v
```

Run only the Stage 2 database test suite:

```powershell
pytest tests/test_database.py -v
```

---

## 12. Database Architecture (Stage 2)

### Database File Location
- Default path (configurable via `DATABASE_PATH` in `.env`): `data/regulatory_compliance.db`
- Managed via `pathlib.Path` in `config/settings.py` and `database/db.py`. The parent directory is created automatically on initialization.

### SQLite Runtime Configuration
Every connection opened via `database.db.get_connection()` configures:
- `PRAGMA foreign_keys = ON;`
- `PRAGMA busy_timeout = 30000;`
- `PRAGMA journal_mode = WAL;`
- `PRAGMA synchronous = NORMAL;`
- `sqlite3.Row` row factory and explicit `BEGIN IMMEDIATE` / `COMMIT` / `ROLLBACK` transactions via `database.db.transaction()`.

### Tables Overview
| Table | Purpose |
|---|---|
| `organizations` | Regulated entity profile and regulatory jurisdictions (JSON array). |
| `documents` | Uploaded regulatory circular metadata, hash deduplication, and status. |
| `document_versions` | Revision history per document (`UNIQUE(document_id, version_number)`). |
| `clauses` | Hierarchical regulatory clauses (`parent_clause_id` self-reference). |
| `obligations` | Structured obligations with separate verbatim `source_quote` and `citation_status`. |
| `policies` | Unified internal policy handbook sections (`Policy`) and control register entries (`Control`). |
| `obligation_policy_mapping` | Many-to-many obligation-to-policy/control mappings (`UNIQUE(obligation_id, policy_id)`). |
| `findings` | Gap analysis findings per obligation (never auto-approved; defaults to `Pending`). |
| `finding_evidence` | Supporting/contradictory evidence items optionally linked to a policy mapping. |
| `actions` | Corrective action plans with separate `suggested_due_date` and `approved_due_date`. |
| `review_events` | Append-only audit log of officer decisions protected by SQLite `BEFORE UPDATE`/`BEFORE DELETE` triggers. |
| `pipeline_runs` | Per-document processing stage execution tracking. |
| `schema_migrations` | Applied SQL migration version ledger. |

See [ER_DIAGRAM.md](database/ER_DIAGRAM.md) for the full Mermaid entity-relationship diagram.

### Database Initialization & Migrations
Pending `.sql` files in `database/migrations/` (`001_initial_schema.sql`, `002_indexes.sql`, `003_audit_triggers.sql`) are executed sequentially inside transactions. Initialization is idempotent and preserves existing data:

```powershell
.\.venv\Scripts\python.exe -c "from database.db import initialize_database; print(initialize_database())"
```

### Repository Usage Example
```python
from database.db import initialize_database
from database.repositories import documents as doc_repo
from database.schemas import Authority, DocumentCreate

initialize_database()
doc = doc_repo.insert_document(
    DocumentCreate(
        title="RBI Master Direction on KYC",
        authority=Authority.RBI,
        file_name="kyc_master_direction.pdf",
        file_path="data/circulars/kyc_master_direction.pdf",
    )
)
```

---

## 13. PDF Ingestion & Clause Extraction (Stage 3)

### PDF Ingestion Workflow
1. **File Validation:** Validates `.pdf` extension, non-empty size, configurable maximum upload limit (`MAX_UPLOAD_SIZE_MB`, default `20` MB), `%PDF-` signature header, and sanitized collision-safe storage under `data/circulars/`.
2. **Duplicate Detection (SHA-256):** Computes the SHA-256 file hash before copying or inserting clauses. Identical file hashes return `DUPLICATE` with the existing document record; documents sharing only a title are treated as distinct.
3. **Page-by-Page Extraction:** Uses PyMuPDF (`fitz`) to extract 1-based page text, preserve `raw_text`, generate conservative `normalized_text`, and detect password-protected, corrupted, or scanned (`OCR_REQUIRED`) PDFs using `MIN_TEXT_CHARS_PER_PAGE` (default `30`).
4. **Scanned PDF Limitation:** OCR is outside the MVP scope. Scanned or image-only PDFs are flagged with `OCR_REQUIRED` and never marked as `SUCCESS`.
5. **Hierarchical Clause Parsing:** Rule-based parser in `core/extract.py` identifies decimal (`4`, `4.1`, `4.1.2`), combined nested (`4.1(a)`, `4.1(a)(i)`), alphabetic (`(a)`), Roman numeral (`(i)`), and numbered paragraph (`1.`) patterns, merges continuation and cross-page lines (`page_number` to `end_page`), preserves unnumbered paragraphs, and avoids misclassifying dates.
6. **Database Persistence:** Registers `documents`, `document_versions`, `pipeline_runs` (`stage = 'PDF_INGESTION'`), and atomically inserts `clauses` with resolved `parent_clause_id` UUIDs via `database/repositories/clauses.py`.

### Running Ingestion Tests (Windows PowerShell)
```powershell
pytest tests/test_ingestion.py tests/test_pdf_extraction.py tests/test_clause_extraction.py tests/test_duplicate_upload.py -v
```

---

## 14. Gemini LLM Integration & Structured Response Layer (Stage 4)

### What the LLM Layer Does
- **Centralized Provider Abstraction (`core/llm.py`):** Isolates `google-genai` SDK calls behind `LLMClient` and `LLMService`, allowing future provider swaps (e.g., local Ollama) without rewriting compliance modules.
- **Standardized Response Models (`ai/models.py`):** Returns consistent `LLMResponse`, `StructuredLLMResponse`, `LLMUsageMetadata`, and `LLMServiceHealth` Pydantic models.
- **External Prompt Management (`ai/prompts/`, `ai/prompt_manager.py`):** Loads prompt templates from disk with safe single-pass `{{placeholder}}` validation (no `eval()`/`exec()`). Only `system_base.txt` is active in Stage 4; task templates are staged for later phases.
- **Structured Output Validation (`ai/response_parser.py`):** Safely extracts JSON (including Markdown-fenced JSON) and validates outputs against Pydantic schemas without altering meaning.
- **Retries & Caching (`ai/llm_utils.py`):** Retries only transient failures (rate limits, timeouts, 5xx, network errors) with bounded exponential backoff, and caches only successful responses using deterministic SHA-256 keys.

### Obtaining and Configuring a Gemini API Key
1. Generate a free-tier API key from **Google AI Studio** (`https://aistudio.google.com/`).
2. Copy `.env.example` to `.env` and set `GEMINI_API_KEY`:
   ```powershell
   Copy-Item .env.example .env
   ```
3. Configure model and runtime options in `.env`:
   - `GEMINI_MODEL` (e.g. `gemini-2.5-flash` — configurable as free-tier model availability evolves)
   - `GEMINI_TEMPERATURE` (default `0.1`)
   - `GEMINI_MAX_OUTPUT_TOKENS` (default `4096`)
   - `GEMINI_TIMEOUT_SECONDS` (default `60`)
   - `GEMINI_MAX_RETRIES` (default `3`)
   - `LLM_ENABLED` (`true` or `false`)
   - `LLM_CACHE_ENABLED` (`true` or `false`)

> **Free-Tier Notice:** Gemini free-tier quotas, rate limits, and supported models are subject to change by Google. Avoid assuming unlimited throughput; caching and bounded retries help protect free-tier quota.

### Running Without an API Key & Checking Status
- The Streamlit application starts cleanly even when `GEMINI_API_KEY` is missing or `LLM_ENABLED=false`—non-AI features (database, PDF ingestion, clause preview) remain usable.
- Check live configuration status (without any automatic API call or key exposure) in the sidebar or on **1. Overview -> AI Service Status**.

### Running Stage 4 LLM Tests (Windows PowerShell)
All LLM tests mock the Gemini SDK boundary and run offline without an API key:

```powershell
pytest tests/test_llm_config.py tests/test_prompt_manager.py tests/test_response_parser.py tests/test_llm_service.py tests/test_llm_cache.py -v
```

---

## 15. Regulatory Obligation Extraction & Citation Verification (Stage 5)

### Extraction Pipeline Workflow
1. **Clause Retrieval:** Loads eligible non-empty `clauses` for the selected document from SQLite (`core/obligation_extractor.py`), splitting oversized single clauses only when above `OBLIGATION_MAX_CLAUSE_CHARS` while preserving `clause_id` and context.
2. **Batch LLM Extraction:** Sends size-bounded batches through the Stage 4 centralized `LLMService` using [obligation_extraction.txt](ai/prompts/obligation_extraction.txt) and validates outputs with Pydantic (`ObligationExtractionResponse` / `ExtractedObligation`).
3. **Independent Python Citation Verification (`core/citation_verifier.py`):**
   - **Exact Match (`Exact Match`):** Substring verified after safe whitespace normalization or conservative Unicode/PDF line-wrap repair without altering punctuation, dates, numbers, or legal qualifiers.
   - **Probable Match (`Probable Match`):** RapidFuzz `partial_ratio_alignment` similarity `>= 90%` (`98–99.99%` highlighted as high-confidence probable match); **always requires human review** and is never promoted to `Exact Match`.
   - **Unverified (`Unverified`):** Similarity `< 90%`; must not be treated as verified regulatory evidence.
   - **Missing Citation (`Missing Citation`):** No usable source quotation supplied.
   - **Page Resolution:** Resolves `source_page_number` using `clause_pages` (or source PDF page lookup for multi-page clauses) without fabricating page numbers.
4. **Deterministic Deduplication (`core/obligation_deduplicator.py`):** Prevents duplicate persistence across reruns via SHA-256 `idempotency_key` and flags potential semantic duplicates without discarding obligations that differ in deadlines or conditions.
5. **Partial-Failure Resilience:** Each completed batch persists atomically to SQLite and updates `pipeline_runs` (`stage = 'OBLIGATION_EXTRACTION'`) as `Completed`, `Partially Completed`, or `Failed`.

### Important Governance & Limitations
- Exact citation matching is independently verified in Python; fuzzy matching is only a human-review aid.
- Gemini-generated interpretations, classifications, deadlines, and applicability scopes are draft outputs—not legal determinations—and do not indicate organizational compliance.
- Human compliance officer review remains required (Stage 8).

### Running Stage 5 Extraction & Tests (Windows PowerShell)
- Launch the UI (`python run.py`) and open **3. Obligations**, select an ingested document, and click **Extract Obligations** (never runs automatically on page open).
- Run Stage 5 offline tests (no API key or internet required):
```powershell
pytest tests/test_obligation_models.py tests/test_obligation_classifier.py tests/test_citation_verifier.py tests/test_obligation_deduplicator.py tests/test_obligation_repository.py tests/test_obligation_extractor.py tests/test_obligation_pipeline.py -v
```

---

## 16. Internal Policy Mapping & Evidence Retrieval (Stage 6)

### Architecture & Workflow
1. **Policy & Control Ingestion (`core/policy_ingest.py`):** Accepts internal policy PDF/TXT files and structured control register entries (`source_type='Control'`), validates and deduplicates by SHA-256, preserves historical versions in SQLite (`policies`, `policy_chunks`), and marks superseded versions `is_active_version = 0`.
2. **Heading-Aware Chunking (`core/policy_chunker.py`):** Splits policies along headings, section numbers, and paragraph boundaries (~500 target tokens, ~75 token overlap) while preserving page numbers and keeping control entries atomic.
3. **Local Embeddings (`ai/embeddings.py`):** Lazily loads `BAAI/bge-small-en-v1.5` via `sentence-transformers` on CPU, applying BGE query instruction formatting for retrieval queries and avoiding re-embedding unchanged chunks (`chunk_hash`).
4. **Vector Indexing & Recovery (`core/policy_vector_store.py`):** Stores active policy chunk vectors in `data/chroma_db/` (collection `policy_evidence`). SQLite remains the authoritative source of policy text; explicit reindexing reconciles or rebuilds the vector index without re-uploading files.
5. **Retrieval & Gemini Evaluation (`core/policy_retriever.py`, `core/policy_mapper.py`):** Retrieves top-k active policy chunks, evaluates coverage strictly against retrieved passages via `LLMService` into `FULL_COVERAGE`, `PARTIAL_COVERAGE`, `NO_COVERAGE`, `UNCLEAR`, or `NOT_APPLICABLE`, and rejects fabricated policy/chunk IDs.
6. **Independent Evidence Verification (`core/policy_evidence_verifier.py`):** Verifies cited quotations against SQLite source text (`EXACT_MATCH`, `PROBABLE_MATCH`, `UNVERIFIED`, `MISSING_EVIDENCE`); fuzzy similarity is never promoted to `EXACT_MATCH`.
7. **Mapping Persistence (`core/policy_mapping_pipeline.py`):** Persists many-to-many versioned mappings in `obligation_policy_mapping` and tracks metrics in `pipeline_runs` (`stage='POLICY_MAPPING'`).

### Important Governance & Limitations
- Semantic similarity is only a retrieval aid, not proof of policy coverage.
- Every retrieved passage must be evaluated against all material components of the obligation.
- Gemini-generated evidence quotations are independently verified against SQLite source text.
- Policy wording does not establish that an internal control is operationally effective; mapping results are preliminary analytical findings requiring compliance officer review.
- **Native Binary Environment Note:** If `torch` or `chromadb` native runtime binaries fail to load on a minimal Windows host lacking Visual C++ Redistributables, `ai/embeddings.py` reports a clear error and `PolicyVectorStore` falls back cleanly via an isolated subprocess probe to a persistent JSON vector index under `data/chroma_db/`.

### Running Stage 6 Tests & Policy Mapping (Windows PowerShell)
- Launch the UI (`python run.py`), open **7. Policy Mapping**, upload policies / add controls, click **Index / Reindex Active Policies**, select a regulatory document, and click **Run Policy Mapping**.
- Run Stage 6 offline tests (no API key, model download, or internet required):
```powershell
pytest tests/test_policy_ingest.py tests/test_policy_chunker.py tests/test_embeddings.py tests/test_policy_vector_store.py tests/test_policy_retriever.py tests/test_policy_mapper.py tests/test_policy_evidence_verifier.py tests/test_policy_mapping_repository.py tests/test_policy_mapping_pipeline.py -v
```

---

## 17. Compliance Gap Analysis & Severity Assessment (Stage 7)

### Workflow & Requirement Decomposition
1. **Material Requirement Decomposition (`core/gap.py`):** Compound obligations (separated by semicolons, sub-clause markers, action-verb conjunctions, Board approval qualifiers, or applicability conditions) are decomposed deterministically into assessable components (`COMP-1`, `COMP-2`, ...) before Gemini evaluates supplied evidence.
2. **Evidence-Grounded Gemini Interpretation (`ai/prompts/gap_analysis.txt`):** Uses the Stage 4 `LLMService` with Pydantic schema `GapAnalysisResponse` (`components`, `overall_explanation`, `missing_requirements`, `partial_requirements`, `contradictions`, `uncertainties`, `analysis_notes`). Gemini cannot assign final finding status, severity score, or review priority, nor independently declare an entity exempt.
3. **Reference Validation & Deterministic Aggregation:** Application code rejects fabricated `EV-#` IDs, prevents `UNVERIFIED` policy quotations from confirming coverage, and aggregates component statuses (`COVERED`, `PARTIALLY_COVERED`, `NOT_COVERED`, `UNCLEAR`, `NOT_APPLICABLE`) into `FindingStatus`:
   - `Compliant` (`COMPLIANT`): All components `COVERED` with verified evidence & exact regulatory citation (documented coverage only; does not establish operational effectiveness).
   - `Partial` (`PARTIAL`): Mix of covered/partial and missing/partial components.
   - `Non-Compliant` (`NON_COMPLIANT`): All components `NOT_COVERED` or verified material contradiction with reliable repository/policy evidence.
   - `No Policy` (`NO_POLICY`): Zero relevant policy/control records **only when** policy repository completeness is explicitly confirmed (`repository_complete=True`).
   - `Manual Check` (`MANUAL_CHECK`): Unverified/missing citation, unverified policy evidence, unresolved `UNCLEAR` component, unknown applicability, ambiguity, or unconfirmed repository completeness.
   - `Not Applicable` (`NOT_APPLICABLE`): Only when non-applicability is explicitly established in Python.

### Deterministic Severity Scoring Rubric (`core/scoring.py`)
Severity evaluates potential regulatory gap significance independently of review priority (capped at `100`, defaulting `0 / Low` when `Compliant` or `Not Applicable`):
- **Obligation Type (mutually exclusive):** Prohibition `+25`, Mandatory `+20`, Conditional/Reporting/Procedural `+15`, Ambiguous `+10`, Advisory `+5`.
- **Coverage Gap Tier (mutually exclusive):** `ALL_MISSING` `+30`, `PARTIAL_MAJOR` `+20`, `MINOR_INCOMPLETE` `+10`, `FULLY_COVERED` `+0`.
- **Explicit Deadline Urgency (when `FIXED_DATE` and reference date exist; relative dates not fabricated):** Overdue `+20`, `<=30d` `+15`, `<=90d` `+10`, `>90d` `+5`, none `+0`.
- **Regulatory Citation Reliability:** Exact `+0`, Probable `+5`, Unverified/Missing `+0` (never inflates severity; escalates review priority instead).
- **Evidence Quality:** Verified `+0`, Probable `+5`, Unverified `+0`, Material Contradiction `+10`.
- **Configurable Severity Thresholds (`config/settings.py`):** `0–19 = Low`, `20–39 = Medium`, `40–59 = High`, `60+ = Critical` (`SEVERITY_LOW_MAX`, `SEVERITY_MEDIUM_MAX`, `SEVERITY_HIGH_MAX`).

### Independent Review Priority Rubric (`core/review_priority.py`)
Review priority determines which finding a compliance officer should inspect first without changing severity score:
- Unverified/missing regulatory citation (`+3`, probable `+2`)
- Unverified/unsupported policy evidence (`+3`, probable `+2`)
- Uncertain applicability (`UNKNOWN`/`INFERRED`: `+2`)
- Conflicting policy evidence (`+2`)
- Ambiguous analysis / `UNCLEAR` components (`+2`)
- Incomplete mapping or repository (`+2`)
- High or Critical severity (`+2`)
- **Priority Thresholds:** `0–1 = LOW`, `2–3 = NORMAL`, `4–6 = HIGH`, `7+ = URGENT` (`PRIORITY_LOW_MAX`, `PRIORITY_NORMAL_MAX`, `PRIORITY_HIGH_MAX`).

### Traceability, Persistence & Limitations
- Persists versioned findings in `findings` (preserving historical findings via `is_current=0` on reprocessing) and linked multi-source evidence in `finding_evidence` (`REGULATORY_SOURCE`, `REGULATORY_CLAUSE`, `INTERNAL_POLICY`, `INTERNAL_CONTROL`, `MAPPING_ANALYSIS`), tracked in `pipeline_runs` (`stage='GAP_ANALYSIS'`).
- **Governance & Limitations:** Documented policy coverage does not establish operational control effectiveness; an absent vector retrieval result does not prove a policy does not exist; Gemini analysis is a preliminary draft requiring human compliance officer review in Stage 9.

### Running Stage 7 Gap Analysis & Tests (Windows PowerShell)
- Launch the UI (`python run.py`), open **4. Gap Analysis**, select an ingested document, configure repository completeness/reprocessing options, and click **Run Gap Analysis** (never auto-runs on page load).
- Run Stage 7 offline tests (no Gemini API key or external calls required):
```powershell
pytest tests/test_requirement_decomposition.py tests/test_gap_aggregation.py tests/test_gap_analysis.py tests/test_severity_scoring.py tests/test_review_priority.py tests/test_finding_repository.py tests/test_finding_evidence.py tests/test_gap_analysis_pipeline.py -v
```

---

## 18. Corrective Action Generation & Policy Amendment Drafting (Stage 8)

### Purpose & Generation Flow
Stage 8 translates Stage 7 compliance findings into practical, evidence-grounded remediation drafts (`core/actions.py`, `core/policy_amendment.py`, `core/action_generation_pipeline.py`) without ever approving actions, assigning actual employees, or modifying source policy files.

### Action Eligibility Rules
- **Eligible (`NON_COMPLIANT`, `PARTIAL`, and `NO_POLICY` when `repository_complete=True`):** Proceeds to Gemini draft generation once citation status, applicability, and evidence verification pass checks.
- **Deferred (`MANUAL_REVIEW_REQUIRED`):** Triggered for `MANUAL_CHECK` findings, unverified/missing regulatory citations, `UNKNOWN` applicability, ambiguity flags, unverified policy quotations, conflicting evidence, or `NO_POLICY` without `repository_complete=True`. Never sends ungrounded findings to Gemini.
- **Skipped (`SKIPPED_NOT_APPLICABLE`, `SKIPPED_COMPLIANT`):** `NOT_APPLICABLE` is always skipped; `COMPLIANT` is skipped by default (optional non-mandatory improvement suggestions are clearly tagged and never labeled compliance gaps).

### Due-Date Rules & Distinction from Regulatory Deadlines
- **`regulatory_deadline`** vs **`suggested_due_date`** vs **`approved_due_date`** (null until compliance officer approval):
  - Verified future `FIXED_DATE` -> sets `regulatory_deadline` and caps `suggested_due_date` (or earlier internal SLA if configured).
  - Overdue `FIXED_DATE` -> flags `OVERDUE_REGULATORY_DEADLINE` with `suggested_due_date = None` (never silently extended).
  - `RELATIVE` deadlines -> calculated only when an explicit reference event date is provided (`RELATIVE_DEADLINE_VERIFIED_EVENT`); otherwise `suggested_due_date = None` and `due_date_basis = REFERENCE_EVENT_REQUIRED`.
  - No explicit deadline -> `regulatory_deadline = None`; `suggested_due_date` uses `INTERNAL_REMEDIATION_SLA_DAYS` only when explicitly configured in `.env`.

### Policy Amendment Drafting & Traceability
- Supports `NEW_POLICY_SECTION`, `ADD_CLAUSE`, `MODIFY_EXISTING_CLAUSE`, `CLARIFY_EXISTING_REQUIREMENT`, `NO_AMENDMENT_REQUIRED`, and `MANUAL_REVIEW_REQUIRED` in `policy_amendment_drafts`.
- All IDs (`obligation_id`, `policy_id`, `target_policy_id`, `evidence_references`) are validated against SQLite; unknown IDs fail cleanly.
- Idempotency keys (`finding_id`, `analysis_version`, prompt/model, mapping versions, settings) prevent duplicate drafts on reruns while `force_regenerate=True` marks only prior unapproved draft records historical and never overwrites approved fields.
- **Limitations:** Outputs are **AI-GENERATED DRAFTS — NOT APPROVED**. Compliance officers must approve, edit, reject, and assign actions in Stage 9.

### Running Stage 8 Pipeline & Tests (Windows PowerShell)
- Launch the UI (`python run.py`), open **8. Action Plans**, select findings, and click **Generate Action Plans**.
- Run Stage 8 offline tests (no Gemini API key or network required):
```powershell
pytest tests/test_action_eligibility.py tests/test_action_date_logic.py tests/test_action_validation.py tests/test_action_generation.py tests/test_policy_amendment.py tests/test_action_repository.py tests/test_policy_amendment_repository.py tests/test_action_generation_pipeline.py -v
```

---

## 19. Compliance Officer Review, Approval & Audit Trail (Stage 9)

### Human-in-the-Loop Governance Workflow
Stage 9 (`core/review_workflow.py`, `app/pages/5_Review.py`, migration `009_stage9_review_workflow.sql`) introduces controlled human review over three independent entities without ever auto-approving records or mutating source policy documents:
- **Compliance Findings (`findings`):** `Pending` -> `In Review` -> `Approved` / `Rejected` / `Requires Re-analysis` (and `Requires Re-analysis` -> `Pending` once reanalyzed). Findings with unverified citations, insufficient/manual policy evidence, or ambiguity flags require explicit acknowledgment and rationale before approval.
- **Corrective Actions (`actions`):** `PENDING_REVIEW` -> `IN_REVIEW` -> `APPROVED` / `REJECTED` / `REVISION_REQUESTED`. Reviewer edits and approvals populate separate `approved_*` columns (`approved_action_title`, `approved_action_description`, `approved_department`, `approved_owner_role`, `approved_due_date`, `approved_due_date_type`, `approved_verification_criteria`) while keeping AI-proposed fields immutable and `assigned_owner` unassigned (`NULL`).
- **Policy Amendment Drafts (`policy_amendment_drafts`):** `PENDING_REVIEW` -> `IN_REVIEW` -> `APPROVED` / `REJECTED` / `REVISION_REQUESTED`. Side-by-side comparison shows existing wording vs. AI proposed wording vs. `approved_wording`; approvals never alter or publish underlying `policies` records.

### Concurrency, Atomicity & Demo Reviewer Identity
- **Optimistic Concurrency Control:** Every review transition uses conditional `UPDATE ... WHERE id = ? AND review_state = ? AND review_version = ?`, raising `ReviewConflictError` if a concurrent reviewer modified the record first.
- **Single-Transaction Audit Guarantee:** Entity state updates and `review_events` audit insertions execute inside one SQLite transaction (`BEGIN IMMEDIATE ... COMMIT`). Any failure during audit logging rolls back the entity update.
- **Append-Only Audit Trail:** `review_events` stores `entity_type`, `entity_id`, `finding_id`, `reviewer_id`, `reviewer_display_name`, `is_demo_identity`, `decision`, `previous_state`, `new_state`, JSON before/after values (`old_value`, `new_value`), `comment`, and UTC timestamp, protected by `trg_review_events_prevent_update` and `trg_review_events_prevent_delete`.
- **Demo Mode Identity Notice:** Configured via `DEMO_REVIEWER_ID`, `DEMO_REVIEWER_NAME`, `DEMO_REVIEWER_ROLE`, and `REVIEW_DEMO_MODE` in `.env`. Explicitly marked non-production (`is_demo_identity=True`) and abstracted behind `ReviewerIdentity` / `get_demo_reviewer_identity()` for future SSO/RBAC replacement.

### Running Stage 9 Review UI & Tests (Windows PowerShell)
- Launch the UI (`python run.py`) and open **5. Review** to inspect queues, edit/approve actions and policy amendments, and browse the append-only audit log.
- Run Stage 9 offline tests (no Gemini API key or network required):
```powershell
pytest tests/test_review_state_transitions.py tests/test_finding_review.py tests/test_action_review.py tests/test_policy_amendment_review.py tests/test_review_event_repository.py tests/test_audit_immutability.py tests/test_review_transactions.py tests/test_review_concurrency.py tests/test_review_workflow.py -v
```

---

## 20. Remediation Tracking, Evidence Collection & Closure Verification (Stage 10)

### Remediation Lifecycle & Eligibility
Stage 10 (`core/remediation.py`, `core/evidence_management.py`, `app/pages/9_Remediation_Tracking.py`, migration `010_stage10_remediation_tracking.sql`) tracks actual implementation work separately from Stage 9 approval states:
- **Eligibility:** Only current Stage 9 `APPROVED` corrective actions enter remediation tracking (`PENDING_REVIEW`, `IN_REVIEW`, `REJECTED`, `REVISION_REQUESTED`, and historical drafts are blocked).
- **Execution States (`RemediationStatus`):** `NOT_STARTED`, `IN_PROGRESS` (1–99%), `BLOCKED`, `PENDING_EVIDENCE` (100% implementation reported), `EVIDENCE_SUBMITTED`, `VERIFICATION_IN_PROGRESS`, `REWORK_REQUIRED`, `COMPLETED`, and `CANCELLED`. Entering 100% progress never marks an action `COMPLETED`.
- **Assignment & Reassignment:** Reuses `approved_department` and `approved_owner_role`, supports role-based assignment (`assigned_owner = NULL` when no employee directory is integrated), never auto-assigns all work to the compliance reviewer, and logs every assignment/reassignment in `remediation_events`.
- **Blockers & Due-Date Posture:** Blockers (`remediation_blockers`) preserve full history; overdue status evaluates internal target dates (`remediation_due_date` / `approved_due_date`) separately from `regulatory_deadline` without marking missing dates overdue.

### Evidence Collection, Integrity & Human Verification
- **Validated Formats:** `.pdf`, `.docx`, `.xlsx`, `.txt`, `.csv`, `.png`, `.jpg`, `.jpeg` (configurable `MAX_EVIDENCE_SIZE_MB`, default `15` MB). Disallows executables, scripts, and archives; checks extension, MIME consistency, magic headers/ZIP structure, traversal-safe filenames, and SHA-256 checksums.
- **Secure Storage & Deduplication:** Files are stored in `data/remediation_evidence/` with collision-safe SHA-prefixed filenames. Duplicate SHA-256 uploads raise `DuplicateEvidenceError` so existing evidence can be explicitly linked across multiple actions via `evidence_action_links`.
- **Independent Verification & Closure:** Evidence (`SUBMITTED` -> `UNDER_REVIEW` -> `ACCEPTED` / `REJECTED` / `ADDITIONAL_EVIDENCE_REQUIRED`) enforces separation of duties (submitters cannot self-accept evidence by default) and file integrity verification. Closure (`CLOSED_VERIFIED`) requires `VERIFICATION_IN_PROGRESS`, 100% reported implementation, verification criteria, at least one `ACCEPTED` evidence item, zero unresolved submitted evidence, `actual_completion_date`, and authorized sign-off.
- **Finding Remediation Posture & Amendments:** Finding-level `remediation_status` (`NOT_STARTED`, `IN_PROGRESS`, `REMEDIATION_COMPLETED`, `CANCELLED`) updates automatically from all linked approved actions; cancelled actions never count as completed remediation. Approved policy amendments can be linked to preserved updated policy versions without replacing or publishing original policies.
- **Known Limitations:** Stage 10 does not perform automatic remediation execution, automatic evidence acceptance, automatic closure, automatic policy publishing, external email notifications, or regulatory submissions.

### Running Stage 10 UI & Tests (Windows PowerShell)
- Launch the UI (`python run.py`) and open **9. Remediation Tracking**.
- Run Stage 10 offline tests (no Gemini API key or internet required):
```powershell
pytest tests/test_remediation_eligibility.py tests/test_remediation_status_transitions.py tests/test_remediation_progress.py tests/test_remediation_assignment.py tests/test_remediation_due_dates.py tests/test_evidence_file_validation.py tests/test_evidence_storage.py tests/test_evidence_repository.py tests/test_evidence_verification.py tests/test_remediation_closure.py tests/test_remediation_events.py tests/test_remediation_pipeline.py -v
```

---

## 21. Implementation Status Roadmap

- **Stage 2 (Completed):** SQLite database schema, migrations, Pydantic schemas, and CRUD repositories (`database/`).
- **Stage 3 (Completed):** PDF validation, SHA-256 deduplication, PyMuPDF extraction, text normalization, hierarchical clause parsing, and Documents UI (`core/ingest.py`, `core/extract.py`, `app/pages/2_Documents.py`).
- **Stage 4 (Completed):** Gemini LLM abstraction (`google-genai`), prompt manager, structured Pydantic response parser, retry/error handling, caching, and Overview status UI (`core/llm.py`, `ai/`).
- **Stage 5 (Completed):** Obligation extraction, classification, RapidFuzz citation verification, deduplication, and Obligations UI (`core/obligation_extractor.py`, `core/citation_verifier.py`, `app/pages/3_Obligations.py`).
- **Stage 6 (Completed):** Policy/control ingestion, chunking, local BGE embeddings, ChromaDB/local persistent indexing, retrieval, Gemini mapping, evidence verification, and Policy Mapping UI (`core/policy_*.py`, `app/pages/7_Policy_Mapping.py`).
- **Stage 7 (Completed):** Requirement decomposition, gap analysis engine, deterministic severity scoring, independent review prioritization, finding/evidence persistence, and Gap Analysis UI (`core/gap.py`, `core/scoring.py`, `core/review_priority.py`, `core/gap_analysis_pipeline.py`, `app/pages/4_Gap_Analysis.py`).
- **Stage 8 (Completed):** Corrective action generation, eligibility rules, deterministic due dates, policy amendment drafting, versioned persistence, and Action Plans UI (`core/actions.py`, `core/policy_amendment.py`, `core/action_generation_pipeline.py`, `app/pages/8_Action_Plans.py`).
- **Stage 9 (Completed):** Interactive compliance officer review workflow, optimistic concurrency, atomic audit transactions, and append-only audit trail (`core/review_workflow.py`, `database/repositories/reviews.py`, `app/pages/5_Review.py`).
- **Stage 10 (Completed):** Remediation execution tracking, role-based assignment, blockers, due-date monitoring, validated evidence collection/verification, closure verification, and append-only remediation history (`core/remediation.py`, `core/evidence_management.py`, `app/pages/9_Remediation_Tracking.py`).
