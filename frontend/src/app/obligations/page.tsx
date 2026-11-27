'use client';

import React, { useEffect, useState } from 'react';
import { ListChecks, Play } from 'lucide-react';
import { AppShell } from '@/components/AppShell';
import { ConfidenceBadge, EmptyState, ExportButtons, GlassCard, StatusBadge } from '@/components/ui';
import { apiGet, apiPost } from '@/lib/api';

interface DocItem {
  id: string;
  title: string;
  authority: string;
  clause_count: number;
}

interface Obligation {
  id: string;
  clause_id: string;
  requirement: string;
  obligation_type: string;
  applicable_entity: string | null;
  deadline_text: string | null;
  deadline_date: string | null;
  deadline_type: string;
  responsible_function: string | null;
  source_quote: string;
  source_page_number: number | null;
  citation_status: string;
  ambiguity_flag: boolean;
  ambiguity_reason: string | null;
}

export default function ObligationsPage() {
  const [docs, setDocs] = useState<DocItem[]>([]);
  const [selectedDocId, setSelectedDocId] = useState('');
  const [obligations, setObligations] = useState<Obligation[]>([]);
  const [clausesById, setClausesById] = useState<Record<string, any>>({});
  const [selectedId, setSelectedId] = useState('');
  const [typeFilter, setTypeFilter] = useState('ALL');
  const [running, setRunning] = useState(false);
  const [progress, setProgress] = useState<{
    status: string;
    current_batch: number;
    total_batches: number;
    clauses_processed: number;
    total_clauses: number;
    obligations_extracted: number;
    failed_batches: number;
    message: string;
  } | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    apiGet<DocItem[]>('/api/documents').then((d) => {
      setDocs(d);
      if (d[0]) setSelectedDocId(d[0].id);
    });
  }, []);

  const loadObligations = async (docId: string) => {
    if (!docId) return;
    const res = await apiGet<{ obligations: Obligation[]; clauses_by_id: Record<string, any> }>(
      `/api/obligations?document_id=${docId}`
    );
    setObligations(res.obligations);
    setClausesById(res.clauses_by_id);
    setSelectedId(res.obligations[0]?.id || '');
  };

  useEffect(() => {
    loadObligations(selectedDocId).catch((e) => setErr(e.message));
  }, [selectedDocId]);

  useEffect(() => {
    if (!running || !selectedDocId) return;
    const timer = setInterval(async () => {
      try {
        const p = await apiGet<any>(`/api/obligations/progress?document_id=${selectedDocId}`);
        setProgress(p);
        if (p.obligations_extracted > 0) {
          loadObligations(selectedDocId).catch(() => {});
        }
      } catch {
        // Ignore transient poll errors
      }
    }, 1500);
    return () => clearInterval(timer);
  }, [running, selectedDocId]);

  const handleExtract = async () => {
    setRunning(true);
    setErr(null);
    setMsg(null);
    setProgress({
      status: 'RUNNING',
      current_batch: 0,
      total_batches: 0,
      clauses_processed: 0,
      total_clauses: 0,
      obligations_extracted: 0,
      failed_batches: 0,
      message: 'Starting obligation analysis...',
    });
    try {
      const res = await apiPost<any>('/api/obligations/extract', {
        document_id: selectedDocId,
        force_reprocess: false,
      });
      if (res.status === 'FAILED') {
        setErr(`Obligation analysis failed: ${res.batch_errors?.[0]?.error || 'All batches failed.'}`);
      } else if (res.status === 'PARTIALLY_COMPLETED') {
        setMsg(`Partially completed: ${res.obligations_extracted} obligation(s) extracted across ${res.clauses_processed} clause(s) (${res.failed_batches} batch(es) failed).`);
      } else {
        setMsg(`Extracted ${res.obligations_extracted} obligation(s) across ${res.clauses_processed} clause(s).`);
      }
      await loadObligations(selectedDocId);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setRunning(false);
    }
  };

  const filtered = typeFilter === 'ALL'
    ? obligations
    : obligations.filter((o) => o.obligation_type === typeFilter);
  const activeObl = filtered.find((o) => o.id === selectedId) || filtered[0];

  return (
    <AppShell
      title="Obligations"
      subtitle="Extract structured regulatory obligations and verify every source citation against regulatory text"
    >
      <div className="flex flex-wrap items-end justify-between gap-4 mb-6">
        <div className="flex-1 min-w-[260px]">
          <label className="block text-xs text-slate-400 mb-1">Regulatory Document</label>
          <select
            value={selectedDocId}
            onChange={(e) => setSelectedDocId(e.target.value)}
            className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2.5 text-sm text-white"
          >
            {docs.map((d) => (
              <option key={d.id} value={d.id}>
                {d.title} ({d.authority} · {d.clause_count} clauses)
              </option>
            ))}
          </select>
        </div>
        <button
          onClick={handleExtract}
          disabled={!selectedDocId || running}
          className="flex items-center gap-2 px-5 py-2.5 rounded-xl bg-gradient-to-r from-emerald-500 to-cyan-500 text-slate-950 font-semibold text-sm disabled:opacity-50"
        >
          <Play className="w-4 h-4" />
          {running ? 'Analyzing Obligations...' : 'Run Obligation Analysis'}
        </button>
      </div>

      {running && progress && (
        <div className="mb-4 p-4 rounded-xl bg-cyan-500/10 border border-cyan-500/20 text-cyan-200 text-sm space-y-2">
          <div className="flex items-center justify-between text-xs">
            <span className="font-semibold text-cyan-300">
              {progress.message || 'Analyzing document clauses...'}
            </span>
            <span className="text-slate-300">
              {progress.total_batches > 0
                ? `Batch ${progress.current_batch}/${progress.total_batches} · ${progress.clauses_processed}/${progress.total_clauses} clauses · ${progress.obligations_extracted} obligations`
                : 'Initializing...'}
            </span>
          </div>
          <div className="w-full h-2 rounded-full bg-slate-800 overflow-hidden">
            <div
              className="h-full bg-gradient-to-r from-emerald-400 to-cyan-400 transition-all duration-500"
              style={{
                width: `${
                  progress.total_batches > 0
                    ? Math.max(5, Math.round((progress.current_batch / progress.total_batches) * 100))
                    : 10
                }%`,
              }}
            />
          </div>
        </div>
      )}

      {msg && <div className="mb-4 p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/20 text-emerald-300 text-sm">{msg}</div>}
      {err && <div className="mb-4 p-3 rounded-xl bg-red-500/10 border border-red-500/20 text-red-300 text-sm">{err}</div>}

      <GlassCard
        title={`Extracted Obligations (${filtered.length})`}
        action={
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={typeFilter}
              onChange={(e) => setTypeFilter(e.target.value)}
              className="bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-xs text-white"
            >
              <option value="ALL">All Types</option>
              <option value="MANDATORY">Mandatory</option>
              <option value="ADVISORY">Advisory</option>
              <option value="PROHIBITION">Prohibition</option>
              <option value="CONDITIONAL">Conditional</option>
            </select>
            <ExportButtons rows={filtered} filenameBase="obligations_export" />
          </div>
        }
        className="mb-6"
      >
        {filtered.length === 0 ? (
          <EmptyState
            icon={ListChecks}
            title="No obligations extracted yet"
            description="Select a document and click Run Obligation Analysis above."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-white/10 text-xs uppercase tracking-wider text-slate-400">
                  <th className="py-3 pr-4">Requirement</th>
                  <th className="py-3 pr-4">Type</th>
                  <th className="py-3 pr-4">Entity</th>
                  <th className="py-3 pr-4">Deadline</th>
                  <th className="py-3 pr-4">Citation</th>
                  <th className="py-3 pr-4">Confidence</th>
                  <th className="py-3 pr-4">Page</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/5">
                {filtered.map((o) => (
                  <tr
                    key={o.id}
                    onClick={() => setSelectedId(o.id)}
                    className={`cursor-pointer ${selectedId === o.id ? 'bg-emerald-500/10' : 'hover:bg-slate-800/60'}`}
                  >
                    <td className="py-3 pr-4 text-white min-w-[260px] max-w-xl whitespace-normal break-words leading-relaxed align-top">{o.requirement}</td>
                    <td className="py-3 pr-4"><StatusBadge value={o.obligation_type} /></td>
                    <td className="py-3 pr-4 text-slate-300">{o.applicable_entity || 'Unspecified'}</td>
                    <td className="py-3 pr-4 text-slate-400">{o.deadline_text || o.deadline_date || o.deadline_type}</td>
                    <td className="py-3 pr-4"><StatusBadge value={o.citation_status} /></td>
                    <td className="py-3 pr-4"><ConfidenceBadge score={(o as any).confidence_score} /></td>
                    <td className="py-3 pr-4 text-slate-400">{o.source_page_number || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </GlassCard>

      {activeObl && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <GlassCard title="Obligation Details">
            <div className="space-y-3 text-sm">
              <p className="text-white font-medium">{activeObl.requirement}</p>
              <div className="flex flex-wrap gap-2">
                <StatusBadge value={activeObl.obligation_type} />
                <StatusBadge value={activeObl.citation_status} />
              </div>
              <div className="text-slate-300"><strong>Responsible Function:</strong> {activeObl.responsible_function || 'Unspecified'}</div>
              <div className="text-slate-300"><strong>Deadline:</strong> {activeObl.deadline_text || activeObl.deadline_date || activeObl.deadline_type}</div>
              {activeObl.ambiguity_flag && (
                <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/20 text-amber-300 text-xs">
                  Ambiguity noted: {activeObl.ambiguity_reason || 'Flagged for compliance officer review.'}
                </div>
              )}
            </div>
          </GlassCard>

          <GlassCard title="Verified Source Quotation">
            <div className="text-xs text-slate-400 mb-2">
              Clause: {clausesById[activeObl.clause_id]?.clause_number || 'Unnumbered'} · Page {activeObl.source_page_number || '—'}
            </div>
            <div className="p-4 rounded-xl bg-slate-900/80 border border-slate-700 text-sm text-slate-200 whitespace-pre-wrap">
              {activeObl.source_quote}
            </div>
          </GlassCard>
        </div>
      )}
    </AppShell>
  );
}
