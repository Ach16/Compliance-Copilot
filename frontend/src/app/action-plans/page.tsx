'use client';

import React, { useEffect, useState } from 'react';
import { ClipboardList, Play } from 'lucide-react';
import { AppShell } from '@/components/AppShell';
import { ConfidenceBadge, EmptyState, ExportButtons, GlassCard, StatusBadge } from '@/components/ui';
import { apiGet, apiPost } from '@/lib/api';

export default function ActionPlansPage() {
  const [docs, setDocs] = useState<any[]>([]);
  const [selectedDocId, setSelectedDocId] = useState('');
  const [findings, setFindings] = useState<any[]>([]);
  const [actions, setActions] = useState<any[]>([]);
  const [amendments, setAmendments] = useState<any[]>([]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    apiGet<any[]>('/api/documents').then((d) => {
      setDocs(d);
      if (d[0]) setSelectedDocId(d[0].id);
    });
  }, []);

  const loadData = async (docId: string) => {
    if (!docId) return;
    const res = await apiGet<any>(`/api/actions?document_id=${docId}`);
    setFindings(res.findings);
    setActions(res.actions);
    setAmendments(res.amendments);
  };

  useEffect(() => {
    loadData(selectedDocId).catch(() => {});
  }, [selectedDocId]);

  const handleGenerate = async () => {
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const sum = await apiPost<any>('/api/actions/generate', {
        document_id: selectedDocId,
        finding_ids: findings.map((f) => f.id),
        force_regenerate: actions.length > 0 || amendments.length > 0,
        repository_complete: true,
        generate_amendments: true,
      });
      setMsg(`Generated ${sum.actions_created} action draft(s) and ${sum.amendments_created} policy amendment draft(s).`);
      await loadData(selectedDocId);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <AppShell
      title="Action Plans"
      subtitle="Draft corrective action plans and policy amendment proposals pending compliance officer approval"
    >
      <div className="mb-6 p-4 rounded-xl bg-amber-500/10 border border-amber-500/20 text-amber-300 text-xs">
        All outputs below are <strong>draft recommendations — NOT APPROVED</strong>. Approve items on the Review &amp; Approvals page before remediation begins.
      </div>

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
          onClick={handleGenerate}
          disabled={!selectedDocId || findings.length === 0 || busy}
          className="flex items-center gap-2 px-5 py-2.5 rounded-xl bg-gradient-to-r from-emerald-500 to-cyan-500 text-slate-950 font-semibold text-sm disabled:opacity-50"
        >
          <Play className="w-4 h-4" />
          {busy ? 'Generating Drafts...' : 'Generate Action Plans'}
        </button>
      </div>

      {msg && <div className="mb-4 p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/20 text-emerald-300 text-sm">{msg}</div>}
      {err && <div className="mb-4 p-3 rounded-xl bg-red-500/10 border border-red-500/20 text-red-300 text-sm">{err}</div>}

      <div className="grid grid-cols-1 gap-6">
        <GlassCard
          title={`Draft Corrective Actions (${actions.length})`}
          action={<ExportButtons rows={actions} filenameBase="corrective_actions_export" />}
        >
          {actions.length === 0 ? (
            <EmptyState icon={ClipboardList} title="No corrective action drafts yet" description="Run Gap Analysis first, then click Generate Action Plans." />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="border-b border-white/10 text-xs uppercase text-slate-400">
                    <th className="py-3 pr-4">Title</th>
                    <th className="py-3 pr-4">Department</th>
                    <th className="py-3 pr-4">Owner Role</th>
                    <th className="py-3 pr-4">Priority</th>
                    <th className="py-3 pr-4">Confidence</th>
                    <th className="py-3 pr-4">Suggested Due</th>
                    <th className="py-3 pr-4">Review State</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/5">
                  {actions.map((a) => (
                    <tr key={a.id} className="hover:bg-slate-800/50">
                      <td className="py-3 pr-4 text-white font-medium min-w-[240px] max-w-xl whitespace-normal break-words leading-relaxed align-top">{a.action_title || a.action_description}</td>
                      <td className="py-3 pr-4 text-slate-300">{a.department || '—'}</td>
                      <td className="py-3 pr-4 text-slate-300">{a.owner_role || '—'}</td>
                      <td className="py-3 pr-4 text-slate-300">{a.priority || '—'}</td>
                      <td className="py-3 pr-4"><ConfidenceBadge score={a.confidence_score} /></td>
                      <td className="py-3 pr-4 text-slate-400">{a.suggested_due_date || '—'}</td>
                      <td className="py-3 pr-4"><StatusBadge value={a.review_state} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </GlassCard>

        <GlassCard
          title={`Policy Amendment Drafts (${amendments.length})`}
          action={<ExportButtons rows={amendments} filenameBase="policy_amendments_export" />}
        >
          {amendments.length === 0 ? (
            <EmptyState icon={ClipboardList} title="No policy amendment drafts" description="Amendment proposals appear here when gaps require policy updates." />
          ) : (
            <div className="space-y-4">
              {[...amendments]
                .sort((a, b) => {
                  const aDraft = a.amendment_type !== 'MANUAL_REVIEW_REQUIRED' ? 0 : 1;
                  const bDraft = b.amendment_type !== 'MANUAL_REVIEW_REQUIRED' ? 0 : 1;
                  return aDraft - bDraft;
                })
                .map((am) => (
                <div key={am.id} className="p-4 rounded-xl bg-slate-900/70 border border-slate-700 space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <div className="font-semibold text-white text-sm">{am.amendment_title}</div>
                    <div className="flex items-center gap-1.5">
                      <ConfidenceBadge score={am.confidence_score} />
                      <StatusBadge value={am.review_state} />
                    </div>
                  </div>
                  <div className="text-xs text-slate-400">Section: {am.target_section || 'N/A'} · Type: {am.amendment_type}</div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-2">
                    <div className="p-3 rounded-lg bg-slate-950/70 border border-white/5 text-xs text-slate-300">
                      <div className="text-slate-500 uppercase mb-1">Existing Wording</div>
                      {am.existing_wording || '(New policy provision)'}
                    </div>
                    <div className="p-3 rounded-lg bg-emerald-950/20 border border-emerald-500/20 text-xs text-slate-200">
                      <div className="text-emerald-400 uppercase mb-1">Proposed Draft Wording</div>
                      {am.proposed_wording || (
                        <span className="text-amber-300/90">
                          {am.amendment_rationale || am.review_notes || 'Pending manual review before drafting policy wording.'}
                        </span>
                      )}
                    </div>
                  </div>
                  {am.proposed_wording && am.amendment_rationale && (
                    <div className="text-xs text-slate-400 pt-1">
                      <span className="text-slate-500 uppercase mr-1.5">Rationale:</span>
                      {am.amendment_rationale}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </GlassCard>
      </div>
    </AppShell>
  );
}
