'use client';

import React, { useEffect, useState } from 'react';
import { AlertTriangle, Play } from 'lucide-react';
import { AppShell } from '@/components/AppShell';
import { ConfidenceBadge, EmptyState, ExportButtons, GlassCard, StatusBadge } from '@/components/ui';
import { apiGet, apiPost } from '@/lib/api';

export default function GapAnalysisPage() {
  const [docs, setDocs] = useState<any[]>([]);
  const [selectedDocId, setSelectedDocId] = useState('');
  const [findings, setFindings] = useState<any[]>([]);
  const [obligations, setObligations] = useState<Record<string, any>>({});
  const [selectedId, setSelectedId] = useState('');
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    apiGet<any[]>('/api/documents').then((d) => {
      setDocs(d);
      if (d[0]) setSelectedDocId(d[0].id);
    });
  }, []);

  const loadGaps = async (docId: string) => {
    if (!docId) return;
    const res = await apiGet<any>(`/api/gaps?document_id=${docId}`);
    setFindings(res.findings);
    setObligations(res.obligations);
    setSelectedId(res.findings[0]?.id || '');
  };

  useEffect(() => {
    loadGaps(selectedDocId).catch(() => {});
  }, [selectedDocId]);

  const handleRun = async () => {
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const sum = await apiPost<any>('/api/gaps/run', { document_id: selectedDocId });
      setMsg(`Gap analysis complete: ${sum.total_findings_created} finding(s) generated.`);
      await loadGaps(selectedDocId);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const active = findings.find((f) => f.id === selectedId) || findings[0];

  return (
    <AppShell
      title="Gap Analysis"
      subtitle="Analyze compliance gaps, deterministic risk severity scores, and officer review priorities"
    >
      <div className="flex flex-wrap items-end justify-between gap-4 mb-6">
        <div className="flex-1 min-w-[260px]">
          <label className="block text-xs text-slate-400 mb-1">Regulatory Document</label>
          <select
            value={selectedDocId}
            onChange={(e) => setSelectedDocId(e.target.value)}
            className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2.5 text-sm text-white"
          >
            {docs.map((d) => <option key={d.id} value={d.id}>{d.title} ({d.authority})</option>)}
          </select>
        </div>
        <button
          onClick={handleRun}
          disabled={!selectedDocId || busy}
          className="flex items-center gap-2 px-5 py-2.5 rounded-xl bg-gradient-to-r from-emerald-500 to-cyan-500 text-slate-950 font-semibold text-sm disabled:opacity-50"
        >
          <Play className="w-4 h-4" />
          {busy ? 'Running Gap Analysis...' : 'Run Gap Analysis'}
        </button>
      </div>

      {msg && <div className="mb-4 p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/20 text-emerald-300 text-sm">{msg}</div>}
      {err && <div className="mb-4 p-3 rounded-xl bg-red-500/10 border border-red-500/20 text-red-300 text-sm">{err}</div>}

      <GlassCard
        title={`Compliance Findings (${findings.length})`}
        className="mb-6"
        action={
          <ExportButtons
            rows={findings.map((f) => ({
              ...f,
              obligation_requirement: obligations[f.obligation_id]?.requirement || '',
            }))}
            filenameBase="gap_findings_export"
          />
        }
      >
        {findings.length === 0 ? (
          <EmptyState icon={AlertTriangle} title="No gap findings yet" description="Run Gap Analysis above after extracting obligations." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-white/10 text-xs uppercase text-slate-400">
                  <th className="py-3 pr-4">Obligation</th>
                  <th className="py-3 pr-4">Status</th>
                  <th className="py-3 pr-4">Severity</th>
                  <th className="py-3 pr-4">Score</th>
                  <th className="py-3 pr-4">Confidence</th>
                  <th className="py-3 pr-4">Priority</th>
                  <th className="py-3 pr-4">Review State</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/5">
                {findings.map((f) => (
                  <tr
                    key={f.id}
                    onClick={() => setSelectedId(f.id)}
                    className={`cursor-pointer ${selectedId === f.id ? 'bg-emerald-500/10' : 'hover:bg-slate-800/50'}`}
                  >
                    <td className="py-3 pr-4 text-white min-w-[260px] max-w-xl whitespace-normal break-words leading-relaxed align-top">{obligations[f.obligation_id]?.requirement || f.obligation_id}</td>
                    <td className="py-3 pr-4"><StatusBadge value={f.status} /></td>
                    <td className="py-3 pr-4"><StatusBadge value={f.severity} /></td>
                    <td className="py-3 pr-4 text-slate-200 font-semibold">{f.severity_score ?? 0}</td>
                    <td className="py-3 pr-4"><ConfidenceBadge score={f.confidence_score} /></td>
                    <td className="py-3 pr-4 text-slate-300">{f.review_priority_level} (P{f.review_priority})</td>
                    <td className="py-3 pr-4"><StatusBadge value={f.review_state} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </GlassCard>

      {active && (
        <GlassCard title="Finding Details">
          <div className="space-y-4 text-sm">
            <div className="flex flex-wrap gap-2">
              <StatusBadge value={active.status} />
              <StatusBadge value={active.severity} />
              <StatusBadge value={active.review_state} />
            </div>
            <div>
              <div className="text-xs uppercase text-slate-400 mb-1">Summary</div>
              <p className="text-slate-200">{active.analysis_summary || '—'}</p>
            </div>
            <div>
              <div className="text-xs uppercase text-slate-400 mb-1">Gap Description</div>
              <p className="text-slate-200">{active.gap_description || '—'}</p>
            </div>
            <div>
              <div className="text-xs uppercase text-slate-400 mb-1">Severity Rationale</div>
              <p className="text-slate-300">{active.severity_rationale || active.rationale || '—'}</p>
            </div>
          </div>
        </GlassCard>
      )}
    </AppShell>
  );
}
