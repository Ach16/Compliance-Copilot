'use client';

import React from 'react';
import { Download } from 'lucide-react';

const BADGE_STYLES: Record<string, string> = {
  // Green
  compliant: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20',
  approved: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20',
  completed: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20',
  exact_match: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20',
  full_coverage: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20',
  accepted: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20',
  success: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20',
  low: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20',
  // Amber
  partial: 'bg-amber-500/10 text-amber-400 border-amber-500/20',
  partial_coverage: 'bg-amber-500/10 text-amber-400 border-amber-500/20',
  pending: 'bg-amber-500/10 text-amber-400 border-amber-500/20',
  pending_review: 'bg-amber-500/10 text-amber-400 border-amber-500/20',
  pending_evidence: 'bg-amber-500/10 text-amber-400 border-amber-500/20',
  probable_match: 'bg-amber-500/10 text-amber-400 border-amber-500/20',
  manual_check: 'bg-amber-500/10 text-amber-400 border-amber-500/20',
  medium: 'bg-amber-500/10 text-amber-400 border-amber-500/20',
  revision_requested: 'bg-amber-500/10 text-amber-400 border-amber-500/20',
  additional_evidence_required: 'bg-amber-500/10 text-amber-400 border-amber-500/20',
  high: 'bg-orange-500/10 text-orange-400 border-orange-500/20',
  // Red
  non_compliant: 'bg-red-500/10 text-red-400 border-red-500/20',
  no_policy: 'bg-red-500/10 text-red-400 border-red-500/20',
  no_coverage: 'bg-red-500/10 text-red-400 border-red-500/20',
  rejected: 'bg-red-500/10 text-red-400 border-red-500/20',
  critical: 'bg-red-500/10 text-red-400 border-red-500/20',
  blocked: 'bg-red-500/10 text-red-400 border-red-500/20',
  failed: 'bg-red-500/10 text-red-400 border-red-500/20',
  missing_citation: 'bg-red-500/10 text-red-400 border-red-500/20',
  rework_required: 'bg-red-500/10 text-red-400 border-red-500/20',
  // Blue / Indigo
  in_review: 'bg-blue-500/10 text-blue-400 border-blue-500/20',
  in_progress: 'bg-blue-500/10 text-blue-400 border-blue-500/20',
  submitted: 'bg-blue-500/10 text-blue-400 border-blue-500/20',
  under_review: 'bg-blue-500/10 text-blue-400 border-blue-500/20',
  evidence_submitted: 'bg-blue-500/10 text-blue-400 border-blue-500/20',
  verification_in_progress: 'bg-cyan-500/10 text-cyan-400 border-cyan-500/20',
  requires_reanalysis: 'bg-indigo-500/10 text-indigo-400 border-indigo-500/20',
};

export function StatusBadge({ value }: { value?: string | null }) {
  if (!value) return <span className="text-slate-500">—</span>;
  const key = value.toLowerCase().replace(/[\s-]+/g, '_');
  const cls =
    BADGE_STYLES[key] ||
    'bg-slate-700/50 text-slate-300 border-slate-600/50';
  return (
    <span
      className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium border whitespace-nowrap ${cls}`}
    >
      {value.replace(/_/g, ' ')}
    </span>
  );
}

export function ConfidenceBadge({ score }: { score?: number | null }) {
  if (score === null || score === undefined || Number.isNaN(score)) {
    return <span className="text-slate-500">—</span>;
  }
  const pct = Math.max(0, Math.min(100, Math.round(score)));
  const cls =
    pct >= 85
      ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20'
      : pct >= 60
      ? 'bg-amber-500/10 text-amber-400 border-amber-500/20'
      : 'bg-red-500/10 text-red-400 border-red-500/20';
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-semibold border whitespace-nowrap ${cls}`}
      title={`Confidence score: ${pct}%`}
    >
      {pct}%
    </span>
  );
}

export function GlassCard({
  title,
  action,
  children,
  className = '',
}: {
  title?: string;
  action?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      className={`bg-[#1e293b]/50 rounded-2xl p-6 border border-slate-700 backdrop-blur shadow-lg ${className}`}
    >
      {(title || action) && (
        <div className="flex items-center justify-between mb-4 pb-3 border-b border-white/5">
          {title && <h2 className="text-lg font-semibold text-white">{title}</h2>}
          {action}
        </div>
      )}
      {children}
    </div>
  );
}

export function EmptyState({
  icon: Icon,
  title,
  description,
}: {
  icon: React.ComponentType<{ className?: string }>;
  title: string;
  description: string;
}) {
  return (
    <div className="flex flex-col items-center justify-center text-center py-10 px-4">
      <div className="p-3 rounded-2xl bg-slate-800/80 border border-slate-700 mb-3">
        <Icon className="w-6 h-6 text-slate-400" />
      </div>
      <div className="text-sm font-semibold text-slate-200">{title}</div>
      <div className="text-xs text-slate-400 mt-1 max-w-sm">{description}</div>
    </div>
  );
}

function escapeCsvCell(val: unknown): string {
  if (val === null || val === undefined) return '';
  const raw = typeof val === 'object' ? JSON.stringify(val) : String(val);
  if (raw.includes('"') || raw.includes(',') || raw.includes('\n') || raw.includes('\r')) {
    return `"${raw.replace(/"/g, '""')}"`;
  }
  return raw;
}

function triggerDownload(content: string, filename: string, mimeType: string) {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function ExportButtons({
  rows,
  filenameBase,
  disabled = false,
}: {
  rows: Record<string, any>[];
  filenameBase: string;
  disabled?: boolean;
}) {
  const isDisabled = disabled || !rows || rows.length === 0;

  const handleExportCsv = () => {
    if (isDisabled) return;
    const headerSet = new Set<string>();
    for (const row of rows) {
      Object.keys(row || {}).forEach((k) => headerSet.add(k));
    }
    const headers = Array.from(headerSet);
    const lines = [
      headers.map(escapeCsvCell).join(','),
      ...rows.map((r) => headers.map((h) => escapeCsvCell(r?.[h])).join(',')),
    ];
    triggerDownload(lines.join('\r\n'), `${filenameBase}.csv`, 'text/csv;charset=utf-8;');
  };

  const handleExportJson = () => {
    if (isDisabled) return;
    triggerDownload(
      JSON.stringify(rows, null, 2),
      `${filenameBase}.json`,
      'application/json;charset=utf-8;'
    );
  };

  return (
    <div className="inline-flex items-center gap-1.5">
      <button
        type="button"
        onClick={handleExportCsv}
        disabled={isDisabled}
        title="Download CSV"
        className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-600 text-xs text-slate-200 transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
      >
        <Download className="w-3.5 h-3.5 text-emerald-400" />
        CSV
      </button>
      <button
        type="button"
        onClick={handleExportJson}
        disabled={isDisabled}
        title="Download JSON"
        className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-600 text-xs text-slate-200 transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
      >
        <Download className="w-3.5 h-3.5 text-cyan-400" />
        JSON
      </button>
    </div>
  );
}
