# Compliance Documents & Organizational References

Place your internal compliance documents and organizational references in the matching subfolder below, then use **Policy Mapping → Bulk Ingest All Folder Docs** in the UI (or `POST /api/policies/ingest-folder`).

## Folder Structure

```
compliance_documents/
├── internal_policies/      # Internal policy & SOP documents (PDF, TXT, MD)
├── control_register/       # Control register document or export (PDF, TXT, CSV, JSON, MD)
├── organization_profile/   # Organization profile & applicability context (PDF, TXT, JSON, MD)
└── department_reference/   # Department & owner-role reference (PDF, TXT, CSV, JSON, MD)
```

> **Note:** External regulatory circulars (RBI, SEBI, IRDAI, MeitY, Other) belong in `regulatory_documents/<Authority>/`.
