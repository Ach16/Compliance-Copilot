"""Pydantic database input and record schemas for Stage 2 relational persistence."""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from utils.date_utils import utc_now_iso


def generate_uuid() -> str:
    """Return a newly generated UUIDv4 string."""
    return str(uuid.uuid4())


def _validate_uuid_str(value: str) -> str:
    cleaned = value.strip()
    try:
        parsed = uuid.UUID(cleaned)
    except ValueError as exc:
        raise ValueError(f"Invalid UUID string: '{value}'") from exc
    return str(parsed)


def _validate_non_empty_str(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Value must not be empty or whitespace-only.")
    return cleaned


def _validate_utc_timestamp(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Timestamp must not be empty.")
    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError(f"Invalid ISO-8601 timestamp: '{value}'") from exc
    if parsed.tzinfo is None:
        raise ValueError("Timestamp must include timezone information (UTC required).")
    return parsed.astimezone(timezone.utc).isoformat()


def _validate_optional_date(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    try:
        parsed = date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError(f"Invalid ISO date (expected YYYY-MM-DD): '{value}'") from exc
    return parsed.isoformat()


class EntityType(str, Enum):
    BANK = "Bank"
    NBFC = "NBFC"
    INSURANCE_COMPANY = "Insurance Company"
    SECURITIES_INTERMEDIARY = "Securities Intermediary"
    OTHER_REGULATED_ENTITY = "Other Regulated Entity"


class Authority(str, Enum):
    RBI = "RBI"
    SEBI = "SEBI"
    IRDAI = "IRDAI"
    MEITY = "MeitY"
    OTHER = "Other"


class DocumentStatus(str, Enum):
    UPLOADED = "Uploaded"
    PROCESSING = "Processing"
    PROCESSED = "Processed"
    FAILED = "Failed"
    ARCHIVED = "Archived"


class ObligationType(str, Enum):
    MANDATORY = "Mandatory"
    ADVISORY = "Advisory"
    PROHIBITION = "Prohibition"
    CONDITIONAL = "Conditional"
    REPORTING = "Reporting"
    PROCEDURAL = "Procedural"
    NON_ACTIONABLE = "Non-Actionable"
    AMBIGUOUS = "Ambiguous"

    @classmethod
    def _missing_(cls, value: object) -> ObligationType | None:
        if not isinstance(value, str):
            return None
        normalized = value.strip().lower()
        alias_map = {
            "mandatory": cls.MANDATORY,
            "mandatory obligation": cls.MANDATORY,
            "advisory": cls.ADVISORY,
            "advisory recommendation": cls.ADVISORY,
            "prohibition": cls.PROHIBITION,
            "conditional": cls.CONDITIONAL,
            "conditional obligation": cls.CONDITIONAL,
            "reporting": cls.REPORTING,
            "reporting / disclosure requirement": cls.REPORTING,
            "reporting/disclosure requirement": cls.REPORTING,
            "disclosure": cls.REPORTING,
            "procedural": cls.PROCEDURAL,
            "procedural requirement": cls.PROCEDURAL,
            "non-actionable": cls.NON_ACTIONABLE,
            "non-actionable statement": cls.NON_ACTIONABLE,
            "non_actionable": cls.NON_ACTIONABLE,
            "ambiguous": cls.AMBIGUOUS,
            "ambiguous / requires review": cls.AMBIGUOUS,
        }
        return alias_map.get(normalized)


class ApplicabilityStatus(str, Enum):
    APPLICABLE = "Applicable"
    NOT_APPLICABLE = "Not Applicable"
    REQUIRES_REVIEW = "Requires Review"
    EXPLICIT = "EXPLICIT"
    INFERRED = "INFERRED"
    UNKNOWN = "UNKNOWN"


class CitationStatus(str, Enum):
    PENDING = "Pending"
    EXACT_MATCH = "Exact Match"
    PROBABLE_MATCH = "Probable Match"
    UNVERIFIED = "Unverified"
    MISSING_CITATION = "Missing Citation"

    @classmethod
    def _missing_(cls, value: object) -> CitationStatus | None:
        if not isinstance(value, str):
            return None
        alias_map = {
            "pending": cls.PENDING,
            "exact_match": cls.EXACT_MATCH,
            "exact match": cls.EXACT_MATCH,
            "probable_match": cls.PROBABLE_MATCH,
            "probable match": cls.PROBABLE_MATCH,
            "unverified": cls.UNVERIFIED,
            "missing_citation": cls.MISSING_CITATION,
            "missing citation": cls.MISSING_CITATION,
        }
        return alias_map.get(value.strip().lower())


class DeadlineType(str, Enum):
    FIXED_DATE = "FIXED_DATE"
    RELATIVE = "RELATIVE"
    RECURRING = "RECURRING"
    ONGOING = "ONGOING"
    EVENT_BASED = "EVENT_BASED"
    NOT_SPECIFIED = "NOT_SPECIFIED"


class PolicySourceType(str, Enum):
    POLICY = "Policy"
    CONTROL = "Control"
    POLICY_UPPER = "POLICY"
    CONTROL_UPPER = "CONTROL"
    PROCEDURE = "PROCEDURE"
    STANDARD = "STANDARD"
    GUIDELINE = "GUIDELINE"
    OTHER = "OTHER"

    @classmethod
    def _missing_(cls, value: object) -> PolicySourceType | None:
        if not isinstance(value, str):
            return None
        cleaned = value.strip()
        for member in cls:
            if member.value.lower() == cleaned.lower():
                return member
        return None


class PolicyStatus(str, Enum):
    ACTIVE = "Active"
    INACTIVE = "Inactive"
    DRAFT = "Draft"
    ARCHIVED = "Archived"


class CoverageStatus(str, Enum):
    FULL = "Full"
    PARTIAL = "Partial"
    NONE = "None"
    MANUAL_CHECK = "Manual Check"
    FULL_COVERAGE = "FULL_COVERAGE"
    PARTIAL_COVERAGE = "PARTIAL_COVERAGE"
    NO_COVERAGE = "NO_COVERAGE"
    UNCLEAR = "UNCLEAR"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class EvidenceVerificationStatus(str, Enum):
    PENDING = "Pending"
    EXACT_MATCH = "EXACT_MATCH"
    PROBABLE_MATCH = "PROBABLE_MATCH"
    UNVERIFIED = "UNVERIFIED"
    MISSING_EVIDENCE = "MISSING_EVIDENCE"


class FindingStatus(str, Enum):
    COMPLIANT = "Compliant"
    PARTIAL = "Partial"
    NON_COMPLIANT = "Non-Compliant"
    NO_POLICY = "No Policy"
    MANUAL_CHECK = "Manual Check"
    NOT_APPLICABLE = "Not Applicable"

    @classmethod
    def _missing_(cls, value: object) -> FindingStatus | None:
        if not isinstance(value, str):
            return None
        alias_map = {
            "compliant": cls.COMPLIANT,
            "partial": cls.PARTIAL,
            "non_compliant": cls.NON_COMPLIANT,
            "non-compliant": cls.NON_COMPLIANT,
            "no_policy": cls.NO_POLICY,
            "no policy": cls.NO_POLICY,
            "manual_check": cls.MANUAL_CHECK,
            "manual check": cls.MANUAL_CHECK,
            "not_applicable": cls.NOT_APPLICABLE,
            "not applicable": cls.NOT_APPLICABLE,
        }
        return alias_map.get(value.strip().lower())


class SeverityLevel(str, Enum):
    CRITICAL = "Critical"
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"

    @classmethod
    def _missing_(cls, value: object) -> SeverityLevel | None:
        if not isinstance(value, str):
            return None
        for member in cls:
            if member.value.lower() == value.strip().lower():
                return member
        return None


class ReviewPriorityLevel(str, Enum):
    URGENT = "URGENT"
    HIGH = "HIGH"
    NORMAL = "NORMAL"
    LOW = "LOW"

    @classmethod
    def _missing_(cls, value: object) -> ReviewPriorityLevel | None:
        if not isinstance(value, str):
            return None
        upper = value.strip().upper()
        for member in cls:
            if member.value == upper:
                return member
        return None


class ReviewState(str, Enum):
    PENDING = "Pending"
    IN_REVIEW = "In Review"
    APPROVED = "Approved"
    REJECTED = "Rejected"
    REQUIRES_REANALYSIS = "Requires Re-analysis"

    @classmethod
    def _missing_(cls, value: object) -> ReviewState | None:
        if not isinstance(value, str):
            return None
        norm = value.strip().lower().replace("_", " ").replace("-", " ")
        alias_map = {
            "pending": cls.PENDING,
            "in review": cls.IN_REVIEW,
            "approved": cls.APPROVED,
            "rejected": cls.REJECTED,
            "requires reanalysis": cls.REQUIRES_REANALYSIS,
            "requires re analysis": cls.REQUIRES_REANALYSIS,
        }
        return alias_map.get(norm)


class ActionReviewState(str, Enum):
    PENDING_REVIEW = "PENDING_REVIEW"
    IN_REVIEW = "IN_REVIEW"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    REVISION_REQUESTED = "REVISION_REQUESTED"

    @classmethod
    def _missing_(cls, value: object) -> ActionReviewState | None:
        if not isinstance(value, str):
            return None
        upper = value.strip().upper().replace(" ", "_").replace("-", "_")
        for member in cls:
            if member.value == upper:
                return member
        return None


class AmendmentReviewState(str, Enum):
    PENDING_REVIEW = "PENDING_REVIEW"
    IN_REVIEW = "IN_REVIEW"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    REVISION_REQUESTED = "REVISION_REQUESTED"

    @classmethod
    def _missing_(cls, value: object) -> AmendmentReviewState | None:
        if not isinstance(value, str):
            return None
        upper = value.strip().upper().replace(" ", "_").replace("-", "_")
        for member in cls:
            if member.value == upper:
                return member
        return None


class ReviewEntityType(str, Enum):
    FINDING = "FINDING"
    ACTION = "ACTION"
    POLICY_AMENDMENT = "POLICY_AMENDMENT"


class ExecutionStatus(str, Enum):
    NOT_STARTED = "NOT_STARTED"
    READY_FOR_EXECUTION = "READY_FOR_EXECUTION"
    IN_PROGRESS = "IN_PROGRESS"
    BLOCKED = "BLOCKED"
    PENDING_EVIDENCE = "PENDING_EVIDENCE"
    EVIDENCE_SUBMITTED = "EVIDENCE_SUBMITTED"
    VERIFICATION_IN_PROGRESS = "VERIFICATION_IN_PROGRESS"
    REWORK_REQUIRED = "REWORK_REQUIRED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class RemediationStatus(str, Enum):
    NOT_STARTED = "NOT_STARTED"
    IN_PROGRESS = "IN_PROGRESS"
    BLOCKED = "BLOCKED"
    PENDING_EVIDENCE = "PENDING_EVIDENCE"
    EVIDENCE_SUBMITTED = "EVIDENCE_SUBMITTED"
    VERIFICATION_IN_PROGRESS = "VERIFICATION_IN_PROGRESS"
    REWORK_REQUIRED = "REWORK_REQUIRED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"

    @classmethod
    def _missing_(cls, value: object) -> RemediationStatus | None:
        if not isinstance(value, str):
            return None
        upper = value.strip().upper().replace(" ", "_").replace("-", "_")
        for member in cls:
            if member.value == upper:
                return member
        return None


class FindingRemediationStatus(str, Enum):
    NOT_STARTED = "NOT_STARTED"
    IN_PROGRESS = "IN_PROGRESS"
    REMEDIATION_COMPLETED = "REMEDIATION_COMPLETED"
    CANCELLED = "CANCELLED"


class RemediationEvidenceType(str, Enum):
    POLICY_DOCUMENT = "POLICY_DOCUMENT"
    UPDATED_PROCEDURE = "UPDATED_PROCEDURE"
    CONTROL_CONFIGURATION = "CONTROL_CONFIGURATION"
    SYSTEM_SCREENSHOT = "SYSTEM_SCREENSHOT"
    SYSTEM_LOG = "SYSTEM_LOG"
    AUDIT_REPORT = "AUDIT_REPORT"
    TRAINING_RECORD = "TRAINING_RECORD"
    APPROVAL_RECORD = "APPROVAL_RECORD"
    PROCESS_DOCUMENTATION = "PROCESS_DOCUMENTATION"
    OTHER = "OTHER"


class RemediationEvidenceStatus(str, Enum):
    SUBMITTED = "SUBMITTED"
    UNDER_REVIEW = "UNDER_REVIEW"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    ADDITIONAL_EVIDENCE_REQUIRED = "ADDITIONAL_EVIDENCE_REQUIRED"


class ClosureOutcome(str, Enum):
    CLOSED_VERIFIED = "CLOSED_VERIFIED"
    REOPENED = "REOPENED"
    CLOSURE_REJECTED = "CLOSURE_REJECTED"


class RemediationEntityType(str, Enum):
    ACTION = "ACTION"
    EVIDENCE = "EVIDENCE"
    BLOCKER = "BLOCKER"
    FINDING = "FINDING"
    POLICY_AMENDMENT_LINK = "POLICY_AMENDMENT_LINK"


class DueDateType(str, Enum):
    REGULATORY_DEADLINE = "REGULATORY_DEADLINE"
    INTERNAL_TARGET = "INTERNAL_TARGET"


class EvidenceType(str, Enum):
    SUPPORTING = "Supporting"
    CONTRADICTORY = "Contradictory"
    REGULATORY = "Regulatory"
    INTERNAL_POLICY = "Internal Policy"
    REGULATORY_SOURCE = "REGULATORY_SOURCE"
    REGULATORY_CLAUSE = "REGULATORY_CLAUSE"
    INTERNAL_POLICY_RECORD = "INTERNAL_POLICY"
    INTERNAL_CONTROL = "INTERNAL_CONTROL"
    MAPPING_ANALYSIS = "MAPPING_ANALYSIS"


class ActionStatus(str, Enum):
    DRAFT = "Draft"
    PENDING_APPROVAL = "Pending Approval"
    APPROVED = "Approved"
    IN_PROGRESS = "In Progress"
    COMPLETED = "Completed"
    OVERDUE = "Overdue"
    REJECTED = "Rejected"


class RemediationType(str, Enum):
    POLICY_UPDATE = "Policy Update"
    CONTROL_IMPLEMENTATION = "Control Implementation"
    PROCESS_CHANGE = "Process Change"
    DOCUMENTATION = "Documentation"
    TRAINING = "Training"
    MONITORING = "Monitoring"
    OTHER = "Other"

    @classmethod
    def _missing_(cls, value: object) -> RemediationType | None:
        if not isinstance(value, str):
            return None
        norm = value.strip().lower().replace("_", " ")
        for member in cls:
            if member.value.lower() == norm:
                return member
        return None


class ActionGenerationStatus(str, Enum):
    DRAFT = "Draft"
    MANUAL_REVIEW_REQUIRED = "Manual Review Required"
    GENERATION_FAILED = "Generation Failed"
    SKIPPED_NOT_APPLICABLE = "Skipped - Not Applicable"
    SKIPPED_COMPLIANT = "Skipped - Compliant"

    @classmethod
    def _missing_(cls, value: object) -> ActionGenerationStatus | None:
        if not isinstance(value, str):
            return None
        norm = value.strip().lower().replace("_", " ")
        alias = {
            "draft": cls.DRAFT,
            "manual review required": cls.MANUAL_REVIEW_REQUIRED,
            "generation failed": cls.GENERATION_FAILED,
            "skipped - not applicable": cls.SKIPPED_NOT_APPLICABLE,
            "skipped not applicable": cls.SKIPPED_NOT_APPLICABLE,
            "skipped - compliant": cls.SKIPPED_COMPLIANT,
            "skipped compliant": cls.SKIPPED_COMPLIANT,
        }
        return alias.get(norm)


class PolicyAmendmentType(str, Enum):
    NEW_POLICY_SECTION = "NEW_POLICY_SECTION"
    ADD_CLAUSE = "ADD_CLAUSE"
    MODIFY_EXISTING_CLAUSE = "MODIFY_EXISTING_CLAUSE"
    CLARIFY_EXISTING_REQUIREMENT = "CLARIFY_EXISTING_REQUIREMENT"
    NO_AMENDMENT_REQUIRED = "NO_AMENDMENT_REQUIRED"
    MANUAL_REVIEW_REQUIRED = "MANUAL_REVIEW_REQUIRED"

    @classmethod
    def _missing_(cls, value: object) -> PolicyAmendmentType | None:
        if not isinstance(value, str):
            return None
        upper = value.strip().upper().replace(" ", "_").replace("-", "_")
        for member in cls:
            if member.value == upper:
                return member
        return None


class AmendmentGenerationStatus(str, Enum):
    DRAFT = "Draft"
    MANUAL_REVIEW_REQUIRED = "Manual Review Required"
    GENERATION_FAILED = "Generation Failed"
    NO_AMENDMENT_REQUIRED = "No Amendment Required"

    @classmethod
    def _missing_(cls, value: object) -> AmendmentGenerationStatus | None:
        if not isinstance(value, str):
            return None
        norm = value.strip().lower().replace("_", " ")
        for member in cls:
            if member.value.lower() == norm:
                return member
        return None


class ReviewDecision(str, Enum):
    START_REVIEW = "Start Review"
    APPROVE = "Approve"
    EDIT = "Edit"
    REJECT = "Reject"
    REQUEST_REANALYSIS = "Request Re-analysis"
    REQUEST_REVISION = "Request Revision"
    MARK_REANALYSIS_COMPLETED = "Mark Reanalysis Completed"

    @classmethod
    def _missing_(cls, value: object) -> ReviewDecision | None:
        if not isinstance(value, str):
            return None
        norm = value.strip().lower().replace("_", " ").replace("-", " ")
        alias_map = {
            "start review": cls.START_REVIEW,
            "approve": cls.APPROVE,
            "edit": cls.EDIT,
            "reject": cls.REJECT,
            "request reanalysis": cls.REQUEST_REANALYSIS,
            "request re analysis": cls.REQUEST_REANALYSIS,
            "request revision": cls.REQUEST_REVISION,
            "mark reanalysis completed": cls.MARK_REANALYSIS_COMPLETED,
        }
        return alias_map.get(norm)


class PipelineRunStatus(str, Enum):
    RUNNING = "Running"
    COMPLETED = "Completed"
    PARTIALLY_COMPLETED = "Partially Completed"
    FAILED = "Failed"

    @classmethod
    def _missing_(cls, value: object) -> PipelineRunStatus | None:
        if not isinstance(value, str):
            return None
        alias_map = {
            "running": cls.RUNNING,
            "completed": cls.COMPLETED,
            "partially_completed": cls.PARTIALLY_COMPLETED,
            "partially completed": cls.PARTIALLY_COMPLETED,
            "failed": cls.FAILED,
        }
        return alias_map.get(value.strip().lower())


class _CreateSchemaBase(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class _RecordSchemaBase(BaseModel):
    model_config = ConfigDict(from_attributes=True, str_strip_whitespace=True)


# ---------------------------------------------------------------------------
# A. Organizations
# ---------------------------------------------------------------------------


class OrganizationCreate(_CreateSchemaBase):
    id: str = Field(default_factory=generate_uuid)
    name: str
    entity_type: EntityType
    industry: str | None = None
    regulatory_jurisdictions: list[str] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        return _validate_uuid_str(v)

    @field_validator("name")
    @classmethod
    def _check_name(cls, v: str) -> str:
        return _validate_non_empty_str(v)

    @field_validator("regulatory_jurisdictions")
    @classmethod
    def _check_jurisdictions(cls, v: list[str]) -> list[str]:
        return [_validate_non_empty_str(item) for item in v]


class OrganizationRecord(_RecordSchemaBase):
    id: str
    name: str
    entity_type: EntityType
    industry: str | None = None
    regulatory_jurisdictions: list[str] = Field(default_factory=list)
    created_at: str
    updated_at: str

    @field_validator("regulatory_jurisdictions", mode="before")
    @classmethod
    def _parse_jurisdictions(cls, v: Any) -> list[str]:
        if v is None:
            return []
        if isinstance(v, str):
            parsed = json.loads(v)
            if not isinstance(parsed, list):
                raise ValueError("regulatory_jurisdictions JSON must be an array.")
            return [str(item) for item in parsed]
        if isinstance(v, list):
            return [str(item) for item in v]
        raise ValueError("Invalid regulatory_jurisdictions value.")


# ---------------------------------------------------------------------------
# B. Documents & C. Document Versions
# ---------------------------------------------------------------------------


class DocumentCreate(_CreateSchemaBase):
    id: str = Field(default_factory=generate_uuid)
    title: str
    authority: Authority
    document_type: str | None = None
    reference_number: str | None = None
    publication_date: str | None = None
    effective_date: str | None = None
    source_url: str | None = None
    file_name: str
    file_path: str
    file_hash: str | None = None
    version_number: int = Field(default=1, ge=1)
    status: DocumentStatus = DocumentStatus.UPLOADED

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        return _validate_uuid_str(v)

    @field_validator("title", "file_name", "file_path")
    @classmethod
    def _check_required(cls, v: str) -> str:
        return _validate_non_empty_str(v)

    @field_validator("publication_date", "effective_date")
    @classmethod
    def _check_dates(cls, v: str | None) -> str | None:
        return _validate_optional_date(v)


class DocumentRecord(_RecordSchemaBase):
    id: str
    title: str
    authority: Authority
    document_type: str | None = None
    reference_number: str | None = None
    publication_date: str | None = None
    effective_date: str | None = None
    source_url: str | None = None
    file_name: str
    file_path: str
    file_hash: str | None = None
    version_number: int
    status: DocumentStatus
    uploaded_at: str
    updated_at: str


class DocumentVersionCreate(_CreateSchemaBase):
    id: str = Field(default_factory=generate_uuid)
    document_id: str
    version_number: int = Field(ge=1)
    file_path: str
    file_hash: str | None = None
    change_description: str | None = None

    @field_validator("id", "document_id")
    @classmethod
    def _check_uuids(cls, v: str) -> str:
        return _validate_uuid_str(v)

    @field_validator("file_path")
    @classmethod
    def _check_file_path(cls, v: str) -> str:
        return _validate_non_empty_str(v)


class DocumentVersionRecord(_RecordSchemaBase):
    id: str
    document_id: str
    version_number: int
    file_path: str
    file_hash: str | None = None
    uploaded_at: str
    change_description: str | None = None


# ---------------------------------------------------------------------------
# D. Clauses
# ---------------------------------------------------------------------------


class ClauseCreate(_CreateSchemaBase):
    id: str = Field(default_factory=generate_uuid)
    document_id: str
    parent_clause_id: str | None = None
    clause_number: str | None = None
    page_number: int = Field(ge=1)
    end_page: int | None = Field(default=None, ge=1)
    clause_text: str
    normalized_text: str | None = None
    clause_type: str | None = None
    extraction_method: str | None = None
    sequence_order: int = Field(default=0, ge=0)

    @field_validator("id", "document_id")
    @classmethod
    def _check_uuids(cls, v: str) -> str:
        return _validate_uuid_str(v)

    @field_validator("parent_clause_id")
    @classmethod
    def _check_parent_uuid(cls, v: str | None) -> str | None:
        return _validate_uuid_str(v) if v is not None else None

    @field_validator("clause_text")
    @classmethod
    def _check_clause_text(cls, v: str) -> str:
        return _validate_non_empty_str(v)


class ClauseRecord(_RecordSchemaBase):
    id: str
    document_id: str
    parent_clause_id: str | None = None
    clause_number: str | None = None
    page_number: int
    end_page: int | None = None
    clause_text: str
    normalized_text: str | None = None
    clause_type: str | None = None
    extraction_method: str | None = None
    sequence_order: int = 0
    created_at: str


class ClausePageCreate(_CreateSchemaBase):
    id: str = Field(default_factory=generate_uuid)
    clause_id: str
    document_id: str
    page_number: int = Field(ge=1)
    page_text: str

    @field_validator("id", "clause_id", "document_id")
    @classmethod
    def _check_uuids(cls, v: str) -> str:
        return _validate_uuid_str(v)


class ClausePageRecord(_RecordSchemaBase):
    id: str
    clause_id: str
    document_id: str
    page_number: int
    page_text: str
    created_at: str


# ---------------------------------------------------------------------------
# E. Obligations
# ---------------------------------------------------------------------------


class ObligationCreate(_CreateSchemaBase):
    id: str = Field(default_factory=generate_uuid)
    clause_id: str
    requirement: str
    obligation_type: ObligationType
    regulatory_action: str | None = None
    applicable_entity: str | None = None
    applicability_conditions: str | None = None
    applicability_status: ApplicabilityStatus = ApplicabilityStatus.REQUIRES_REVIEW
    deadline_text: str | None = None
    deadline_date: str | None = None
    deadline_type: DeadlineType = DeadlineType.NOT_SPECIFIED
    responsible_function: str | None = None
    source_quote: str
    citation_status: CitationStatus = CitationStatus.PENDING
    citation_match_score: float | None = Field(default=None, ge=0.0, le=1.0)
    source_page_number: int | None = Field(default=None, ge=1)
    ambiguity_flag: bool = False
    ambiguity_reason: str | None = None
    duplicate_flag: bool = False
    duplicate_of: str | None = None
    idempotency_key: str | None = None
    extraction_version: str | None = None

    @field_validator("id", "clause_id")
    @classmethod
    def _check_uuids(cls, v: str) -> str:
        return _validate_uuid_str(v)

    @field_validator("duplicate_of")
    @classmethod
    def _check_duplicate_of(cls, v: str | None) -> str | None:
        return _validate_uuid_str(v) if v is not None else None

    @field_validator("requirement", "source_quote")
    @classmethod
    def _check_required_text(cls, v: str) -> str:
        return _validate_non_empty_str(v)

    @field_validator("deadline_date")
    @classmethod
    def _check_deadline_date(cls, v: str | None) -> str | None:
        return _validate_optional_date(v)

    @field_validator("citation_status")
    @classmethod
    def _enforce_pending_citation_on_insert(cls, v: CitationStatus) -> CitationStatus:
        if v != CitationStatus.PENDING:
            raise ValueError(
                "Citation status must be 'Pending' during initial obligation insertion; "
                "verification occurs in a dedicated step."
            )
        return v


class ObligationRecord(_RecordSchemaBase):
    id: str
    clause_id: str
    requirement: str
    obligation_type: ObligationType
    regulatory_action: str | None = None
    applicable_entity: str | None = None
    applicability_conditions: str | None = None
    applicability_status: ApplicabilityStatus
    deadline_text: str | None = None
    deadline_date: str | None = None
    deadline_type: DeadlineType = DeadlineType.NOT_SPECIFIED
    responsible_function: str | None = None
    source_quote: str
    citation_status: CitationStatus
    citation_match_score: float | None = None
    source_page_number: int | None = None
    ambiguity_flag: bool
    ambiguity_reason: str | None = None
    duplicate_flag: bool = False
    duplicate_of: str | None = None
    idempotency_key: str | None = None
    extraction_version: str | None = None
    created_at: str
    updated_at: str


# ---------------------------------------------------------------------------
# F. Policies & Controls
# ---------------------------------------------------------------------------


class PolicyCreate(_CreateSchemaBase):
    id: str = Field(default_factory=generate_uuid)
    source: str
    source_type: PolicySourceType
    section: str | None = None
    control_id: str | None = None
    title: str | None = None
    text: str
    department: str | None = None
    owner_role: str | None = None
    status: PolicyStatus = PolicyStatus.ACTIVE
    policy_category: str | None = None
    version_number: int = Field(default=1, ge=1)
    is_active_version: bool = True
    effective_date: str | None = None
    last_reviewed_date: str | None = None
    file_name: str | None = None
    file_path: str | None = None
    file_hash: str | None = None
    control_objective: str | None = None
    control_frequency: str | None = None
    evidence_requirements: str | None = None

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        return _validate_uuid_str(v)

    @field_validator("source", "text")
    @classmethod
    def _check_required(cls, v: str) -> str:
        return _validate_non_empty_str(v)

    @field_validator("effective_date", "last_reviewed_date")
    @classmethod
    def _check_dates(cls, v: str | None) -> str | None:
        return _validate_optional_date(v)


class PolicyRecord(_RecordSchemaBase):
    id: str
    source: str
    source_type: PolicySourceType
    section: str | None = None
    control_id: str | None = None
    title: str | None = None
    text: str
    department: str | None = None
    owner_role: str | None = None
    status: PolicyStatus
    policy_category: str | None = None
    version_number: int = 1
    is_active_version: bool = True
    effective_date: str | None = None
    last_reviewed_date: str | None = None
    file_name: str | None = None
    file_path: str | None = None
    file_hash: str | None = None
    control_objective: str | None = None
    control_frequency: str | None = None
    evidence_requirements: str | None = None
    created_at: str
    updated_at: str


class PolicyChunkCreate(_CreateSchemaBase):
    id: str = Field(default_factory=generate_uuid)
    policy_id: str
    chunk_index: int = Field(ge=0)
    section_number: str | None = None
    section_title: str | None = None
    page_number: int | None = Field(default=None, ge=1)
    chunk_text: str
    chunk_hash: str

    @field_validator("id", "policy_id")
    @classmethod
    def _check_uuids(cls, v: str) -> str:
        return _validate_uuid_str(v)

    @field_validator("chunk_text", "chunk_hash")
    @classmethod
    def _check_required(cls, v: str) -> str:
        return _validate_non_empty_str(v)


class PolicyChunkRecord(_RecordSchemaBase):
    id: str
    policy_id: str
    chunk_index: int
    section_number: str | None = None
    section_title: str | None = None
    page_number: int | None = None
    chunk_text: str
    chunk_hash: str
    created_at: str


# ---------------------------------------------------------------------------
# G. Obligation-Policy Mapping
# ---------------------------------------------------------------------------


def _parse_json_str_list(v: Any) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):
        cleaned = v.strip()
        if not cleaned:
            return []
        parsed = json.loads(cleaned)
        if not isinstance(parsed, list):
            raise ValueError("Expected JSON array.")
        return [str(item) for item in parsed]
    if isinstance(v, list):
        return [str(item) for item in v]
    raise ValueError("Expected list or JSON array string.")


class ObligationPolicyMappingCreate(_CreateSchemaBase):
    id: str = Field(default_factory=generate_uuid)
    obligation_id: str
    policy_id: str
    chunk_id: str | None = None
    policy_version: int = Field(default=1, ge=1)
    section_reference: str | None = None
    source_page_number: int | None = Field(default=None, ge=1)
    similarity_score: float | None = Field(default=None, ge=0.0, le=1.0)
    coverage_status: CoverageStatus | None = None
    evidence_quote: str | None = None
    evidence_verification_status: EvidenceVerificationStatus = EvidenceVerificationStatus.PENDING
    evidence_similarity_score: float | None = Field(default=None, ge=0.0, le=1.0)
    mapping_reason: str | None = None
    covered_components: list[str] = Field(default_factory=list)
    uncovered_components: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    conflicting_evidence: list[str] = Field(default_factory=list)
    requires_review: bool = False
    mapping_version: str = "stage6_v1"
    is_current: bool = True

    @field_validator("id", "obligation_id", "policy_id")
    @classmethod
    def _check_uuids(cls, v: str) -> str:
        return _validate_uuid_str(v)

    @field_validator("chunk_id")
    @classmethod
    def _check_chunk_id(cls, v: str | None) -> str | None:
        return _validate_uuid_str(v) if v is not None else None


class ObligationPolicyMappingRecord(_RecordSchemaBase):
    id: str
    obligation_id: str
    policy_id: str
    chunk_id: str | None = None
    policy_version: int = 1
    section_reference: str | None = None
    source_page_number: int | None = None
    similarity_score: float | None = None
    coverage_status: CoverageStatus | None = None
    evidence_quote: str | None = None
    evidence_verification_status: EvidenceVerificationStatus = EvidenceVerificationStatus.PENDING
    evidence_similarity_score: float | None = None
    mapping_reason: str | None = None
    covered_components: list[str] = Field(default_factory=list)
    uncovered_components: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    conflicting_evidence: list[str] = Field(default_factory=list)
    requires_review: bool = False
    mapping_version: str = "stage6_v1"
    is_current: bool = True
    created_at: str
    updated_at: str

    @field_validator(
        "covered_components",
        "uncovered_components",
        "uncertainties",
        "conflicting_evidence",
        mode="before",
    )
    @classmethod
    def _parse_lists(cls, v: Any) -> list[str]:
        return _parse_json_str_list(v)


# ---------------------------------------------------------------------------
# H. Findings & I. Finding Evidence
# ---------------------------------------------------------------------------


def _parse_json_dict_list(v: Any) -> list[dict[str, Any]]:
    if v is None:
        return []
    if isinstance(v, str):
        cleaned = v.strip()
        if not cleaned:
            return []
        parsed = json.loads(cleaned)
        if not isinstance(parsed, list):
            raise ValueError("Expected JSON array of objects.")
        return [dict(item) for item in parsed]
    if isinstance(v, list):
        return [dict(item) for item in v]
    raise ValueError("Expected list or JSON array string.")


class FindingCreate(_CreateSchemaBase):
    id: str = Field(default_factory=generate_uuid)
    obligation_id: str
    status: FindingStatus
    severity: SeverityLevel
    severity_score: int | None = Field(default=None, ge=0, le=100)
    review_priority: int = Field(default=0, ge=0)
    review_priority_level: ReviewPriorityLevel = ReviewPriorityLevel.LOW
    review_state: ReviewState = ReviewState.PENDING
    analysis_summary: str | None = None
    gap_description: str | None = None
    rationale: str | None = None
    applicability_status: str | None = None
    citation_status: str | None = None
    evidence_status: str | None = None
    covered_components: list[str] = Field(default_factory=list)
    missing_requirements: list[str] = Field(default_factory=list)
    partial_requirements: list[str] = Field(default_factory=list)
    decomposed_components: list[dict[str, Any]] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    severity_rationale: str | None = None
    priority_rationale: str | None = None
    ambiguity_flag: bool = False
    analysis_version: str = "stage7_v1"
    is_current: bool = True
    idempotency_key: str | None = None

    @field_validator("id", "obligation_id")
    @classmethod
    def _check_uuids(cls, v: str) -> str:
        return _validate_uuid_str(v)

    @field_validator("review_state")
    @classmethod
    def _enforce_unapproved_on_creation(cls, v: ReviewState) -> ReviewState:
        if v == ReviewState.APPROVED:
            raise ValueError(
                "Newly created findings cannot be automatically approved; "
                "explicit compliance officer approval is required."
            )
        return v


class FindingRecord(_RecordSchemaBase):
    id: str
    obligation_id: str
    status: FindingStatus
    severity: SeverityLevel
    severity_score: int | None = None
    review_priority: int
    review_priority_level: ReviewPriorityLevel = ReviewPriorityLevel.LOW
    review_state: ReviewState
    review_version: int = 1
    reviewed_by: str | None = None
    reviewed_at: str | None = None
    review_comment: str | None = None
    acknowledged_limitations: bool = False
    remediation_status: FindingRemediationStatus = FindingRemediationStatus.NOT_STARTED
    analysis_summary: str | None = None
    gap_description: str | None = None
    rationale: str | None = None
    applicability_status: str | None = None
    citation_status: str | None = None
    evidence_status: str | None = None
    covered_components: list[str] = Field(default_factory=list)
    missing_requirements: list[str] = Field(default_factory=list)
    partial_requirements: list[str] = Field(default_factory=list)
    decomposed_components: list[dict[str, Any]] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    severity_rationale: str | None = None
    priority_rationale: str | None = None
    ambiguity_flag: bool
    analysis_version: str = "stage7_v1"
    is_current: bool = True
    idempotency_key: str | None = None
    created_at: str
    updated_at: str

    @property
    def review_priority_score(self) -> int:
        return self.review_priority

    @field_validator(
        "covered_components",
        "missing_requirements",
        "partial_requirements",
        "contradictions",
        "uncertainties",
        mode="before",
    )
    @classmethod
    def _parse_finding_lists(cls, v: Any) -> list[str]:
        return _parse_json_str_list(v)

    @field_validator("decomposed_components", mode="before")
    @classmethod
    def _parse_decomposed(cls, v: Any) -> list[dict[str, Any]]:
        return _parse_json_dict_list(v)


class FindingEvidenceCreate(_CreateSchemaBase):
    id: str = Field(default_factory=generate_uuid)
    finding_id: str
    mapping_id: str | None = None
    evidence_type: EvidenceType
    source_id: str | None = None
    source_reference: str | None = None
    evidence_text: str
    evidence_source: str | None = None
    verification_status: str | None = None
    page_number: int | None = Field(default=None, ge=1)
    relevance_score: float | None = Field(default=None, ge=0.0, le=1.0)

    @field_validator("id", "finding_id")
    @classmethod
    def _check_uuids(cls, v: str) -> str:
        return _validate_uuid_str(v)

    @field_validator("mapping_id")
    @classmethod
    def _check_mapping_id(cls, v: str | None) -> str | None:
        return _validate_uuid_str(v) if v is not None else None

    @field_validator("evidence_text")
    @classmethod
    def _check_evidence_text(cls, v: str) -> str:
        return _validate_non_empty_str(v)


class FindingEvidenceRecord(_RecordSchemaBase):
    id: str
    finding_id: str
    mapping_id: str | None = None
    evidence_type: EvidenceType
    source_id: str | None = None
    source_reference: str | None = None
    evidence_text: str
    evidence_source: str | None = None
    verification_status: str | None = None
    page_number: int | None = None
    relevance_score: float | None = None
    created_at: str


# ---------------------------------------------------------------------------
# J. Corrective Actions
# ---------------------------------------------------------------------------


class ActionCreate(_CreateSchemaBase):
    id: str = Field(default_factory=generate_uuid)
    finding_id: str
    action_title: str | None = None
    action_description: str
    action_reason: str | None = None
    remediation_type: RemediationType | None = None
    department: str | None = None
    owner_role: str | None = None
    assigned_owner: str | None = None
    priority: str | None = None
    regulatory_deadline: str | None = None
    suggested_due_date: str | None = None
    approved_due_date: str | None = None
    due_date_basis: str | None = None
    dependencies: list[str] = Field(default_factory=list)
    verification_criteria: str | None = None
    source_obligation_ids: list[str] = Field(default_factory=list)
    source_policy_ids: list[str] = Field(default_factory=list)
    action_status: ActionStatus = ActionStatus.DRAFT
    generation_status: ActionGenerationStatus = ActionGenerationStatus.DRAFT
    manual_review_reason: str | None = None
    generation_summary: str | None = None
    assumptions: list[str] = Field(default_factory=list)
    draft_amendment: str | None = None
    approved_amendment: str | None = None
    generation_version: str = "stage8_v1"
    is_current: bool = True
    idempotency_key: str | None = None
    created_by_stage: str = "ACTION_GENERATION"

    @field_validator("id", "finding_id")
    @classmethod
    def _check_uuids(cls, v: str) -> str:
        return _validate_uuid_str(v)

    @field_validator("action_description")
    @classmethod
    def _check_description(cls, v: str) -> str:
        return _validate_non_empty_str(v)

    @field_validator("suggested_due_date", "approved_due_date", "regulatory_deadline")
    @classmethod
    def _check_dates(cls, v: str | None) -> str | None:
        return _validate_optional_date(v)

    @field_validator("approved_due_date")
    @classmethod
    def _disallow_auto_approved_date_on_draft(cls, v: str | None) -> str | None:
        if v is not None:
            raise ValueError(
                "approved_due_date cannot be set during initial action creation; "
                "use suggested_due_date for AI proposals."
            )
        return v

    @field_validator("assigned_owner")
    @classmethod
    def _disallow_assigned_owner_on_ai_creation(cls, v: str | None) -> str | None:
        if v is not None and v.strip():
            raise ValueError(
                "assigned_owner must remain null during action generation until assigned by an officer."
            )
        return None

    @field_validator("action_status")
    @classmethod
    def _disallow_auto_approved_status(cls, v: ActionStatus) -> ActionStatus:
        if v in {ActionStatus.APPROVED, ActionStatus.COMPLETED, ActionStatus.IN_PROGRESS}:
            raise ValueError(
                "Newly created actions cannot be auto-approved or marked completed."
            )
        return v


class ActionRecord(_RecordSchemaBase):
    id: str
    finding_id: str
    action_title: str | None = None
    action_description: str
    action_reason: str | None = None
    remediation_type: RemediationType | None = None
    department: str | None = None
    owner_role: str | None = None
    assigned_owner: str | None = None
    priority: str | None = None
    regulatory_deadline: str | None = None
    suggested_due_date: str | None = None
    approved_due_date: str | None = None
    due_date_basis: str | None = None
    dependencies: list[str] = Field(default_factory=list)
    verification_criteria: str | None = None
    source_obligation_ids: list[str] = Field(default_factory=list)
    source_policy_ids: list[str] = Field(default_factory=list)
    action_status: ActionStatus
    review_state: ActionReviewState = ActionReviewState.PENDING_REVIEW
    review_version: int = 1
    execution_status: ExecutionStatus = ExecutionStatus.NOT_STARTED
    remediation_status: RemediationStatus = RemediationStatus.NOT_STARTED
    progress_percentage: int = Field(default=0, ge=0, le=100)
    started_at: str | None = None
    expected_completion_date: str | None = None
    actual_completion_date: str | None = None
    last_progress_update: str | None = None
    implementation_notes: str | None = None
    blocker_summary: str | None = None
    assigned_department: str | None = None
    assigned_role: str | None = None
    assigned_display_name: str | None = None
    assigned_by: str | None = None
    assigned_at: str | None = None
    assignment_notes: str | None = None
    assignment_version: int = 1
    remediation_version: int = 1
    remediation_due_date: str | None = None
    due_date_change_reason: str | None = None
    closure_decision: ClosureOutcome | None = None
    closure_verification_summary: str | None = None
    closure_notes: str | None = None
    closed_by: str | None = None
    closed_at: str | None = None
    updated_policy_document_id: str | None = None
    linked_amendment_id: str | None = None
    amendment_verified_by: str | None = None
    amendment_verified_at: str | None = None
    amendment_verification_notes: str | None = None
    approved_action_title: str | None = None
    approved_action_description: str | None = None
    approved_department: str | None = None
    approved_owner_role: str | None = None
    approved_due_date_type: DueDateType | None = None
    approved_verification_criteria: str | None = None
    reviewed_by: str | None = None
    reviewed_at: str | None = None
    review_comment: str | None = None
    generation_status: ActionGenerationStatus = ActionGenerationStatus.DRAFT
    manual_review_reason: str | None = None
    generation_summary: str | None = None
    assumptions: list[str] = Field(default_factory=list)
    draft_amendment: str | None = None
    approved_amendment: str | None = None
    generation_version: str = "stage8_v1"
    is_current: bool = True
    idempotency_key: str | None = None
    created_by_stage: str = "ACTION_GENERATION"
    created_at: str
    updated_at: str

    @field_validator(
        "dependencies",
        "source_obligation_ids",
        "source_policy_ids",
        "assumptions",
        mode="before",
    )
    @classmethod
    def _parse_action_lists(cls, v: Any) -> list[str]:
        return _parse_json_str_list(v)


class PolicyAmendmentDraftCreate(_CreateSchemaBase):
    id: str = Field(default_factory=generate_uuid)
    finding_id: str
    action_id: str | None = None
    target_policy_id: str | None = None
    amendment_title: str
    amendment_type: PolicyAmendmentType
    target_section: str | None = None
    existing_wording: str | None = None
    proposed_wording: str | None = None
    amendment_rationale: str
    regulatory_reference: str | None = None
    evidence_references: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    review_notes: str | None = None
    generation_status: AmendmentGenerationStatus = AmendmentGenerationStatus.DRAFT
    review_state: AmendmentReviewState = AmendmentReviewState.PENDING_REVIEW
    review_version: int = 1
    approved_amendment_title: str | None = None
    approved_target_section: str | None = None
    approved_wording: str | None = None
    reviewer_comments: str | None = None
    reviewed_by: str | None = None
    reviewed_at: str | None = None
    generation_version: str = "stage8_v1"
    is_current: bool = True
    idempotency_key: str | None = None

    @field_validator("id", "finding_id")
    @classmethod
    def _check_required_uuids(cls, v: str) -> str:
        return _validate_uuid_str(v)

    @field_validator("action_id", "target_policy_id")
    @classmethod
    def _check_optional_uuids(cls, v: str | None) -> str | None:
        return _validate_uuid_str(v) if v is not None else None

    @field_validator("amendment_title", "amendment_rationale")
    @classmethod
    def _check_non_empty(cls, v: str) -> str:
        return _validate_non_empty_str(v)


class PolicyAmendmentDraftRecord(_RecordSchemaBase):
    id: str
    finding_id: str
    action_id: str | None = None
    target_policy_id: str | None = None
    amendment_title: str
    amendment_type: PolicyAmendmentType
    target_section: str | None = None
    existing_wording: str | None = None
    proposed_wording: str | None = None
    amendment_rationale: str
    regulatory_reference: str | None = None
    evidence_references: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    review_notes: str | None = None
    generation_status: AmendmentGenerationStatus = AmendmentGenerationStatus.DRAFT
    review_state: AmendmentReviewState = AmendmentReviewState.PENDING_REVIEW
    review_version: int = 1
    approved_amendment_title: str | None = None
    approved_target_section: str | None = None
    approved_wording: str | None = None
    reviewer_comments: str | None = None
    reviewed_by: str | None = None
    reviewed_at: str | None = None
    generation_version: str = "stage8_v1"
    is_current: bool = True
    idempotency_key: str | None = None
    created_at: str
    updated_at: str

    @field_validator("evidence_references", "assumptions", mode="before")
    @classmethod
    def _parse_amendment_lists(cls, v: Any) -> list[str]:
        return _parse_json_str_list(v)


# ---------------------------------------------------------------------------
# K. Review Events (Append-only Audit History)
# ---------------------------------------------------------------------------


class ReviewEventCreate(_CreateSchemaBase):
    id: str = Field(default_factory=generate_uuid)
    entity_type: ReviewEntityType = ReviewEntityType.FINDING
    entity_id: str | None = None
    finding_id: str | None = None
    event_type: str = "REVIEW_DECISION"
    reviewer_id: str
    reviewer_display_name: str | None = None
    is_demo_identity: bool = False
    decision: ReviewDecision
    previous_state: str | None = None
    new_state: str | None = None
    old_value: str | None = None
    new_value: str | None = None
    comment: str | None = None
    generation_version: str | None = None
    timestamp: str = Field(default_factory=utc_now_iso)

    @field_validator("id")
    @classmethod
    def _check_id_uuid(cls, v: str) -> str:
        return _validate_uuid_str(v)

    @field_validator("entity_id", "finding_id")
    @classmethod
    def _check_optional_uuids(cls, v: str | None) -> str | None:
        return _validate_uuid_str(v) if v is not None else None

    @field_validator("previous_state", "new_state", mode="before")
    @classmethod
    def _normalize_state_str(cls, v: Any) -> str | None:
        if v is None:
            return None
        if isinstance(v, Enum):
            return str(v.value)
        return str(v)

    @field_validator("reviewer_id", "event_type")
    @classmethod
    def _check_non_empty_meta(cls, v: str) -> str:
        return _validate_non_empty_str(v)

    @field_validator("timestamp")
    @classmethod
    def _check_timestamp(cls, v: str) -> str:
        return _validate_utc_timestamp(v)

    @model_validator(mode="after")
    def _resolve_entity_target(self) -> ReviewEventCreate:
        if self.entity_id is None:
            if self.entity_type == ReviewEntityType.FINDING and self.finding_id is not None:
                self.entity_id = self.finding_id
            else:
                raise ValueError("entity_id is required (or finding_id when entity_type is FINDING).")
        if self.entity_type == ReviewEntityType.FINDING and self.finding_id is None:
            self.finding_id = self.entity_id
        return self


class ReviewEventRecord(_RecordSchemaBase):
    id: str
    entity_type: ReviewEntityType = ReviewEntityType.FINDING
    entity_id: str
    finding_id: str | None = None
    event_type: str = "REVIEW_DECISION"
    reviewer_id: str
    reviewer_display_name: str | None = None
    is_demo_identity: bool = False
    decision: ReviewDecision
    previous_state: str | None = None
    new_state: str | None = None
    old_value: str | None = None
    new_value: str | None = None
    comment: str | None = None
    generation_version: str | None = None
    timestamp: str


class ReviewerIdentity(_CreateSchemaBase):
    reviewer_id: str
    display_name: str
    role: str = "COMPLIANCE_REVIEWER"
    is_demo_identity: bool = True
    identity_mode: str = "DEMO_MODE"

    @field_validator("reviewer_id", "display_name", "role")
    @classmethod
    def _check_identity_fields(cls, v: str) -> str:
        return _validate_non_empty_str(v)


class ApprovedActionData(_CreateSchemaBase):
    approved_action_title: str | None = None
    approved_action_description: str | None = None
    approved_department: str | None = None
    approved_owner_role: str | None = None
    approved_due_date: str | None = None
    approved_due_date_type: DueDateType | None = None
    approved_verification_criteria: str | None = None

    @field_validator("approved_due_date")
    @classmethod
    def _check_approved_due_date(cls, v: str | None) -> str | None:
        return _validate_optional_date(v)


class ApprovedAmendmentData(_CreateSchemaBase):
    approved_amendment_title: str | None = None
    approved_target_section: str | None = None
    approved_wording: str | None = None
    reviewer_comments: str | None = None


class ReviewDecisionRequest(_CreateSchemaBase):
    entity_type: ReviewEntityType
    entity_id: str
    decision: ReviewDecision
    comment: str | None = None
    expected_review_version: int = Field(ge=1)
    acknowledge_limitations: bool = False
    approved_action_data: ApprovedActionData | None = None
    approved_amendment_data: ApprovedAmendmentData | None = None

    @field_validator("entity_id")
    @classmethod
    def _check_entity_uuid(cls, v: str) -> str:
        return _validate_uuid_str(v)


class ReviewTransactionResult(_RecordSchemaBase):
    entity_type: ReviewEntityType
    entity_id: str
    finding_id: str | None = None
    previous_state: str
    new_state: str
    new_review_version: int
    review_event: ReviewEventRecord


# ---------------------------------------------------------------------------
# L. Remediation Tracking, Evidence & Closure (Stage 10)
# ---------------------------------------------------------------------------


class RemediationBlockerRecord(_RecordSchemaBase):
    id: str
    action_id: str
    blocker_description: str
    blocker_reason: str
    identified_at: str
    expected_resolution_date: str | None = None
    is_resolved: bool = False
    resolution_description: str | None = None
    resolved_by: str | None = None
    resolved_at: str | None = None
    created_by: str
    created_at: str


class RemediationEvidenceCreate(_CreateSchemaBase):
    id: str = Field(default_factory=generate_uuid)
    action_id: str
    finding_id: str
    linked_amendment_id: str | None = None
    linked_policy_id: str | None = None
    evidence_type: RemediationEvidenceType
    title: str
    description: str
    original_file_name: str
    stored_file_name: str
    file_path: str
    file_hash: str
    mime_type: str
    file_size: int = Field(gt=0)
    submitted_by: str
    submitted_at: str = Field(default_factory=utc_now_iso)
    evidence_status: RemediationEvidenceStatus = RemediationEvidenceStatus.SUBMITTED

    @field_validator("id", "action_id", "finding_id")
    @classmethod
    def _check_required_uuids(cls, v: str) -> str:
        return _validate_uuid_str(v)

    @field_validator("linked_amendment_id", "linked_policy_id")
    @classmethod
    def _check_opt_uuids(cls, v: str | None) -> str | None:
        return _validate_uuid_str(v) if v is not None else None

    @field_validator("evidence_status")
    @classmethod
    def _enforce_submitted_on_creation(
        cls, v: RemediationEvidenceStatus
    ) -> RemediationEvidenceStatus:
        if v != RemediationEvidenceStatus.SUBMITTED:
            raise ValueError(
                "Newly uploaded evidence must start in SUBMITTED state; human verification is required."
            )
        return v


class RemediationEvidenceRecord(_RecordSchemaBase):
    id: str
    action_id: str
    finding_id: str
    linked_amendment_id: str | None = None
    linked_policy_id: str | None = None
    evidence_type: RemediationEvidenceType
    title: str
    description: str
    original_file_name: str
    stored_file_name: str
    file_path: str
    file_hash: str
    mime_type: str
    file_size: int
    submitted_by: str
    submitted_at: str
    evidence_status: RemediationEvidenceStatus
    evidence_version: int = 1
    verification_notes: str | None = None
    verified_by: str | None = None
    verified_at: str | None = None
    created_at: str
    updated_at: str


class EvidenceActionLinkRecord(_RecordSchemaBase):
    id: str
    evidence_id: str
    action_id: str
    relationship_description: str | None = None
    created_by: str
    created_at: str


class RemediationEventCreate(_CreateSchemaBase):
    id: str = Field(default_factory=generate_uuid)
    entity_type: RemediationEntityType
    entity_id: str
    action_id: str | None = None
    finding_id: str | None = None
    event_type: str
    previous_status: str | None = None
    new_status: str | None = None
    old_value: str | None = None
    new_value: str | None = None
    actor_id: str
    actor_display_name: str | None = None
    is_demo_identity: bool = False
    comment: str | None = None
    created_at: str = Field(default_factory=utc_now_iso)

    @field_validator("id", "entity_id")
    @classmethod
    def _check_uuids(cls, v: str) -> str:
        return _validate_uuid_str(v)

    @field_validator("action_id", "finding_id")
    @classmethod
    def _check_optional_links(cls, v: str | None) -> str | None:
        return _validate_uuid_str(v) if v is not None else None


class RemediationEventRecord(_RecordSchemaBase):
    id: str
    entity_type: RemediationEntityType
    entity_id: str
    action_id: str | None = None
    finding_id: str | None = None
    event_type: str
    previous_status: str | None = None
    new_status: str | None = None
    old_value: str | None = None
    new_value: str | None = None
    actor_id: str
    actor_display_name: str | None = None
    is_demo_identity: bool = False
    comment: str | None = None
    created_at: str


class RemediationUpdate(_CreateSchemaBase):
    action_id: str
    new_status: RemediationStatus
    progress_percentage: int | None = Field(default=None, ge=0, le=100)
    implementation_notes: str | None = None
    blocker_description: str | None = None
    blocker_reason: str | None = None
    expected_completion_date: str | None = None
    expected_remediation_version: int | None = Field(default=None, ge=1)
    comment: str | None = None

    @field_validator("action_id")
    @classmethod
    def _check_action_uuid(cls, v: str) -> str:
        return _validate_uuid_str(v)

    @field_validator("expected_completion_date")
    @classmethod
    def _check_exp_date(cls, v: str | None) -> str | None:
        return _validate_optional_date(v)


class AssignmentRequest(_CreateSchemaBase):
    action_id: str
    assigned_department: str | None = None
    assigned_role: str | None = None
    assigned_owner: str | None = None
    assigned_display_name: str | None = None
    assignment_notes: str | None = None
    reason: str | None = None
    expected_assignment_version: int | None = Field(default=None, ge=1)

    @field_validator("action_id")
    @classmethod
    def _check_action_uuid(cls, v: str) -> str:
        return _validate_uuid_str(v)


class DueDateUpdateRequest(_CreateSchemaBase):
    action_id: str
    new_due_date: str
    reason: str
    expected_remediation_version: int | None = Field(default=None, ge=1)

    @field_validator("action_id")
    @classmethod
    def _check_action_uuid(cls, v: str) -> str:
        return _validate_uuid_str(v)

    @field_validator("new_due_date")
    @classmethod
    def _check_due_date(cls, v: str) -> str:
        parsed = _validate_optional_date(v)
        if parsed is None:
            raise ValueError("new_due_date is required.")
        return parsed


class EvidenceSubmission(_CreateSchemaBase):
    action_id: str
    evidence_type: RemediationEvidenceType
    title: str
    description: str
    file_name: str
    file_hash: str
    mime_type: str
    file_size: int = Field(gt=0)
    submitted_by: str
    linked_amendment_id: str | None = None
    linked_policy_id: str | None = None

    @field_validator("action_id")
    @classmethod
    def _check_action_uuid(cls, v: str) -> str:
        return _validate_uuid_str(v)


class EvidenceVerificationDecision(_CreateSchemaBase):
    evidence_id: str
    decision: RemediationEvidenceStatus
    reviewer_id: str
    verification_notes: str | None = None
    comment: str | None = None
    expected_evidence_version: int | None = Field(default=None, ge=1)

    @field_validator("evidence_id")
    @classmethod
    def _check_ev_uuid(cls, v: str) -> str:
        return _validate_uuid_str(v)


class ClosureDecision(_CreateSchemaBase):
    action_id: str
    decision: ClosureOutcome
    reviewer_id: str
    verification_summary: str
    accepted_evidence_ids: list[str] = Field(default_factory=list)
    actual_completion_date: str | None = None
    closure_comment: str
    expected_remediation_version: int | None = Field(default=None, ge=1)

    @field_validator("action_id")
    @classmethod
    def _check_action_uuid(cls, v: str) -> str:
        return _validate_uuid_str(v)

    @field_validator("actual_completion_date")
    @classmethod
    def _check_actual_date(cls, v: str | None) -> str | None:
        return _validate_optional_date(v)


# ---------------------------------------------------------------------------
# L. Pipeline Runs
# ---------------------------------------------------------------------------


class PipelineRunCreate(_CreateSchemaBase):
    id: str = Field(default_factory=generate_uuid)
    document_id: str
    stage: str
    status: PipelineRunStatus = PipelineRunStatus.RUNNING
    started_at: str = Field(default_factory=utc_now_iso)
    completed_at: str | None = None
    error_message: str | None = None
    records_processed: int = Field(default=0, ge=0)
    clauses_processed: int = Field(default=0, ge=0)
    obligations_extracted: int = Field(default=0, ge=0)
    exact_citations: int = Field(default=0, ge=0)
    probable_citations: int = Field(default=0, ge=0)
    unverified_citations: int = Field(default=0, ge=0)
    ambiguous_obligations: int = Field(default=0, ge=0)
    details_json: str | None = None

    @field_validator("id", "document_id")
    @classmethod
    def _check_uuids(cls, v: str) -> str:
        return _validate_uuid_str(v)

    @field_validator("stage")
    @classmethod
    def _check_stage(cls, v: str) -> str:
        return _validate_non_empty_str(v)

    @field_validator("started_at")
    @classmethod
    def _check_started_at(cls, v: str) -> str:
        return _validate_utc_timestamp(v)

    @field_validator("completed_at")
    @classmethod
    def _check_completed_at(cls, v: str | None) -> str | None:
        return _validate_utc_timestamp(v) if v is not None else None


class PipelineRunRecord(_RecordSchemaBase):
    id: str
    document_id: str
    stage: str
    status: PipelineRunStatus
    started_at: str
    completed_at: str | None = None
    error_message: str | None = None
    records_processed: int
    clauses_processed: int = 0
    obligations_extracted: int = 0
    exact_citations: int = 0
    probable_citations: int = 0
    unverified_citations: int = 0
    ambiguous_obligations: int = 0
    details_json: str | None = None
