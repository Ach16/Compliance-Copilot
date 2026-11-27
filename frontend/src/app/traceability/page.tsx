'use client';

import React, { useEffect, useState } from 'react';
import { History } from 'lucide-react';
import { AppShell } from '@/components/AppShell';
import { ConfidenceBadge, EmptyState, ExportButtons, GlassCard, StatusBadge } from '@/components/ui';
import { apiGet } from '@/lib/api';

export default function TraceabilityPage() {
  const [data, setData] = useState<any>(null);
  const [search, setSearch] = useState('');

  useEffect(() => {
    apiGet<any>('/api/traceability').then(setData).catch(() => {});
  }, []);

  const matrix = (data?.matrix || []).filter((r: any) =>
    !search ||
    r.obligation.toLowerCase().includes(search.toLowerCase()) ||
    r.document.toLowerCase().includes(search.toLowerCase())
  );

  return (
    <AppShell
      title="Traceability & Audit Trail"
      subtitle="End-to-end lineage from regulatory source clauses through gap findings to remediation outcomes"
    >
      {data && (
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-4 mb-6">
          {[
            { label: 'Documents', value: data.counts.documents },
            { label: 'Obligations', value: data.counts.obligations },
            { label: 'Findings', value: data.counts.findings },
            { label: 'Actions', value: data.counts.actions },
            { label: 'Audit Events', value: data.counts.audit_events },
          ].map((c) => (
            <div key={c.label} className="bg-[#1e293b]/50 rounded-2xl p-4 border border-slate-700">
              <div className="text-xs text-slate-400 uppercase">{c.label}</div>
              <div className="text-2xl font-bold text-white mt-1">{c.value}</div>
            </div>
          ))}
        </div>
      )}

      <GlassCard
        title="Obligation Traceability Matrix"
        action={
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter by document or obligation..."
              className="bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-xs text-white w-64"
            />
            <ExportButtons rows={matrix} filenameBase="traceability_matrix_export" />
          </div>
        }
        className="mb-6"
      >
        {matrix.length === 0 ? (
          <EmptyState icon={History} title="No traceability records yet" description="Ingest documents and run Obligation Analysis to build the traceability matrix." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-white/10 text-xs uppercase text-slate-400">
                  <th className="py-3 pr-4">Regulator</th>
                  <th className="py-3 pr-4">Document</th>
                  <th className="py-3 pr-4">Clause</th>
                  <th className="py-3 pr-4">Obligation</th>
                  <th className="py-3 pr-4">Citation</th>
                  <th className="py-3 pr-4">Confidence</th>
                  <th className="py-3 pr-4">Finding</th>
                  <th className="py-3 pr-4">Severity</th>
                  <th className="py-3 pr-4">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/5">
                {matrix.map((row: any, i: number) => (
                  <tr key={i} className="hover:bg-slate-800/50">
                    <td className="py-3 pr-4 text-slate-300">{row.regulator}</td>
                    <td className="py-3 pr-4 text-white min-w-[140px] max-w-[220px] whitespace-normal break-words align-top">{row.document}</td>
                    <td className="py-3 pr-4 text-slate-400 align-top">{row.clause}</td>
                    <td className="py-3 pr-4 text-slate-200 min-w-[260px] max-w-xl whitespace-normal break-words leading-relaxed align-top">{row.obligation}</td>
                    <td className="py-3 pr-4"><StatusBadge value={row.citation_status} /></td>
                    <td className="py-3 pr-4"><ConfidenceBadge score={row.confidence_score} /></td>
                    <td className="py-3 pr-4"><StatusBadge value={row.finding_status} /></td>
                    <td className="py-3 pr-4"><StatusBadge value={row.severity === '—' ? null : row.severity} /></td>
                    <td className="py-3 pr-4 text-slate-300">{row.action_count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </GlassCard>

      <GlassCard title="Immutable Audit Trail">
        {!data?.audit_events?.length ? (
          <EmptyState icon={History} title="No audit events recorded" description="Officer review decisions will appear here." />
        ) : (
          <div className="space-y-2 max-h-80 overflow-y-auto pr-1">
            {data.audit_events.map((ev: any) => (
              <div key={ev.id} className="p-3 rounded-xl bg-slate-900/60 border border-white/5 flex items-center justify-between gap-4 text-xs">
                <div>
                  <span className="text-emerald-400 font-semibold">{ev.entity_type}</span>{' '}
                  <span className="text-slate-300">({ev.entity_id.slice(0, 8)})</span> —{' '}
                  <span className="text-white">{ev.decision}</span>{' '}
                  <span className="text-slate-400">({ev.previous_state || '—'} → {ev.new_state || '—'})</span>
                </div>
                <span className="text-slate-500 whitespace-nowrap">{ev.timestamp}</span>
              </div>
            ))}
          </div>
        )}
      </GlassCard>
    </AppShell>
  );
}
