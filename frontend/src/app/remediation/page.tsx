'use client';

import React, { useEffect, useState } from 'react';
import { RefreshCw, Upload, CheckCircle2 } from 'lucide-react';
import { AppShell } from '@/components/AppShell';
import { EmptyState, ExportButtons, GlassCard, StatusBadge } from '@/components/ui';
import { API_BASE, apiGet, apiPost, apiUpload } from '@/lib/api';

export default function RemediationPage() {
  const [metrics, setMetrics] = useState<any>(null);
  const [actions, setActions] = useState<any[]>([]);
  const [selectedId, setSelectedId] = useState('');
  const [details, setDetails] = useState<{ evidence: any[]; blockers: any[]; events: any[] }>({
    evidence: [],
    blockers: [],
    events: [],
  });
  const [newStatus, setNewStatus] = useState('IN_PROGRESS');
  const [progressPct, setProgressPct] = useState(50);
  const [notes, setNotes] = useState('');
  const [evFile, setEvFile] = useState<File | null>(null);
  const [evTitle, setEvTitle] = useState('');
  const [evDesc, setEvDesc] = useState('');
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const loadSummary = async () => {
    const res = await apiGet<any>('/api/remediation/summary');
    setMetrics(res.metrics);
    setActions(res.actions);
    if (res.actions.length > 0 && !selectedId) {
      setSelectedId(res.actions[0].id);
    }
  };

  const loadDetails = async (aid: string) => {
    if (!aid) return;
    const d = await apiGet<any>(`/api/remediation/actions/${aid}/details`);
    setDetails(d);
  };

  useEffect(() => {
    loadSummary().catch((e) => setErr(e.message));
  }, []);

  useEffect(() => {
    loadDetails(selectedId).catch(() => {});
  }, [selectedId]);

  const active = actions.find((a) => a.id === selectedId) || actions[0];

  const handleProgress = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!active) return;
    setErr(null);
    setMsg(null);
    try {
      await apiPost(`/api/remediation/actions/${active.id}/progress`, {
        new_status: newStatus,
        progress_percentage: progressPct,
        implementation_notes: notes,
        expected_remediation_version: active.remediation_version,
      });
      setMsg('Remediation progress updated.');
      await loadSummary();
      await loadDetails(active.id);
    } catch (e: any) {
      setErr(e.message);
    }
  };

  const handleUploadEvidence = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!active || !evFile) return;
    setErr(null);
    setMsg(null);
    try {
      const fd = new FormData();
      fd.append('file', evFile);
      fd.append('evidence_type', 'POLICY_DOCUMENT');
      fd.append('title', evTitle || evFile.name);
      fd.append('description', evDesc || 'Supporting implementation evidence');
      await apiUpload(`/api/remediation/actions/${active.id}/evidence`, fd);
      setMsg('Evidence uploaded and awaiting verification.');
      setEvFile(null);
      setEvTitle('');
      setEvDesc('');
      await loadDetails(active.id);
    } catch (e: any) {
      setErr(e.message);
    }
  };

  return (
    <AppShell
      title="Remediation Tracking"
      subtitle="Track approved corrective actions, collect implementation evidence, and verify closure"
    >
      {msg && <div className="mb-4 p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/20 text-emerald-300 text-sm">{msg}</div>}
      {err && <div className="mb-4 p-3 rounded-xl bg-red-500/10 border border-red-500/20 text-red-300 text-sm">{err}</div>}

      {metrics && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 mb-6">
          <div className="bg-[#1e293b]/50 rounded-2xl p-4 border border-slate-700">
            <div className="text-xs text-slate-400 uppercase">Approved Actions</div>
            <div className="text-2xl font-bold text-white mt-1">{metrics.total_approved_actions}</div>
          </div>
          <div className="bg-[#1e293b]/50 rounded-2xl p-4 border border-slate-700">
            <div className="text-xs text-slate-400 uppercase">Overdue</div>
            <div className="text-2xl font-bold text-red-400 mt-1">{metrics.overdue_count}</div>
          </div>
          <div className="bg-[#1e293b]/50 rounded-2xl p-4 border border-slate-700">
            <div className="text-xs text-slate-400 uppercase">On Track</div>
            <div className="text-2xl font-bold text-emerald-400 mt-1">{metrics.on_track_count}</div>
          </div>
          <div className="bg-[#1e293b]/50 rounded-2xl p-4 border border-slate-700">
            <div className="text-xs text-slate-400 uppercase">Completed</div>
            <div className="text-2xl font-bold text-cyan-400 mt-1">{metrics.status_counts?.COMPLETED || 0}</div>
          </div>
        </div>
      )}

      {actions.length === 0 ? (
        <GlassCard>
          <EmptyState
            icon={RefreshCw}
            title="No approved corrective actions in remediation"
            description="Approve corrective actions on the Review & Approvals page first."
          />
        </GlassCard>
      ) : (
        <div className="space-y-6">
          <GlassCard
            title="Approved Remediation Queue"
            action={<ExportButtons rows={actions} filenameBase="remediation_actions_export" />}
          >
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="border-b border-white/10 text-xs uppercase text-slate-400">
                    <th className="py-3 pr-4">Title</th>
                    <th className="py-3 pr-4">Status</th>
                    <th className="py-3 pr-4">Progress</th>
                    <th className="py-3 pr-4">Owner Role</th>
                    <th className="py-3 pr-4">Target Date</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/5">
                  {actions.map((a) => (
                    <tr
                      key={a.id}
                      onClick={() => setSelectedId(a.id)}
                      className={`cursor-pointer ${active?.id === a.id ? 'bg-emerald-500/10' : 'hover:bg-slate-800/50'}`}
                    >
                      <td className="py-3 pr-4 text-white font-medium min-w-[240px] max-w-xl whitespace-normal break-words leading-relaxed align-top">
                        {a.approved_action_title || a.action_title || a.action_description}
                      </td>
                      <td className="py-3 pr-4"><StatusBadge value={a.remediation_status} /></td>
                      <td className="py-3 pr-4 text-slate-300">{a.progress_percentage}%</td>
                      <td className="py-3 pr-4 text-slate-300">{a.assigned_role || a.approved_owner_role || a.owner_role || '—'}</td>
                      <td className="py-3 pr-4 text-slate-400">{a.due_status?.effective_due_date || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </GlassCard>

          {active && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
              <GlassCard title="Update Progress">
                <form onSubmit={handleProgress} className="space-y-3">
                  <select
                    value={newStatus}
                    onChange={(e) => setNewStatus(e.target.value)}
                    className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-sm text-white"
                  >
                    {['IN_PROGRESS', 'BLOCKED', 'PENDING_EVIDENCE', 'EVIDENCE_SUBMITTED', 'VERIFICATION_IN_PROGRESS', 'REWORK_REQUIRED'].map((s) => (
                      <option key={s} value={s}>{s.replace(/_/g, ' ')}</option>
                    ))}
                  </select>
                  <div>
                    <label className="block text-xs text-slate-400 mb-1">Progress: {progressPct}%</label>
                    <input
                      type="range"
                      min={0}
                      max={100}
                      value={progressPct}
                      onChange={(e) => setProgressPct(Number(e.target.value))}
                      className="w-full accent-emerald-400"
                    />
                  </div>
                  <textarea
                    value={notes}
                    onChange={(e) => setNotes(e.target.value)}
                    rows={3}
                    placeholder="Implementation notes..."
                    className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-sm text-white"
                  />
                  <button type="submit" className="w-full py-2.5 rounded-xl bg-emerald-500 text-slate-950 font-semibold text-sm">
                    Save Progress
                  </button>
                </form>
              </GlassCard>

              <GlassCard title={`Evidence (${details.evidence.length})`}>
                <form onSubmit={handleUploadEvidence} className="space-y-3 mb-4">
                  <label className="block border-2 border-dashed border-slate-600 rounded-xl p-3 text-center cursor-pointer bg-slate-900/50">
                    <Upload className="w-4 h-4 text-emerald-400 mx-auto mb-1" />
                    <span className="text-xs text-slate-300">{evFile ? evFile.name : 'Select evidence file'}</span>
                    <input type="file" className="hidden" onChange={(e) => setEvFile(e.target.files?.[0] || null)} />
                  </label>
                  <input
                    type="text"
                    value={evTitle}
                    onChange={(e) => setEvTitle(e.target.value)}
                    placeholder="Evidence title"
                    className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white"
                  />
                  <input
                    type="text"
                    value={evDesc}
                    onChange={(e) => setEvDesc(e.target.value)}
                    placeholder="What does this evidence demonstrate?"
                    className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white"
                  />
                  <button type="submit" disabled={!evFile} className="w-full py-2 rounded-xl bg-cyan-500 text-slate-950 font-semibold text-xs disabled:opacity-50">
                    Submit Evidence
                  </button>
                </form>

                <div className="space-y-2">
                  {details.evidence.map((ev) => (
                    <div key={ev.id} className="p-3 rounded-xl bg-slate-900/70 border border-white/5 flex items-center justify-between gap-2 text-xs">
                      <div>
                        <div className="text-white font-medium">{ev.title}</div>
                        <a
                          href={`${API_BASE}/api/remediation/evidence/${ev.id}/download?action_id=${active.id}`}
                          className="text-cyan-400 hover:underline"
                        >
                          Download {ev.original_file_name}
                        </a>
                      </div>
                      <StatusBadge value={ev.evidence_status} />
                    </div>
                  ))}
                </div>
              </GlassCard>
            </div>
          )}
        </div>
      )}
    </AppShell>
  );
}
