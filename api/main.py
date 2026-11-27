"""FastAPI REST API wrapping Compliance Copilot core pipelines and repositories."""

from __future__ import annotations

import os
import sys
from datetime import date
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from utils.logger import get_logger

api_logger = get_logger("api")

from core import get_application_status, get_llm_health_status, initialize_application
from core.action_generation_pipeline import get_document_action_view_data, run_action_generation
from core.evidence_management import (
    read_evidence_bytes,
    submit_evidence_file,
    verify_evidence_decision,
)
from core.gap_analysis_pipeline import get_document_gap_view_data, run_gap_analysis
from core.ingest import (
    ensure_ingestion_ready,
    get_document_clauses,
    ingest_regulatory_pdf,
    list_ingested_documents,
)
from core.obligation_extractor import (
    extract_obligations,
    get_document_obligations_and_clauses,
    list_documents_with_clause_counts,
)
from core.policy_ingest import ingest_control_entry, ingest_policy_document, list_policy_records
from core.policy_mapping_pipeline import (
    get_document_mapping_view_data,
    get_policy_index_consistency,
    reindex_active_policies,
    run_policy_mapping,
)
from core.remediation import (
    assign_remediation_action,
    close_remediation_action,
    evaluate_due_date_status,
    get_eligible_remediation_actions,
    get_remediation_dashboard_metrics,
    update_remediation_due_date,
    update_remediation_progress,
)
from core.review_workflow import (
    get_demo_reviewer_identity,
    get_finding_limitation_reasons,
    get_review_dashboard_summary,
    submit_action_decision,
    submit_amendment_decision,
    submit_finding_decision,
)
from database.db import initialize_database
from database.repositories import actions as action_repo
from database.repositories import clauses as clause_repo
from database.repositories import documents as doc_repo
from database.repositories import findings as finding_repo
from database.repositories import obligations as obl_repo
from database.repositories import policies as policy_repo
from database.repositories import policy_amendments as amendment_repo
from database.repositories import remediation as rem_repo
from database.repositories import remediation_events as rem_event_repo
from database.repositories import remediation_evidence as rem_evidence_repo
from database.repositories import reviews as review_repo
from database.schemas import (
    ActionReviewState,
    ApprovedActionData,
    ApprovedAmendmentData,
    AssignmentRequest,
    ClosureDecision,
    ClosureOutcome,
    DueDateType,
    DueDateUpdateRequest,
    EvidenceVerificationDecision,
    FindingStatus,
    RemediationEvidenceStatus,
    RemediationEvidenceType,
    RemediationStatus,
    RemediationUpdate,
    ReviewDecision,
    ReviewState,
    SeverityLevel,
)
from utils.exceptions import CopilotError, DuplicateEvidenceError

app = FastAPI(
    title="Compliance Copilot API",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

# Robust Production CORS Configuration
_raw_cors = os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")
_allowed_origins = [orig.strip() for orig in _raw_cors.split(",") if orig.strip()]
_allow_all = "*" in _allowed_origins

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if _allow_all else _allowed_origins,
    allow_origin_regex=None if _allow_all else r"https://.*\.onrender\.com",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(CopilotError)
async def copilot_error_handler(request: Request, exc: CopilotError) -> JSONResponse:
    api_logger.warning("CopilotError on %s: %s", request.url.path, exc)
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(Exception)
async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    api_logger.exception("Unhandled error on %s: %s", request.url.path, exc)
    return JSONResponse(status_code=500, content={"detail": "An internal error occurred. Please try again."})


@app.on_event("startup")
def _startup() -> None:
    initialize_application()
    initialize_database()
    ensure_ingestion_ready()


def _dump(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    return obj


# ---------------------------------------------------------------------------
# Root & Health Probes
# ---------------------------------------------------------------------------
@app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
def root() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "AI Regulatory Change & Compliance Copilot API",
        "version": "1.0.0",
        "health": "/api/health",
        "docs": "/docs",
    }


# ---------------------------------------------------------------------------
# Health (no technical AI/model/provider details exposed)
# ---------------------------------------------------------------------------
@app.get("/api/health")
def health() -> dict[str, Any]:
    status = get_application_status()
    llm_health = get_llm_health_status()
    db_healthy = True
    try:
        doc_count = len(doc_repo.get_all_documents())
    except Exception:
        db_healthy = False
        doc_count = 0

    return {
        "ok": True,
        "database_connected": db_healthy,
        "analysis_engine_active": bool(status.gemini_configured and llm_health.available),
        "directories_ready": status.all_directories_ready,
        "total_documents_loaded": doc_count,
    }


# ---------------------------------------------------------------------------
# Overview Dashboard
# ---------------------------------------------------------------------------
@app.get("/api/overview")
def get_overview() -> dict[str, Any]:
    docs = doc_repo.get_all_documents()
    obligations = [o for doc in docs for o in obl_repo.get_obligations_by_document(doc.id)]
    findings = [f for f in finding_repo.get_findings() if f.is_current]
    review_events = review_repo.get_all_review_events()
    actions = action_repo.get_all_actions(current_only=True)

    compliant = sum(1 for f in findings if f.status == FindingStatus.COMPLIANT)
    partial = sum(1 for f in findings if f.status == FindingStatus.PARTIAL)
    non_compliant = sum(1 for f in findings if f.status == FindingStatus.NON_COMPLIANT)
    no_policy = sum(1 for f in findings if f.status == FindingStatus.NO_POLICY)
    manual_check = sum(1 for f in findings if f.status == FindingStatus.MANUAL_CHECK)
    not_applicable = sum(1 for f in findings if f.status == FindingStatus.NOT_APPLICABLE)

    critical = sum(1 for f in findings if f.severity == SeverityLevel.CRITICAL)
    high = sum(1 for f in findings if f.severity == SeverityLevel.HIGH)
    medium = sum(1 for f in findings if f.severity == SeverityLevel.MEDIUM)
    low = sum(1 for f in findings if f.severity == SeverityLevel.LOW)

    pending_reviews = sum(
        1 for f in findings if f.review_state in {ReviewState.PENDING, ReviewState.IN_REVIEW}
    )
    open_actions = sum(1 for a in actions if a.review_state == ActionReviewState.APPROVED)

    try:
        rem = get_remediation_dashboard_metrics()
        overdue = rem.overdue_count
        completed_rem = rem.status_counts.get(RemediationStatus.COMPLETED.value, 0)
        in_progress_rem = rem.status_counts.get(RemediationStatus.IN_PROGRESS.value, 0)
        blocked_rem = rem.status_counts.get(RemediationStatus.BLOCKED.value, 0)
    except Exception:
        overdue = completed_rem = in_progress_rem = blocked_rem = 0

    doc_auth = {d.id: d.authority.value for d in docs}
    obl_by_reg: dict[str, int] = {}
    for obl in obligations:
        c = clause_repo.get_clause_by_id(obl.clause_id)
        if c and c.document_id in doc_auth:
            auth = doc_auth[c.document_id]
            obl_by_reg[auth] = obl_by_reg.get(auth, 0) + 1

    activity = [
        {
            "timestamp": str(getattr(d, "uploaded_at", None) or getattr(d, "updated_at", None) or ""),
            "type": "Document",
            "detail": f"Ingested {d.title} ({d.authority.value})",
        }
        for d in docs
    ] + [
        {
            "timestamp": str(e.timestamp or ""),
            "type": "Review",
            "detail": f"{e.entity_type.value}: {e.decision.value} ({e.previous_state or '—'} → {e.new_state or '—'})",
        }
        for e in review_events
    ]
    activity.sort(key=lambda x: x["timestamp"], reverse=True)

    return {
        "kpis": {
            "total_docs": len(docs),
            "total_obligations": len(obligations),
            "compliant": compliant,
            "partial": partial,
            "non_compliant": non_compliant,
            "no_policy": no_policy,
            "manual_check": manual_check,
            "not_applicable": not_applicable,
            "total_findings": len(findings),
            "pending_reviews": pending_reviews,
            "open_actions": open_actions,
            "overdue": overdue,
            "in_progress_rem": in_progress_rem,
            "completed_rem": completed_rem,
            "blocked_rem": blocked_rem,
            "total_audit_events": len(review_events),
        },
        "status_distribution": [
            {"name": "Compliant", "value": compliant},
            {"name": "Partial", "value": partial},
            {"name": "Non-Compliant", "value": non_compliant},
            {"name": "No Policy", "value": no_policy},
            {"name": "Manual Check", "value": manual_check},
            {"name": "Not Applicable", "value": not_applicable},
        ],
        "severity_distribution": [
            {"name": "Critical", "value": critical},
            {"name": "High", "value": high},
            {"name": "Medium", "value": medium},
            {"name": "Low", "value": low},
        ],
        "obligations_by_regulator": [
            {"name": k, "value": v} for k, v in obl_by_reg.items()
        ],
        "remediation_progress": [
            {"name": "Completed", "value": completed_rem},
            {"name": "In Progress", "value": in_progress_rem},
            {"name": "Blocked", "value": blocked_rem},
            {"name": "Overdue", "value": overdue},
        ],
        "recent_activity": activity[:8],
        "priority_attention": {
            "critical": critical,
            "non_compliant": non_compliant,
            "overdue": overdue,
        },
    }


# ---------------------------------------------------------------------------
# Regulatory Documents & Clauses
# ---------------------------------------------------------------------------
@app.get("/api/documents")
def list_documents() -> list[dict[str, Any]]:
    docs_with_counts = list_documents_with_clause_counts()
    return [
        {**_dump(doc), "clause_count": cnt}
        for doc, cnt in docs_with_counts
    ]


@app.post("/api/documents/upload")
async def upload_document(
    file: UploadFile = File(...),
    authority: str = Form("RBI"),
    title: str = Form(""),
    reference_number: str = Form(""),
    publication_date: str = Form(""),
    effective_date: str = Form(""),
    source_url: str = Form(""),
) -> dict[str, Any]:
    try:
        content = await file.read()
        eff_title = title.strip() or Path(file.filename or "document.pdf").stem
        res = ingest_regulatory_pdf(
            content,
            file_name=file.filename or "document.pdf",
            title=eff_title,
            authority=authority,
            reference_number=reference_number.strip() or None,
            publication_date=publication_date.strip() or None,
            effective_date=effective_date.strip() or None,
            source_url=source_url.strip() or None,
        )
        return _dump(res)
    except CopilotError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/documents/{doc_id}/clauses")
def get_clauses(doc_id: str) -> list[dict[str, Any]]:
    return [_dump(c) for c in get_document_clauses(doc_id)]


# ---------------------------------------------------------------------------
# Obligations
# ---------------------------------------------------------------------------
class ExtractObligationsBody(BaseModel):
    document_id: str
    force_reprocess: bool = False


@app.get("/api/obligations")
def get_obligations(document_id: str = Query(...)) -> dict[str, Any]:
    obligations, clauses_by_id = get_document_obligations_and_clauses(document_id)
    return {
        "obligations": [_dump(o) for o in obligations],
        "clauses_by_id": {k: _dump(v) for k, v in clauses_by_id.items()},
    }


@app.post("/api/obligations/extract")
def run_extract_obligations(body: ExtractObligationsBody) -> dict[str, Any]:
    try:
        summary = extract_obligations(body.document_id, force_reprocess=body.force_reprocess)
        return _dump(summary)
    except CopilotError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ---------------------------------------------------------------------------
# Policies & Mapping
# ---------------------------------------------------------------------------
@app.get("/api/policies")
def list_policies() -> dict[str, Any]:
    policies = list_policy_records(active_only=False)
    consistency = get_policy_index_consistency()
    return {
        "policies": [_dump(p) for p in policies],
        "consistency": _dump(consistency),
    }


@app.post("/api/policies/upload")
async def upload_policy(
    file: UploadFile = File(...),
    title: str = Form(""),
    source_type: str = Form("POLICY"),
    policy_category: str = Form(""),
    department: str = Form(""),
    owner_role: str = Form(""),
    effective_date: str = Form(""),
    last_reviewed_date: str = Form(""),
) -> dict[str, Any]:
    try:
        content = await file.read()
        eff_title = title.strip() or Path(file.filename or "policy.pdf").stem
        res = ingest_policy_document(
            content,
            file_name=file.filename or "policy.pdf",
            title=eff_title,
            source_type=source_type,
            policy_category=policy_category.strip() or None,
            department=department.strip() or None,
            owner_role=owner_role.strip() or None,
            effective_date=effective_date.strip() or None,
            last_reviewed_date=last_reviewed_date.strip() or None,
        )
        return _dump(res)
    except CopilotError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class ControlBody(BaseModel):
    control_id: str
    title: str
    description: str
    control_objective: str | None = None
    department: str | None = None
    owner_role: str | None = None
    control_frequency: str | None = None
    evidence_requirements: str | None = None


@app.post("/api/policies/control")
def add_control(body: ControlBody) -> dict[str, Any]:
    try:
        res = ingest_control_entry(**body.model_dump())
        return _dump(res)
    except CopilotError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class ReindexBody(BaseModel):
    force: bool = False


@app.post("/api/policies/reindex")
def reindex_policies(body: ReindexBody) -> dict[str, Any]:
    try:
        return reindex_active_policies(force=body.force)
    except CopilotError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/mappings")
def get_mappings(document_id: str = Query(...)) -> dict[str, Any]:
    view = get_document_mapping_view_data(document_id)
    return {
        "document": _dump(view["document"]),
        "mappings": [_dump(m) for m in view["mappings"]],
        "obligations": {k: _dump(v) for k, v in view["obligations"].items()},
        "clauses": {k: _dump(v) for k, v in view["clauses"].items()},
        "policies": {k: _dump(v) for k, v in view["policies"].items()},
    }


class RunMappingBody(BaseModel):
    document_id: str
    obligation_ids: list[str] | None = None
    top_k: int = 5
    force_reprocess: bool = False


@app.post("/api/mappings/run")
def run_mappings(body: RunMappingBody) -> dict[str, Any]:
    try:
        summary = run_policy_mapping(
            document_id=body.document_id,
            obligation_ids=body.obligation_ids,
            top_k=body.top_k,
            force_reprocess=body.force_reprocess,
        )
        return _dump(summary)
    except CopilotError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ---------------------------------------------------------------------------
# Gap Analysis
# ---------------------------------------------------------------------------
@app.get("/api/gaps")
def get_gaps(
    document_id: str = Query(...),
    include_historical: bool = Query(False),
) -> dict[str, Any]:
    view = get_document_gap_view_data(document_id, include_historical=include_historical)
    return {
        "document": _dump(view["document"]),
        "findings": [_dump(f) for f in view["findings"]],
        "obligations": {k: _dump(v) for k, v in view["obligations"].items()},
        "clauses": {k: _dump(v) for k, v in view["clauses"].items()},
        "mappings_by_obligation": {
            k: [_dump(m) for m in v] for k, v in view["mappings_by_obligation"].items()
        },
        "policies": {k: _dump(v) for k, v in view["policies"].items()},
        "evidence_by_finding": {
            k: [_dump(e) for e in v] for k, v in view["evidence_by_finding"].items()
        },
    }


class RunGapBody(BaseModel):
    document_id: str
    obligation_ids: list[str] | None = None
    force_reprocess: bool = False
    repository_complete: bool = False
    use_today_reference: bool = True


@app.post("/api/gaps/run")
def run_gaps(body: RunGapBody) -> dict[str, Any]:
    try:
        summary = run_gap_analysis(
            document_id=body.document_id,
            obligation_ids=body.obligation_ids,
            force_reprocess=body.force_reprocess,
            repository_complete=body.repository_complete,
            reference_date=date.today() if body.use_today_reference else None,
        )
        return _dump(summary)
    except CopilotError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ---------------------------------------------------------------------------
# Action Plans
# ---------------------------------------------------------------------------
@app.get("/api/actions")
def get_actions(
    document_id: str = Query(...),
    include_historical: bool = Query(False),
) -> dict[str, Any]:
    view = get_document_action_view_data(document_id, include_historical=include_historical)
    return {
        "findings": [_dump(f) for f in view["findings"]],
        "findings_by_id": {k: _dump(v) for k, v in view["findings_by_id"].items()},
        "actions": [_dump(a) for a in view["actions"]],
        "amendments": [_dump(am) for am in view["amendments"]],
        "obligations": {k: _dump(v) for k, v in view["obligations"].items()},
        "policies": {k: _dump(v) for k, v in view["policies"].items()},
    }


class GenerateActionsBody(BaseModel):
    document_id: str
    finding_ids: list[str]
    force_regenerate: bool = False
    repository_complete: bool = False
    generate_amendments: bool = True


@app.post("/api/actions/generate")
def generate_actions(body: GenerateActionsBody) -> dict[str, Any]:
    try:
        summary = run_action_generation(
            finding_ids=body.finding_ids,
            document_id=body.document_id,
            force_regenerate=body.force_regenerate,
            repository_complete=body.repository_complete,
            generate_amendments=body.generate_amendments,
            reference_date=date.today(),
        )
        return _dump(summary)
    except CopilotError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ---------------------------------------------------------------------------
# Review & Approvals
# ---------------------------------------------------------------------------
@app.get("/api/review/summary")
def review_summary() -> dict[str, Any]:
    summary = get_review_dashboard_summary()
    reviewer = get_demo_reviewer_identity()
    return {
        "summary": _dump(summary),
        "reviewer": _dump(reviewer),
    }


@app.get("/api/review/findings")
def review_findings() -> list[dict[str, Any]]:
    findings = [f for f in finding_repo.get_findings() if f.is_current]
    findings.sort(key=lambda f: (f.review_priority, f.severity_score or 0, f.updated_at), reverse=True)
    out = []
    for f in findings:
        obl = obl_repo.get_obligation_by_id(f.obligation_id)
        clause = clause_repo.get_clause_by_id(obl.clause_id) if obl else None
        doc = doc_repo.get_document_by_id(clause.document_id) if clause else None
        ev_items = finding_repo.get_evidence_by_finding(f.id)
        limitations = get_finding_limitation_reasons(f)
        out.append({
            **_dump(f),
            "obligation": _dump(obl) if obl else None,
            "clause_number": clause.clause_number if clause else None,
            "document_title": doc.title if doc else None,
            "document_authority": doc.authority.value if doc else None,
            "evidence_items": [_dump(e) for e in ev_items],
            "limitations": limitations,
        })
    return out


class FindingDecisionBody(BaseModel):
    decision: str
    comment: str = ""
    expected_review_version: int
    acknowledge_limitations: bool = False


@app.post("/api/review/findings/{finding_id}/decide")
def decide_finding(finding_id: str, body: FindingDecisionBody) -> dict[str, Any]:
    try:
        res = submit_finding_decision(
            finding_id=finding_id,
            decision=ReviewDecision(body.decision),
            reviewer=get_demo_reviewer_identity(),
            comment=body.comment,
            expected_review_version=body.expected_review_version,
            acknowledge_limitations=body.acknowledge_limitations,
        )
        return _dump(res)
    except CopilotError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/review/actions")
def review_actions() -> list[dict[str, Any]]:
    return [_dump(a) for a in action_repo.get_all_actions(current_only=True)]


class ActionDecisionBody(BaseModel):
    decision: str
    comment: str = ""
    expected_review_version: int
    approved_action_title: str | None = None
    approved_action_description: str | None = None
    approved_department: str | None = None
    approved_owner_role: str | None = None
    approved_due_date: str | None = None
    approved_due_date_type: str | None = None
    approved_verification_criteria: str | None = None


@app.post("/api/review/actions/{action_id}/decide")
def decide_action(action_id: str, body: ActionDecisionBody) -> dict[str, Any]:
    try:
        due_type = (
            DueDateType(body.approved_due_date_type)
            if body.approved_due_date and body.approved_due_date_type
            else None
        )
        edits = ApprovedActionData(
            approved_action_title=body.approved_action_title,
            approved_action_description=body.approved_action_description,
            approved_department=body.approved_department,
            approved_owner_role=body.approved_owner_role,
            approved_due_date=body.approved_due_date or None,
            approved_due_date_type=due_type,
            approved_verification_criteria=body.approved_verification_criteria,
        )
        res = submit_action_decision(
            action_id=action_id,
            decision=ReviewDecision(body.decision),
            reviewer=get_demo_reviewer_identity(),
            comment=body.comment,
            expected_review_version=body.expected_review_version,
            approved_action_data=edits,
        )
        return _dump(res)
    except CopilotError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/review/amendments")
def review_amendments() -> list[dict[str, Any]]:
    amendments = amendment_repo.get_all_amendments(current_only=True)
    out = []
    for am in amendments:
        pol = policy_repo.get_policy_by_id(am.target_policy_id) if am.target_policy_id else None
        out.append({
            **_dump(am),
            "target_policy_title": (pol.title or pol.source) if pol else None,
        })
    return out


class AmendmentDecisionBody(BaseModel):
    decision: str
    comment: str = ""
    expected_review_version: int
    approved_amendment_title: str | None = None
    approved_target_section: str | None = None
    approved_wording: str | None = None


@app.post("/api/review/amendments/{amendment_id}/decide")
def decide_amendment(amendment_id: str, body: AmendmentDecisionBody) -> dict[str, Any]:
    try:
        edits = ApprovedAmendmentData(
            approved_amendment_title=body.approved_amendment_title,
            approved_target_section=body.approved_target_section,
            approved_wording=body.approved_wording,
            reviewer_comments=body.comment.strip() or None,
        )
        res = submit_amendment_decision(
            amendment_id=amendment_id,
            decision=ReviewDecision(body.decision),
            reviewer=get_demo_reviewer_identity(),
            comment=body.comment,
            expected_review_version=body.expected_review_version,
            approved_amendment_data=edits,
        )
        return _dump(res)
    except CopilotError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/review/audit")
def review_audit() -> list[dict[str, Any]]:
    return [_dump(e) for e in reversed(review_repo.get_all_review_events())]


# ---------------------------------------------------------------------------
# Remediation Tracking
# ---------------------------------------------------------------------------
@app.get("/api/remediation/summary")
def remediation_summary() -> dict[str, Any]:
    metrics = get_remediation_dashboard_metrics()
    actions = get_eligible_remediation_actions()
    reviewer = get_demo_reviewer_identity()
    action_items = []
    for a in actions:
        due = evaluate_due_date_status(a)
        finding = finding_repo.get_finding_by_id(a.finding_id)
        action_items.append({
            **_dump(a),
            "due_status": _dump(due),
            "finding_status": finding.status.value if finding else None,
            "finding_remediation_status": finding.remediation_status.value if finding else None,
        })
    return {
        "metrics": _dump(metrics),
        "actions": action_items,
        "operator": _dump(reviewer),
    }


@app.get("/api/remediation/actions/{action_id}/details")
def remediation_action_details(action_id: str) -> dict[str, Any]:
    ev_list = rem_evidence_repo.get_evidence_for_action(action_id)
    blockers = rem_repo.get_blockers_for_action(action_id)
    events = rem_event_repo.get_remediation_events_for_action(action_id)
    return {
        "evidence": [_dump(e) for e in ev_list],
        "blockers": [_dump(b) for b in blockers],
        "events": [_dump(ev) for ev in reversed(events)],
    }


class AssignBody(BaseModel):
    assigned_department: str | None = None
    assigned_role: str | None = None
    assigned_owner: str | None = None
    assigned_display_name: str | None = None
    assignment_notes: str | None = None
    expected_assignment_version: int


@app.post("/api/remediation/actions/{action_id}/assign")
def assign_action(action_id: str, body: AssignBody) -> dict[str, Any]:
    try:
        updated, _ = assign_remediation_action(
            AssignmentRequest(
                action_id=action_id,
                assigned_department=body.assigned_department,
                assigned_role=body.assigned_role,
                assigned_owner=body.assigned_owner,
                assigned_display_name=body.assigned_display_name,
                assignment_notes=body.assignment_notes,
                reason=body.assignment_notes,
                expected_assignment_version=body.expected_assignment_version,
            ),
            reviewer=get_demo_reviewer_identity(),
        )
        return _dump(updated)
    except CopilotError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class ProgressBody(BaseModel):
    new_status: str
    progress_percentage: int | None = None
    implementation_notes: str | None = None
    blocker_description: str | None = None
    blocker_reason: str | None = None
    expected_completion_date: str | None = None
    expected_remediation_version: int
    comment: str | None = None


@app.post("/api/remediation/actions/{action_id}/progress")
def progress_action(action_id: str, body: ProgressBody) -> dict[str, Any]:
    try:
        target_enum = RemediationStatus(body.new_status)
        req_prog = (
            body.progress_percentage
            if target_enum in {RemediationStatus.IN_PROGRESS, RemediationStatus.REWORK_REQUIRED}
            else None
        )
        updated, _ = update_remediation_progress(
            RemediationUpdate(
                action_id=action_id,
                new_status=target_enum,
                progress_percentage=req_prog,
                implementation_notes=body.implementation_notes,
                blocker_description=body.blocker_description,
                blocker_reason=body.blocker_reason,
                expected_completion_date=body.expected_completion_date,
                expected_remediation_version=body.expected_remediation_version,
                comment=body.comment,
            ),
            reviewer=get_demo_reviewer_identity(),
        )
        return _dump(updated)
    except CopilotError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class DueDateBody(BaseModel):
    new_due_date: str
    reason: str
    expected_remediation_version: int


@app.post("/api/remediation/actions/{action_id}/due-date")
def update_due_date(action_id: str, body: DueDateBody) -> dict[str, Any]:
    try:
        updated, _ = update_remediation_due_date(
            DueDateUpdateRequest(
                action_id=action_id,
                new_due_date=body.new_due_date,
                reason=body.reason,
                expected_remediation_version=body.expected_remediation_version,
            ),
            reviewer=get_demo_reviewer_identity(),
        )
        return _dump(updated)
    except CopilotError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/remediation/actions/{action_id}/evidence")
async def upload_evidence(
    action_id: str,
    file: UploadFile = File(...),
    evidence_type: str = Form(...),
    title: str = Form(...),
    description: str = Form(...),
    submitted_by: str = Form("remediation_implementer"),
) -> dict[str, Any]:
    try:
        content = await file.read()
        rec = submit_evidence_file(
            action_id=action_id,
            evidence_type=RemediationEvidenceType(evidence_type),
            title=title,
            description=description,
            original_filename=file.filename or "evidence.pdf",
            file_bytes=content,
            mime_type=file.content_type or "application/octet-stream",
            submitted_by=submitted_by.strip() or "remediation_implementer",
        )
        return _dump(rec)
    except DuplicateEvidenceError as dup_exc:
        raise HTTPException(status_code=409, detail=str(dup_exc))
    except CopilotError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


class VerifyEvidenceBody(BaseModel):
    action_id: str
    decision: str
    verification_notes: str | None = None
    expected_evidence_version: int
    allow_self_verification: bool = False


@app.post("/api/remediation/evidence/{evidence_id}/verify")
def verify_evidence(evidence_id: str, body: VerifyEvidenceBody) -> dict[str, Any]:
    reviewer = get_demo_reviewer_identity()
    try:
        upd_ev, _ = verify_evidence_decision(
            EvidenceVerificationDecision(
                evidence_id=evidence_id,
                decision=RemediationEvidenceStatus(body.decision),
                reviewer_id=reviewer.reviewer_id,
                verification_notes=body.verification_notes,
                comment=body.verification_notes,
                expected_evidence_version=body.expected_evidence_version,
            ),
            reviewer=reviewer,
            expected_action_id=body.action_id,
            allow_self_verification=body.allow_self_verification,
        )
        return _dump(upd_ev)
    except CopilotError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/remediation/evidence/{evidence_id}/download")
def download_evidence(evidence_id: str, action_id: str = Query(...)) -> Response:
    try:
        ev, payload = read_evidence_bytes(
            evidence_id=evidence_id,
            action_id=action_id,
            reviewer=get_demo_reviewer_identity(),
        )
        return Response(
            content=payload,
            media_type=ev.mime_type or "application/octet-stream",
            headers={"Content-Disposition": f'attachment; filename="{ev.original_file_name}"'},
        )
    except CopilotError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


class CloseActionBody(BaseModel):
    decision: str
    verification_summary: str
    accepted_evidence_ids: list[str]
    actual_completion_date: str | None = None
    closure_comment: str = ""
    expected_remediation_version: int


@app.post("/api/remediation/actions/{action_id}/close")
def close_action(action_id: str, body: CloseActionBody) -> dict[str, Any]:
    reviewer = get_demo_reviewer_identity()
    try:
        closed_act, _ = close_remediation_action(
            ClosureDecision(
                action_id=action_id,
                decision=ClosureOutcome(body.decision),
                reviewer_id=reviewer.reviewer_id,
                verification_summary=body.verification_summary,
                accepted_evidence_ids=body.accepted_evidence_ids,
                actual_completion_date=body.actual_completion_date,
                closure_comment=body.closure_comment,
                expected_remediation_version=body.expected_remediation_version,
            ),
            reviewer=reviewer,
        )
        return _dump(closed_act)
    except CopilotError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ---------------------------------------------------------------------------
# Traceability & Audit
# ---------------------------------------------------------------------------
@app.get("/api/traceability")
def get_traceability() -> dict[str, Any]:
    docs = doc_repo.get_all_documents()
    obligations = [o for doc in docs for o in obl_repo.get_obligations_by_document(doc.id)]
    findings = [f for f in finding_repo.get_findings() if f.is_current]
    actions = action_repo.get_all_actions(current_only=True)
    events = review_repo.get_all_review_events()

    finding_by_obl: dict[str, list] = {}
    for f in findings:
        finding_by_obl.setdefault(f.obligation_id, []).append(f)

    action_by_finding: dict[str, list] = {}
    for a in actions:
        action_by_finding.setdefault(a.finding_id, []).append(a)

    doc_map = {d.id: d for d in docs}
    matrix = []
    for obl in obligations:
        clause = clause_repo.get_clause_by_id(obl.clause_id)
        doc = doc_map.get(clause.document_id) if clause else None
        rel_findings = finding_by_obl.get(obl.id, [])
        for f in rel_findings or [None]:
            f_actions = action_by_finding.get(f.id, []) if f else []
            matrix.append({
                "regulator": doc.authority.value if doc else "—",
                "document": doc.title if doc else "—",
                "clause": clause.clause_number if clause and clause.clause_number else "Unnumbered",
                "obligation": obl.requirement,
                "obligation_type": obl.obligation_type.value,
                "citation_status": obl.citation_status.value,
                "finding_status": f.status.value if f else "Not Analysed",
                "severity": f.severity.value if f else "—",
                "review_state": f.review_state.value if f else "—",
                "action_count": len(f_actions),
            })

    return {
        "counts": {
            "documents": len(docs),
            "obligations": len(obligations),
            "findings": len(findings),
            "actions": len(actions),
            "audit_events": len(events),
        },
        "matrix": matrix,
        "audit_events": [_dump(e) for e in reversed(events)],
    }
