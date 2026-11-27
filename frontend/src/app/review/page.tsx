'use client';

import React, { useEffect, useState } from 'react';
import { ShieldCheck } from 'lucide-react';
import { AppShell } from '@/components/AppShell';
import { ConfidenceBadge, EmptyState, ExportButtons, GlassCard, StatusBadge } from '@/components/ui';
import { apiGet, apiPost } from '@/lib/api';

export default function ReviewPage() {
  const [tab, setTab] = useState<'findings' | 'actions' | 'amendments' | 'audit'>('findings');
  const [reviewer, setReviewer] = useState<any>(null);
  const [findings, setFindings] = useState<any[]>([]);
  const [actions, setActions] = useState<any[]>([]);
  const [amendments, setAmendments] = useState<any[]>([]);
  const [audit, setAudit] = useState<any[]>([]);
  const [selectedId, setSelectedId] = useState('');
  const [decision, setDecision] = useState('APPROVE');
  const [comment, setComment] = useState('');
  const [ackLimits, setAckLimits] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const loadAll = async () => {
    const [sumRes, fRes, aRes, amRes, auRes] = await Promise.all([
      apiGet<any>('/api/review/summary'),
      apiGet<any[]>('/api/review/findings'),
      apiGet<any[]>('/api/review/actions'),
      apiGet<any[]>('/api/review/amendments'),
      apiGet<any[]>('/api/review/audit'),
    ]);
    setReviewer(sumRes.reviewer);
    setFindings(fRes);
    setActions(aRes);
    setAmendments(amRes);
    setAudit(auRes);
  };

  useEffect(() => {
    loadAll().catch((e) => setErr(e.message));
  }, []);

  const currentList = tab === 'findings' ? findings : tab === 'actions' ? actions : amendments;
  const selectedItem = currentList.find((i) => i.id === selectedId) || currentList[0];

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedItem || !confirm) {
      setErr('Please select an item and check the confirmation box.');
      return;
    }
    setErr(null);
    setMsg(null);
    try {
      if (tab === 'findings') {
        await apiPost(`/api/review/findings/${selectedItem.id}/decide`, {
          decision,
          comment,
          expected_review_version: selectedItem.review_version,
          acknowledge_limitations: ackLimits,
        });
      } else if (tab === 'actions') {
        await apiPost(`/api/review/actions/${selectedItem.id}/decide`, {
          decision,
          comment,
          expected_review_version: selectedItem.review_version,
        });
      } else if (tab === 'amendments') {
        await apiPost(`/api/review/amendments/${selectedItem.id}/decide`, {
          decision,
          comment,
          expected_review_version: selectedItem.review_version,
        });
      }
      setMsg(`Decision "${decision}" recorded in immutable audit log.`);
      setComment('');
      setConfirm(false);
      await loadAll();
    } catch (e: any) {
      setErr(e.message);
    }
  };

  return (
    <AppShell
      title="Review & Approvals"
      subtitle="Human-in-the-loop compliance officer governance for findings, corrective actions, and policy amendments"
    >
      {reviewer && (
        <div className="mb-6 p-3.5 rounded-xl bg-blue-500/10 border border-blue-500/20 text-xs text-blue-300">
          Active Reviewer: <strong className="text-white">{reviewer.display_name}</strong> ({reviewer.role}) · All decisions are immutably audit-logged.
        </div>
      )}

      {msg && <div className="mb-4 p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/20 text-emerald-300 text-sm">{msg}</div>}
      {err && <div className="mb-4 p-3 rounded-xl bg-red-500/10 border border-red-500/20 text-red-300 text-sm">{err}</div>}

      <div className="flex flex-wrap gap-2 mb-6">
        {[
          { key: 'findings', label: `Findings (${findings.length})` },
          { key: 'actions', label: `Corrective Actions (${actions.length})` },
          { key: 'amendments', label: `Policy Amendments (${amendments.length})` },
          { key: 'audit', label: `Audit History (${audit.length})` },
        ].map((t) => (
          <button
            key={t.key}
            onClick={() => { setTab(t.key as any); setSelectedId(''); }}
            className={`px-4 py-2 rounded-xl text-xs font-semibold border transition-all ${
              tab === t.key
                ? 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30'
                : 'bg-slate-900/70 text-slate-400 border-slate-700 hover:text-white'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === 'audit' ? (
        <GlassCard
          title="Append-Only Audit Log"
          action={<ExportButtons rows={audit} filenameBase="review_audit_log_export" />}
        >
          {audit.length === 0 ? (
            <EmptyState icon={ShieldCheck} title="No audit events yet" description="Officer review decisions will appear here." />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="border-b border-white/10 text-xs uppercase text-slate-400">
                    <th className="py-3 pr-4">Timestamp</th>
                    <th className="py-3 pr-4">Entity</th>
                    <th className="py-3 pr-4">Reviewer</th>
                    <th className="py-3 pr-4">Decision</th>
                    <th className="py-3 pr-4">Transition</th>
                    <th className="py-3 pr-4">Comment</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/5">
                  {audit.map((ev) => (
                    <tr key={ev.id}>
                      <td className="py-3 pr-4 text-slate-400 text-xs">{ev.timestamp}</td>
                      <td className="py-3 pr-4 text-white">{ev.entity_type} ({ev.entity_id.slice(0, 8)})</td>
                      <td className="py-3 pr-4 text-slate-300">{ev.reviewer_display_name || ev.reviewer_id}</td>
                      <td className="py-3 pr-4"><StatusBadge value={ev.decision} /></td>
                      <td className="py-3 pr-4 text-slate-300 text-xs">{ev.previous_state || '—'} → {ev.new_state || '—'}</td>
                      <td className="py-3 pr-4 text-slate-400 text-xs">{ev.comment || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </GlassCard>
      ) : currentList.length === 0 ? (
        <GlassCard>
          <EmptyState icon={ShieldCheck} title="Queue is empty" description="No items currently available in this review queue." />
        </GlassCard>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <GlassCard
            title="Review Queue"
            className="lg:col-span-2"
            action={<ExportButtons rows={currentList} filenameBase={`review_${tab}_export`} />}
          >
            <div className="space-y-2 max-h-[500px] overflow-y-auto pr-1">
              {currentList.map((item) => {
                const isSel = selectedItem?.id === item.id;
                const title =
                  item.analysis_summary ||
                  item.action_title ||
                  item.action_description ||
                  item.amendment_title ||
                  item.id;
                return (
                  <div
                    key={item.id}
                    onClick={() => setSelectedId(item.id)}
                    className={`p-4 rounded-xl border cursor-pointer transition-all ${
                      isSel
                        ? 'bg-emerald-500/10 border-emerald-500/30'
                        : 'bg-slate-900/60 border-white/5 hover:border-slate-600'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2 mb-1.5">
                      <span className="text-xs text-slate-400 font-mono">#{item.id.slice(0, 8)} · v{item.review_version}</span>
                      <div className="flex items-center gap-1.5">
                        <ConfidenceBadge score={item.confidence_score} />
                        <StatusBadge value={item.review_state} />
                      </div>
                    </div>
                    <div className="text-sm font-medium text-white">{title}</div>
                  </div>
                );
              })}
            </div>
          </GlassCard>

          <GlassCard title="Record Decision">
            {selectedItem && (
              <form onSubmit={handleSubmit} className="space-y-4">
                <div className="text-xs text-slate-300 bg-slate-900/70 p-3 rounded-xl border border-white/5">
                  <div className="text-slate-400 mb-1">Current State</div>
                  <StatusBadge value={selectedItem.review_state} />
                </div>

                <div>
                  <label className="block text-xs text-slate-400 mb-1">Decision</label>
                  <select
                    value={decision}
                    onChange={(e) => setDecision(e.target.value)}
                    className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-sm text-white"
                  >
                    <option value="START_REVIEW">Start Review</option>
                    <option value="APPROVE">Approve</option>
                    <option value="REJECT">Reject</option>
                    {tab === 'findings' ? (
                      <option value="REQUEST_REANALYSIS">Request Re-analysis</option>
                    ) : (
                      <option value="REQUEST_REVISION">Request Revision</option>
                    )}
                  </select>
                </div>

                {tab === 'findings' && selectedItem.limitations?.length > 0 && (
                  <label className="flex items-start gap-2 text-xs text-amber-300">
                    <input
                      type="checkbox"
                      checked={ackLimits}
                      onChange={(e) => setAckLimits(e.target.checked)}
                      className="mt-0.5"
                    />
                    <span>Acknowledge evidence/citation limitations ({selectedItem.limitations.join('; ')})</span>
                  </label>
                )}

                <div>
                  <label className="block text-xs text-slate-400 mb-1">Reviewer Comment</label>
                  <textarea
                    value={comment}
                    onChange={(e) => setComment(e.target.value)}
                    rows={3}
                    placeholder="Required for Reject or Revision..."
                    className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-sm text-white"
                  />
                </div>

                <label className="flex items-center gap-2 text-xs text-slate-300">
                  <input
                    type="checkbox"
                    checked={confirm}
                    onChange={(e) => setConfirm(e.target.checked)}
                  />
                  <span>Confirm audit-logged review decision</span>
                </label>

                <button
                  type="submit"
                  className="w-full py-2.5 rounded-xl bg-gradient-to-r from-emerald-500 to-cyan-500 text-slate-950 font-semibold text-sm"
                >
                  Submit Decision
                </button>
              </form>
            )}
          </GlassCard>
        </div>
      )}
    </AppShell>
  );
}
