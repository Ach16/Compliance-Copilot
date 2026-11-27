# Regulatory Documents Folder

Place regulatory PDF documents in this folder to auto-ingest them into Compliance Copilot.

## Folder Structure

Organize files by regulator authority for automatic authority detection:

```
regulatory_documents/
├── RBI/
│   ├── master-direction-kyc.pdf
│   └── circular-nbfc-2024.pdf
├── SEBI/
│   ├── lodr-regulations.pdf
│   └── insider-trading-2024.pdf
├── IRDAI/
│   └── insurance-regulations.pdf
├── MeitY/
│   └── it-act-guidelines.pdf
└── Other/
    └── custom-regulation.pdf
```

## Usage

1. **Drop PDFs** into the appropriate authority subfolder (or root folder with any authority)
2. **Trigger bulk ingest** via the API: `POST /api/documents/ingest-folder`
3. **Or upload individually** via the Documents page in the UI

## Notes
- Only text-based PDFs are supported (not scanned/image PDFs)
- Maximum file size: 20 MB per PDF
- Duplicate documents (same file hash) are automatically skipped
