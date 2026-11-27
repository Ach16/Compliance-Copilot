"""Structured loaders and lookups for organizational reference CSVs.

Reads the three structured reference CSVs under `compliance_documents/`:
- `control_register/*.csv`: Internal controls, linked policies, owner roles, implementation statuses
- `organization_profile/*.csv`: Entity profile, regulator, products, data categories, technology landscape
- `department_reference/*.csv`: Accountable departments, head/owner roles, responsibilities, escalations
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path

from config.settings import PROJECT_ROOT
from utils.logger import get_logger

logger = get_logger("core.compliance_references")

COMPLIANCE_DOCS_DIR = PROJECT_ROOT / "compliance_documents"

_WORD_RE = re.compile(r"[a-z0-9]{3,}")


def _tokens(text: str | None) -> set[str]:
    if not text:
        return set()
    return set(_WORD_RE.findall(text.lower()))


@dataclass(frozen=True)
class ControlEntry:
    control_id: str
    description: str
    linked_policy: str
    owner_role: str
    frequency: str
    status: str
    last_tested: str


@dataclass(frozen=True)
class DepartmentEntry:
    department: str
    owner_role: str
    responsibilities: str
    policies_owned: str
    escalation_to: str


def _first_csv_in(subdir: str) -> Path | None:
    folder = COMPLIANCE_DOCS_DIR / subdir
    if not folder.is_dir():
        return None
    csvs = sorted(folder.glob("*.csv"))
    return csvs[0] if csvs else None


def load_organization_profile() -> dict[str, str]:
    """Load `organization_profile/*.csv` into an ordered attribute -> details mapping."""
    csv_path = _first_csv_in("organization_profile")
    if csv_path is None:
        return {}
    profile: dict[str, str] = {}
    try:
        with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.reader(fh)
            for idx, row in enumerate(reader):
                if len(row) < 2:
                    continue
                k, v = row[0].strip(), row[1].strip()
                if idx == 0 and k.lower() in {"attribute", "field", "key"}:
                    continue
                if k and v:
                    profile[k] = v
    except Exception as exc:
        logger.warning("Failed to parse organization profile CSV %s: %s", csv_path, exc)
    return profile


def format_organization_profile_context() -> str:
    """Return a concise single-block summary of the organization profile for LLM grounding."""
    profile = load_organization_profile()
    if not profile:
        return ""
    lines = ["Organization Profile Context:"]
    for k, v in profile.items():
        lines.append(f"- {k}: {v}")
    return "\n".join(lines)


def load_control_register() -> list[ControlEntry]:
    """Load `control_register/*.csv` rows."""
    csv_path = _first_csv_in("control_register")
    if csv_path is None:
        return []
    entries: list[ControlEntry] = []
    try:
        with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                cid = (row.get("Control ID") or row.get("control_id") or "").strip()
                desc = (row.get("Control description") or row.get("description") or "").strip()
                if not cid and not desc:
                    continue
                entries.append(
                    ControlEntry(
                        control_id=cid,
                        description=desc,
                        linked_policy=(row.get("Linked policy / clause") or "").strip(),
                        owner_role=(row.get("Owner role") or "").strip(),
                        frequency=(row.get("Frequency") or "").strip(),
                        status=(row.get("Status") or "").strip(),
                        last_tested=(row.get("Last tested") or "").strip(),
                    )
                )
    except Exception as exc:
        logger.warning("Failed to parse control register CSV %s: %s", csv_path, exc)
    return entries


def find_matching_controls(query_text: str, *, limit: int = 3) -> list[ControlEntry]:
    """Find control register entries whose description/linked policy overlap with `query_text`."""
    q_tokens = _tokens(query_text)
    if not q_tokens:
        return []
    controls = load_control_register()
    scored: list[tuple[int, ControlEntry]] = []
    for ctrl in controls:
        c_tokens = _tokens(f"{ctrl.control_id} {ctrl.description} {ctrl.linked_policy} {ctrl.owner_role}")
        overlap = len(q_tokens & c_tokens)
        if overlap >= 2:
            scored.append((overlap, ctrl))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [ctrl for _, ctrl in scored[:limit]]


def load_department_reference() -> list[DepartmentEntry]:
    """Load `department_reference/*.csv` rows."""
    csv_path = _first_csv_in("department_reference")
    if csv_path is None:
        return []
    entries: list[DepartmentEntry] = []
    try:
        with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                dept = (row.get("Department") or "").strip()
                role = (row.get("Head / owner role") or row.get("Owner role") or "").strip()
                if not dept and not role:
                    continue
                entries.append(
                    DepartmentEntry(
                        department=dept,
                        owner_role=role,
                        responsibilities=(row.get("Key responsibilities") or "").strip(),
                        policies_owned=(row.get("Policies owned") or "").strip(),
                        escalation_to=(row.get("Escalation to") or "").strip(),
                    )
                )
    except Exception as exc:
        logger.warning("Failed to parse department reference CSV %s: %s", csv_path, exc)
    return entries


def resolve_department_and_owner(
    *hints: str | None,
) -> tuple[str | None, str | None]:
    """Match hints (obligation text, responsible_function, policy titles) against the Department & Control CSVs.

    Returns `(department, owner_role)` when a confident match is found, else `(None, None)`.
    """
    combined = " ".join(h.strip() for h in hints if h and h.strip())
    if not combined:
        return None, None
    lowered = combined.lower()
    departments = load_department_reference()
    if not departments:
        return None, None

    # 1. Direct match on department name or owner role substring
    for entry in departments:
        if entry.department and entry.department.lower() in lowered:
            return entry.department, entry.owner_role or None
        if entry.owner_role and entry.owner_role.lower() in lowered:
            return entry.department or None, entry.owner_role

    # 2. Check Control Register for a matching control's owner_role, then map to department
    matched_controls = find_matching_controls(combined, limit=1)
    if matched_controls and matched_controls[0].owner_role:
        ctrl_role = matched_controls[0].owner_role
        for entry in departments:
            if ctrl_role.lower() in entry.owner_role.lower() or entry.owner_role.lower() in ctrl_role.lower():
                return entry.department, entry.owner_role
        return None, ctrl_role

    # 3. Keyword overlap against responsibilities and policies_owned
    q_tokens = _tokens(combined)
    best_score = 0
    best_entry: DepartmentEntry | None = None
    for entry in departments:
        ref_tokens = _tokens(f"{entry.department} {entry.owner_role} {entry.responsibilities} {entry.policies_owned}")
        score = len(q_tokens & ref_tokens)
        if score > best_score:
            best_score = score
            best_entry = entry

    if best_entry is not None and best_score >= 2:
        return best_entry.department or None, best_entry.owner_role or None

    # 4. Safe fallback to Compliance / Chief Compliance Officer only if regulatory/compliance keywords dominate
    if any(kw in lowered for kw in ("board", "governance", "compliance", "regulator", "rbi", "audit")):
        for entry in departments:
            if entry.department.lower() == "compliance":
                return entry.department, entry.owner_role

    return None, None
