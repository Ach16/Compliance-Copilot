# Production Deployment Guide — Render

This repository contains the complete production setup for the **AI Regulatory Change & Compliance Copilot**.

The platform is designed around a decoupled, enterprise architecture:
1. **Backend Service (`compliance-copilot-backend`)**: Python 3.11 + FastAPI + Gunicorn ASGI workers, SQLite in WAL mode with 10 schema migrations, ChromaDB vector store, and Google Gemini API integration.
2. **Frontend Service (`compliance-copilot-frontend`)**: Next.js 14 + React 18 + Tailwind CSS dark theme (WealthSeed design system), Lucide icons, and Recharts visualization.

---

## 1. Quick Deploy with Render Blueprint (`render.yaml`)

Render Blueprints allow you to deploy both services, set up persistent storage, and link environment variables in one click.

### Step-by-Step Deployment:

1. **Push your code to GitHub / GitLab**.
2. Go to the [Render Dashboard](https://dashboard.render.com).
3. Click **New +** and select **Blueprint**.
4. Connect your Git repository.
5. Render will automatically detect `render.yaml` in the root directory.
6. Under **Environment Variables**, provide your `GEMINI_API_KEY`:
   - Value: Your Google AI Studio API key (`AIza...`)
7. Click **Apply**.
8. Render will provision:
   - `compliance-copilot-backend` (FastAPI with 5GB Persistent Disk mounted at `/var/data`)
   - `compliance-copilot-frontend` (Next.js automatically connected to the backend URL)

---

## 2. Architecture & Persistent Storage

| Component | Storage Path on Render | Description |
|---|---|---|
| SQLite Database | `/var/data/regulatory_compliance.db` | Auto-migrated schema (migrations 001–010), WAL mode |
| ChromaDB Vector Store | `/var/data/chroma_db` | Embedded policy evidence index |
| Circulars Storage | `/var/data/circulars` | Stored regulatory PDF circulars |
| Policies Storage | `/var/data/policies` | Uploaded internal policy files |
| Evidence Storage | `/var/data/remediation_evidence` | Audit & remediation evidence attachments |
| Logs | `/var/data/logs` | Rotating application logs |

> **Note on Free vs Starter Plan**:
> Persistent Disks on Render require the **Starter** plan ($7/month).
> If running on the Free tier without a persistent disk, data will be stored ephemerally in the container and re-initialized on spin-down. For a production deployment, use the Starter plan with the attached disk.

---

## 3. Environment Variables Reference

### Backend (`compliance-copilot-backend`)
| Variable | Default / Recommended | Description |
|---|---|---|
| `GEMINI_API_KEY` | *(Required)* | Google AI Studio Gemini API Key |
| `GEMINI_MODEL` | `gemini-3.8-flash` | LLM model for extraction, mapping, and drafting |
| `DATABASE_PATH` | `/var/data/regulatory_compliance.db` | SQLite database file location |
| `CHROMA_PERSIST_DIRECTORY` | `/var/data/chroma_db` | ChromaDB vector storage |
| `CIRCULARS_DIRECTORY` | `/var/data/circulars` | Regulatory PDF directory |
| `POLICIES_DIRECTORY` | `/var/data/policies` | Policy files directory |
| `REMEDIATION_EVIDENCE_DIRECTORY` | `/var/data/remediation_evidence` | Remediation evidence files |
| `CORS_ORIGINS` | `*` or frontend domain | Allowed CORS origins (Render domains auto-matched) |
| `LOG_LEVEL` | `INFO` | Application log verbosity |

### Frontend (`compliance-copilot-frontend`)
| Variable | Default / Recommended | Description |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | Auto-set by `render.yaml` | Public URL of the FastAPI backend service |

---

## 4. Local Production Docker Deployment

To run the entire production stack locally using Docker Compose:

```bash
# 1. Clone repository and set GEMINI_API_KEY in .env
cp .env.example .env

# 2. Build and launch containers
docker compose up --build -d

# 3. Access applications:
# - Frontend: http://localhost:3000
# - Backend API & OpenAPI Docs: http://localhost:8000/docs
# - Healthcheck: http://localhost:8000/api/health
```

---

## 5. Production Health & Verification

- **API Health**: `GET /api/health`
  ```json
  {
    "ok": true,
    "database_connected": true,
    "analysis_engine_active": true,
    "directories_ready": true,
    "total_documents_loaded": 1
  }
  ```
- **Overview KPIs**: `GET /api/overview`
- **Interactive OpenAPI Documentation**: `GET /docs`
