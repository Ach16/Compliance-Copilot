"""Stage 10 evidence collection, file validation, safe storage, and verification workflow."""

from __future__ import annotations

import io
import json
import mimetypes
import re
import shutil
import zipfile
from pathlib import Path

from config.settings import get_settings
from core.review_workflow import ensure_reviewer_authorized, get_demo_reviewer_identity
from database.repositories import actions as action_repo
from database.repositories import remediation_evidence as rem_evidence_repo
from database.schemas import (
    ActionReviewState,
    EvidenceActionLinkRecord,
    EvidenceVerificationDecision,
    RemediationEvidenceStatus,
    RemediationEntityType,
    RemediationEventCreate,
    RemediationEventRecord,
    RemediationEvidenceCreate,
    RemediationEvidenceRecord,
    RemediationEvidenceType,
    RemediationStatus,
    ReviewerIdentity,
    generate_uuid,
)
from utils.date_utils import utc_now_iso
from utils.exceptions import DatabaseError, DuplicateEvidenceError, ValidationError
from utils.file_utils import calculate_sha256_bytes, calculate_sha256_file, ensure_directory
from utils.logger import get_logger

logger = get_logger("core.evidence_management")

ALLOWED_EVIDENCE_EXTENSIONS = {
    ".pdf": {"application/pdf"},
    ".docx": {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/zip",
    },
    ".xlsx": {
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/zip",
    },
    ".txt": {"text/plain"},
    ".csv": {"text/csv", "application/csv", "text/plain"},
    ".png": {"image/png"},
    ".jpg": {"image/jpeg"},
    ".jpeg": {"image/jpeg"},
}

DISALLOWED_EXECUTABLE_EXTENSIONS = {
    ".exe",
    ".bat",
    ".cmd",
    ".ps1",
    ".sh",
    ".js",
    ".py",
    ".msi",
    ".vbs",
    ".zip",
    ".tar",
    ".gz",
    ".rar",
    ".7z",
    ".dll",
}

_EVIDENCE_VERIFICATION_TRANSITIONS: dict[
    tuple[RemediationEvidenceStatus, RemediationEvidenceStatus], bool
] = {
    (RemediationEvidenceStatus.SUBMITTED, RemediationEvidenceStatus.UNDER_REVIEW): True,
    (RemediationEvidenceStatus.SUBMITTED, RemediationEvidenceStatus.ACCEPTED): True,
    (RemediationEvidenceStatus.SUBMITTED, RemediationEvidenceStatus.REJECTED): True,
    (
        RemediationEvidenceStatus.SUBMITTED,
        RemediationEvidenceStatus.ADDITIONAL_EVIDENCE_REQUIRED,
    ): True,
    (RemediationEvidenceStatus.UNDER_REVIEW, RemediationEvidenceStatus.ACCEPTED): True,
    (RemediationEvidenceStatus.UNDER_REVIEW, RemediationEvidenceStatus.REJECTED): True,
    (
        RemediationEvidenceStatus.UNDER_REVIEW,
        RemediationEvidenceStatus.ADDITIONAL_EVIDENCE_REQUIRED,
    ): True,
    (
        RemediationEvidenceStatus.ADDITIONAL_EVIDENCE_REQUIRED,
        RemediationEvidenceStatus.UNDER_REVIEW,
    ): True,
    (
        RemediationEvidenceStatus.ADDITIONAL_EVIDENCE_REQUIRED,
        RemediationEvidenceStatus.ACCEPTED,
    ): True,
    (
        RemediationEvidenceStatus.ADDITIONAL_EVIDENCE_REQUIRED,
        RemediationEvidenceStatus.REJECTED,
    ): True,
}


def sanitize_evidence_filename(original_filename: str) -> tuple[str, str]:
    """Validate and sanitize an uploaded evidence filename against traversal and unsafe types."""
    if not original_filename or not original_filename.strip():
        raise ValidationError("Evidence filename cannot be empty.")

    raw = original_filename.strip()
    if ".." in raw.replace("\\", "/").split("/"):
        raise ValidationError("Unsafe path traversal reference detected in evidence filename.")
    if "\\" in raw or "/" in raw:
        # Reject explicit directory paths rather than silently accepting disguised traversal
        if raw.startswith(("/", "\\")) or ":" in raw or ".." in raw:
            raise ValidationError("Unsafe directory path detected in evidence filename.")
    base = Path(raw.replace("\\", "/")).name.strip()
    if not base or base in {".", ".."}:
        raise ValidationError("Evidence filename cannot be empty or a traversal segment.")

    suffix = Path(base).suffix.lower()
    if suffix in DISALLOWED_EXECUTABLE_EXTENSIONS:
        raise ValidationError(
            f"Unsupported or potentially unsafe file format '{suffix}' is not permitted."
        )
    if suffix not in ALLOWED_EVIDENCE_EXTENSIONS:
        raise ValidationError(
            f"Unsupported evidence extension '{suffix}'. Allowed formats: {sorted(ALLOWED_EVIDENCE_EXTENSIONS)}."
        )

    stem_raw = Path(base).stem
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem_raw).strip("._") or "evidence"
    return f"{safe_stem}{suffix}", suffix


def _infer_or_validate_mime(suffix: str, provided_mime: str | None) -> str:
    expected_mimes = ALLOWED_EVIDENCE_EXTENSIONS[suffix]
    guessed, _ = mimetypes.guess_type(f"sample{suffix}")
    if provided_mime and provided_mime.strip():
        cleaned = provided_mime.split(";", 1)[0].strip().lower()
        if cleaned not in expected_mimes:
            raise ValidationError(
                f"MIME type '{cleaned}' does not match extension '{suffix}' "
                f"(expected one of {sorted(expected_mimes)})."
            )
        return cleaned
    return guessed or next(iter(expected_mimes))


def _validate_file_signature_and_content(data: bytes, suffix: str) -> None:
    if not data:
        raise ValidationError("Uploaded evidence file is empty (0 bytes).")

    if suffix == ".pdf":
        if not data[:1024].lstrip().startswith(b"%PDF-"):
            raise ValidationError("Invalid PDF signature: file does not start with '%PDF-'.")
    elif suffix == ".png":
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValidationError("Invalid PNG signature: corrupt or mismatched image header.")
    elif suffix in {".jpg", ".jpeg"}:
        if not data.startswith(b"\xff\xd8\xff"):
            raise ValidationError("Invalid JPEG signature: corrupt or mismatched image header.")
    elif suffix in {".docx", ".xlsx"}:
        if not data.startswith(b"PK\x03\x04"):
            raise ValidationError(f"Invalid {suffix.upper()} signature: expected ZIP container header.")
        try:
            with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
                names = set(zf.namelist())
        except zipfile.BadZipFile as exc:
            raise ValidationError(f"Corrupted {suffix.upper()} archive: {exc}") from exc
        if "[Content_Types].xml" not in names:
            raise ValidationError(
                f"Invalid {suffix.upper()} structure: missing '[Content_Types].xml'."
            )
        required_prefix = "word/" if suffix == ".docx" else "xl/"
        if not any(name.startswith(required_prefix) for name in names):
            raise ValidationError(
                f"Invalid {suffix.upper()} structure: missing '{required_prefix}' content."
            )
    elif suffix in {".txt", ".csv"}:
        if b"\x00" in data[:4096]:
            raise ValidationError(f"Invalid {suffix.upper()} file: binary null bytes detected.")
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            try:
                data.decode("latin-1")
            except UnicodeDecodeError as exc:
                raise ValidationError(f"Unreadable text evidence encoding: {exc}") from exc


def validate_evidence_bytes(
    data: bytes,
    original_filename: str,
    *,
    mime_type: str | None = None,
    max_bytes: int | None = None,
) -> tuple[str, str, str, str]:
    """Validate uploaded evidence bytes, returning (safe_name, suffix, resolved_mime, sha256)."""
    limit = (
        max_bytes
        if max_bytes is not None
        else get_settings().max_evidence_size_mb * 1024 * 1024
    )
    if len(data) <= 0:
        raise ValidationError("Uploaded evidence file is empty (0 bytes).")
    if len(data) > limit:
        raise ValidationError(
            f"Evidence file size ({len(data) / (1024 * 1024):.2f} MB) exceeds maximum limit "
            f"({limit / (1024 * 1024):.0f} MB)."
        )

    safe_name, suffix = sanitize_evidence_filename(original_filename)
    resolved_mime = _infer_or_validate_mime(suffix, mime_type)
    _validate_file_signature_and_content(data, suffix)
    file_hash = calculate_sha256_bytes(data)
    return safe_name, suffix, resolved_mime, file_hash


def _build_safe_evidence_storage_path(
    storage_dir: Path,
    safe_name: str,
    file_hash: str,
) -> Path:
    resolved_dir = ensure_directory(storage_dir)
    stem = Path(safe_name).stem
    suffix = Path(safe_name).suffix
    base_candidate = (resolved_dir / f"{file_hash[:12]}_{stem}{suffix}").resolve()
    if not base_candidate.is_relative_to(resolved_dir):
        raise ValidationError("Unsafe target evidence storage path detected.")
    if not base_candidate.exists():
        return base_candidate
    counter = 1
    while True:
        numbered = (resolved_dir / f"{file_hash[:12]}_{stem}_{counter}{suffix}").resolve()
        if not numbered.is_relative_to(resolved_dir):
            raise ValidationError("Unsafe target evidence storage path detected.")
        if not numbered.exists():
            return numbered
        counter += 1


def submit_evidence_file(
    *,
    action_id: str,
    evidence_type: RemediationEvidenceType | str,
    title: str,
    description: str,
    original_filename: str,
    file_bytes: bytes | None = None,
    source_path: Path | None = None,
    mime_type: str | None = None,
    submitted_by: str | None = None,
    submitted_display_name: str | None = None,
    is_demo_identity: bool = True,
    linked_amendment_id: str | None = None,
    linked_policy_id: str | None = None,
    storage_dir: Path | None = None,
    max_bytes: int | None = None,
    db_path: Path | None = None,
) -> RemediationEvidenceRecord:
    """Validate, securely store, hash-check, and persist implementation evidence."""
    action = action_repo.get_action_by_id(action_id, db_path=db_path)
    if action is None:
        raise DatabaseError(f"Corrective action '{action_id}' was not found.")
    if not action.is_current or action.review_state != ActionReviewState.APPROVED:
        raise ValidationError(
            "Evidence can only be submitted for current Stage 9-approved corrective actions."
        )
    if action.remediation_status in {RemediationStatus.COMPLETED, RemediationStatus.CANCELLED}:
        raise ValidationError(
            f"Cannot submit evidence for action in terminal state '{action.remediation_status.value}'."
        )
    if not title.strip() or not description.strip():
        raise ValidationError("Evidence title and description are required.")

    limit = (
        max_bytes
        if max_bytes is not None
        else get_settings().max_evidence_size_mb * 1024 * 1024
    )

    if file_bytes is None:
        if source_path is None:
            raise ValidationError("Either file_bytes or source_path must be supplied.")
        resolved_src = source_path.resolve()
        if not resolved_src.is_file():
            raise ValidationError(f"Evidence source file does not exist: {resolved_src.name}")
        size = resolved_src.stat().st_size
        if size <= 0:
            raise ValidationError("Uploaded evidence file is empty (0 bytes).")
        if size > limit:
            raise ValidationError(
                f"Evidence file size ({size / (1024 * 1024):.2f} MB) exceeds limit "
                f"({limit / (1024 * 1024):.0f} MB)."
            )
        payload = resolved_src.read_bytes()
    else:
        payload = file_bytes

    safe_name, _, resolved_mime, file_hash = validate_evidence_bytes(
        payload,
        original_filename,
        mime_type=mime_type,
        max_bytes=limit,
    )

    existing = rem_evidence_repo.find_evidence_by_hash(file_hash, db_path=db_path)
    if existing is not None:
        raise DuplicateEvidenceError(
            f"Duplicate evidence file detected (SHA-256={file_hash[:12]}... matches existing "
            f"evidence '{existing.title}'). Link existing evidence explicitly if it supports multiple actions.",
            existing_evidence=existing,
        )

    target_dir = storage_dir or get_settings().remediation_evidence_directory
    destination = _build_safe_evidence_storage_path(target_dir, safe_name, file_hash)
    destination.write_bytes(payload)

    actor_id = submitted_by or get_demo_reviewer_identity().reviewer_id
    actor_display = submitted_display_name or actor_id
    now = utc_now_iso()
    ev_type = RemediationEvidenceType(evidence_type)
    evidence_id = generate_uuid()

    try:
        evidence_create = RemediationEvidenceCreate(
            id=evidence_id,
            action_id=action.id,
            finding_id=action.finding_id,
            linked_amendment_id=linked_amendment_id,
            linked_policy_id=linked_policy_id,
            evidence_type=ev_type,
            title=title.strip(),
            description=description.strip(),
            original_file_name=Path(original_filename.replace("\\", "/")).name.strip(),
            stored_file_name=destination.name,
            file_path=str(destination),
            file_hash=file_hash,
            mime_type=resolved_mime,
            file_size=len(payload),
            submitted_by=actor_id,
            submitted_at=now,
            evidence_status=RemediationEvidenceStatus.SUBMITTED,
        )
        event_create = RemediationEventCreate(
            entity_type=RemediationEntityType.EVIDENCE,
            entity_id=evidence_id,
            action_id=action.id,
            finding_id=action.finding_id,
            event_type="EVIDENCE_SUBMITTED",
            previous_status=None,
            new_status=RemediationEvidenceStatus.SUBMITTED.value,
            new_value=json.dumps(
                {
                    "title": title.strip(),
                    "evidence_type": ev_type.value,
                    "file_hash": file_hash,
                    "file_size": len(payload),
                },
                sort_keys=True,
            ),
            actor_id=actor_id,
            actor_display_name=actor_display,
            is_demo_identity=is_demo_identity,
            comment=f"Submitted evidence '{title.strip()}' for verification.",
            created_at=now,
        )
        record, _ = rem_evidence_repo.insert_evidence_with_event(
            evidence_create,
            event_create,
            db_path=db_path,
        )
        logger.info(
            "Stored evidence %s (%s bytes, sha256=%s) for action %s",
            record.id,
            record.file_size,
            record.file_hash[:12],
            action.id,
        )
        return record
    except Exception:
        destination.unlink(missing_ok=True)
        logger.exception("Cleaned up orphaned evidence file %s after DB persistence failure.", destination.name)
        raise


def link_existing_evidence_to_action(
    *,
    evidence_id: str,
    target_action_id: str,
    relationship_description: str | None = None,
    reviewer: ReviewerIdentity | None = None,
    db_path: Path | None = None,
) -> EvidenceActionLinkRecord:
    """Explicitly associate an existing stored evidence item with another approved action."""
    acting = reviewer or get_demo_reviewer_identity()
    ensure_reviewer_authorized(acting)

    evidence = rem_evidence_repo.get_evidence_by_id(evidence_id, db_path=db_path)
    if evidence is None:
        raise DatabaseError(f"Remediation evidence '{evidence_id}' was not found.")

    action = action_repo.get_action_by_id(target_action_id, db_path=db_path)
    if action is None:
        raise DatabaseError(f"Target action '{target_action_id}' was not found.")
    if not action.is_current or action.review_state != ActionReviewState.APPROVED:
        raise ValidationError("Existing evidence can only be linked to approved corrective actions.")

    existing_links = rem_evidence_repo.get_links_for_evidence(evidence.id, db_path=db_path)
    if any(link.action_id == target_action_id for link in existing_links):
        raise ValidationError(
            f"Evidence '{evidence.id}' is already linked to action '{target_action_id}'."
        )

    link_record, _ = rem_evidence_repo.link_evidence_to_action_with_event(
        evidence_id=evidence.id,
        action_id=action.id,
        relationship_description=relationship_description or "Explicitly associated shared evidence",
        actor_id=acting.reviewer_id,
        actor_display_name=acting.display_name,
        is_demo_identity=acting.is_demo_identity,
        finding_id=action.finding_id,
        db_path=db_path,
    )
    return link_record


def read_evidence_bytes(
    *,
    evidence_id: str,
    action_id: str,
    reviewer: ReviewerIdentity | None = None,
    storage_dir: Path | None = None,
    db_path: Path | None = None,
) -> tuple[RemediationEvidenceRecord, bytes]:
    """Safely read stored evidence bytes after validating association, boundary, and SHA-256."""
    acting = reviewer or get_demo_reviewer_identity()
    if not acting.reviewer_id.strip():
        raise ValidationError("Valid user identity required to access evidence.")

    evidence = rem_evidence_repo.get_evidence_by_id(evidence_id, db_path=db_path)
    if evidence is None:
        raise DatabaseError(f"Remediation evidence '{evidence_id}' was not found.")

    linked_actions = {link.action_id for link in rem_evidence_repo.get_links_for_evidence(evidence.id, db_path=db_path)}
    linked_actions.add(evidence.action_id)
    if action_id not in linked_actions:
        raise ValidationError(
            f"Access denied: evidence '{evidence_id}' is not associated with action '{action_id}'."
        )

    allowed_root = (storage_dir or get_settings().remediation_evidence_directory).resolve()
    file_path = Path(evidence.file_path).resolve()
    if not file_path.is_relative_to(allowed_root):
        raise ValidationError("Stored evidence path lies outside authorized storage boundary.")
    if not file_path.is_file():
        raise ValidationError("Evidence file is missing from storage.")

    actual_hash = calculate_sha256_file(file_path)
    if actual_hash != evidence.file_hash:
        raise ValidationError("Evidence integrity check failed: SHA-256 mismatch on stored file.")

    return evidence, file_path.read_bytes()


def verify_evidence_decision(
    decision_req: EvidenceVerificationDecision,
    *,
    reviewer: ReviewerIdentity | None = None,
    expected_action_id: str | None = None,
    allow_self_verification: bool = False,
    verify_file_integrity: bool = True,
    storage_dir: Path | None = None,
    db_path: Path | None = None,
) -> tuple[RemediationEvidenceRecord, RemediationEventRecord]:
    """Review and accept/reject/request additional evidence in a single atomic transaction."""
    acting = reviewer or get_demo_reviewer_identity()
    ensure_reviewer_authorized(acting)

    if acting.reviewer_id != decision_req.reviewer_id:
        raise ValidationError("Reviewer identity mismatch on evidence verification decision.")

    evidence = rem_evidence_repo.get_evidence_by_id(decision_req.evidence_id, db_path=db_path)
    if evidence is None:
        raise DatabaseError(f"Remediation evidence '{decision_req.evidence_id}' was not found.")

    if expected_action_id is not None:
        linked_actions = {
            link.action_id
            for link in rem_evidence_repo.get_links_for_evidence(evidence.id, db_path=db_path)
        }
        linked_actions.add(evidence.action_id)
        if expected_action_id not in linked_actions:
            raise ValidationError(
                f"Evidence '{evidence.id}' is not linked to corrective action '{expected_action_id}'."
            )

    current_status = evidence.evidence_status
    target_status = decision_req.decision
    if not _EVIDENCE_VERIFICATION_TRANSITIONS.get((current_status, target_status), False):
        raise ValidationError(
            f"Invalid evidence verification transition: '{current_status.value}' -> '{target_status.value}'."
        )

    if (
        target_status == RemediationEvidenceStatus.ACCEPTED
        and not allow_self_verification
        and evidence.submitted_by.strip().lower() == acting.reviewer_id.strip().lower()
    ):
        raise ValidationError(
            "Separation of duties violation: the person who submitted evidence cannot accept their own evidence."
        )

    notes = (decision_req.verification_notes or "").strip() or None
    comment = (decision_req.comment or "").strip() or notes
    if target_status in {
        RemediationEvidenceStatus.REJECTED,
        RemediationEvidenceStatus.ADDITIONAL_EVIDENCE_REQUIRED,
    }:
        if not comment:
            raise ValidationError(
                f"A reason/comment is required when setting evidence to '{target_status.value}'."
            )
    if target_status == RemediationEvidenceStatus.ACCEPTED:
        if not notes and not comment:
            raise ValidationError(
                "Verification notes documenting criteria alignment are required to accept evidence."
            )
        if verify_file_integrity:
            read_evidence_bytes(
                evidence_id=evidence.id,
                action_id=expected_action_id or evidence.action_id,
                reviewer=acting,
                storage_dir=storage_dir,
                db_path=db_path,
            )

    expected_ver = (
        decision_req.expected_evidence_version
        if decision_req.expected_evidence_version is not None
        else evidence.evidence_version
    )
    now = utc_now_iso()
    event_type_map = {
        RemediationEvidenceStatus.UNDER_REVIEW: "EVIDENCE_UNDER_REVIEW",
        RemediationEvidenceStatus.ACCEPTED: "EVIDENCE_ACCEPTED",
        RemediationEvidenceStatus.REJECTED: "EVIDENCE_REJECTED",
        RemediationEvidenceStatus.ADDITIONAL_EVIDENCE_REQUIRED: "ADDITIONAL_EVIDENCE_REQUESTED",
    }
    audit_event = RemediationEventCreate(
        entity_type=RemediationEntityType.EVIDENCE,
        entity_id=evidence.id,
        action_id=expected_action_id or evidence.action_id,
        finding_id=evidence.finding_id,
        event_type=event_type_map[target_status],
        previous_status=current_status.value,
        new_status=target_status.value,
        old_value=json.dumps(
            {
                "evidence_status": current_status.value,
                "evidence_version": evidence.evidence_version,
            },
            sort_keys=True,
        ),
        new_value=json.dumps(
            {
                "evidence_status": target_status.value,
                "evidence_version": evidence.evidence_version + 1,
                "verification_notes": notes,
            },
            sort_keys=True,
        ),
        actor_id=acting.reviewer_id,
        actor_display_name=acting.display_name,
        is_demo_identity=acting.is_demo_identity,
        comment=comment,
        created_at=now,
    )
    return rem_evidence_repo.update_evidence_verification_atomic(
        evidence_id=evidence.id,
        expected_status=current_status,
        expected_version=expected_ver,
        new_status=target_status,
        verification_notes=notes or comment,
        verified_by=acting.reviewer_id,
        event=audit_event,
        verified_at=now,
        db_path=db_path,
    )


__all__ = [
    "ALLOWED_EVIDENCE_EXTENSIONS",
    "DISALLOWED_EXECUTABLE_EXTENSIONS",
    "link_existing_evidence_to_action",
    "read_evidence_bytes",
    "sanitize_evidence_filename",
    "submit_evidence_file",
    "validate_evidence_bytes",
    "verify_evidence_decision",
]
