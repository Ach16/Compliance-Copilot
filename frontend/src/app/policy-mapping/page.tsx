'use client';

import React, { useEffect, useState } from 'react';
import { GitBranch, Play, RefreshCw, Upload } from 'lucide-react';
import { AppShell } from '@/components/AppShell';
import { EmptyState, GlassCard, StatusBadge } from '@/components/ui';
import { apiGet, apiPost, apiUpload } from '@/lib/api';

export default function PolicyMappingPage() {
  const [policies, setPolicies] = useState<any[]>([]);
  const [docs, setDocs] = useState<any[]>([]);
  const [selectedDocId, setSelectedDocId] = useState('');
  const [mappings, setMappings] = useState<any[]>([]);
  const [obligations, setObligations] = useState<Record<string, any>>({});
  const [policyMap, setPolicyMap] = useState<Record<string, any>>({});
  const [file, setFile] = useState<File | null>(null);
  const [polTitle, setPolTitle] = useState('');
  const [dept, setDept] = useState('');
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const loadPolicies = async () => {
    const res = await apiGet<{ policies: any[] }>('/api/policies');
    setPolicies(res.policies);
  };

  useEffect(() => {
    loadPolicies().catch(() => {});
    apiGet<any[]>('/api/documents').then((d) => {
      setDocs(d);
      if (d[0]) setSelectedDocId(d[0].id);
    });
  }, []);

  const loadMappings = async (docId: string) => {
    if (!docId) return;
    const res = await apiGet<any>(`/api/mappings?document_id=${docId}`);
    setMappings(res.mappings);
    setObligations(res.obligations);
    setPolicyMap(res.policies);
  };

  useEffect(() => {
    loadMappings(selectedDocId).catch(() => {});
  }, [selectedDocId]);

  const handleUploadPolicy = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!file) return;
    setBusy(true);
    setErr(null);
    try {
      const fd = new FormData();
      fd.append('file', file);
      fd.append('title', polTitle);
      fd.append('department', dept);
      await apiUpload('/api/policies/upload', fd);
      setMsg('Internal policy uploaded. Click Reindex Policies to include it in coverage matching.');
      setFile(null);
      setPolTitle('');
      await loadPolicies();
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleReindex = async () => {
    setBusy(true);
    setErr(null);
    try {
      const stats = await apiPost<any>('/api/policies/reindex', { force: false });
      setMsg(`Policy index updated (${stats.active_policies} active policies).`);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleRunMapping = async () => {
    setBusy(true);
    setErr(null);
    try {
      const sum = await apiPost<any>('/api/mappings/run', { document_id: selectedDocId, top_k: 5 });
      setMsg(`Mapping complete: ${sum.total_mappings_created} mapping(s) created.`);
      await loadMappings(selectedDocId);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <AppShell
      title="Policy Mapping"
      subtitle="Manage internal policies and controls, and evaluate obligation coverage against supporting evidence"
    >
      {msg && <div className="mb-4 p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/20 text-emerald-300 text-sm">{msg}</div>}
      {err && <div className="mb-4 p-3 rounded-xl bg-red-500/10 border border-red-500/20 text-red-300 text-sm">{err}</div>}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 mb-8">
        <GlassCard title="Upload Internal Policy">
          <form onSubmit={handleUploadPolicy} className="space-y-3">
            <label className="block border-2 border-dashed border-slate-600 rounded-xl p-4 text-center cursor-pointer bg-slate-900/50">
              <Upload className="w-5 h-5 text-emerald-400 mx-auto mb-1" />
              <span className="text-xs text-slate-300">{file ? file.name : 'Select PDF or TXT policy'}</span>
              <input type="file" accept=".pdf,.txt" className="hidden" onChange={(e) => setFile(e.target.files?.[0] || null)} />
            </label>
            <input
              type="text"
              value={polTitle}
              onChange={(e) => setPolTitle(e.target.value)}
              placeholder="Policy Title"
              className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-sm text-white"
            />
            <input
              type="text"
              value={dept}
              onChange={(e) => setDept(e.target.value)}
              placeholder="Department (optional)"
              className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-sm text-white"
            />
            <div className="flex gap-2">
              <button type="submit" disabled={!file || busy} className="flex-1 py-2 rounded-xl bg-emerald-500 text-slate-950 font-semibold text-xs disabled:opacity-50">
                Upload Policy
              </button>
              <button type="button" onClick={handleReindex} disabled={busy} className="flex items-center gap-1.5 px-3 py-2 rounded-xl bg-slate-800 border border-slate-600 text-xs text-white hover:bg-slate-700">
                <RefreshCw className="w-3.5 h-3.5" /> Reindex
              </button>
            </div>
          </form>
        </GlassCard>

        <GlassCard title={`Internal Policy Inventory (${policies.length})`} className="lg:col-span-2">
          {policies.length === 0 ? (
            <EmptyState icon={GitBranch} title="No policies uploaded" description="Upload internal policies or control documents on the left." />
          ) : (
            <div className="overflow-x-auto max-h-64 overflow-y-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="border-b border-white/10 text-xs uppercase text-slate-400">
                    <th className="py-2 pr-4">Title</th>
                    <th className="py-2 pr-4">Type</th>
                    <th className="py-2 pr-4">Department</th>
                    <th className="py-2 pr-4">Version</th>
                    <th className="py-2 pr-4">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/5">
                  {policies.map((p) => (
                    <tr key={p.id}>
                      <td className="py-2 pr-4 text-white font-medium">{p.title || p.source}</td>
                      <td className="py-2 pr-4 text-slate-300">{p.source_type}</td>
                      <td className="py-2 pr-4 text-slate-400">{p.department || '—'}</td>
                      <td className="py-2 pr-4 text-slate-300">v{p.version_number}</td>
                      <td className="py-2 pr-4"><StatusBadge value={p.status} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </GlassCard>
      </div>

      <GlassCard
        title="Obligation-to-Policy Coverage"
        action={
          <div className="flex items-center gap-3">
            <select
              value={selectedDocId}
              onChange={(e) => setSelectedDocId(e.target.value)}
              className="bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-xs text-white"
            >
              {docs.map((d) => <option key={d.id} value={d.id}>{d.title}</option>)}
            </select>
            <button
              onClick={handleRunMapping}
              disabled={!selectedDocId || busy}
              className="flex items-center gap-1.5 px-4 py-1.5 rounded-lg bg-gradient-to-r from-emerald-500 to-cyan-500 text-slate-950 font-semibold text-xs disabled:opacity-50"
            >
              <Play className="w-3.5 h-3.5" /> Run Policy Mapping
            </button>
          </div>
        }
      >
        {mappings.length === 0 ? (
          <EmptyState icon={GitBranch} title="No policy mappings yet" description="Select a regulatory document and run Policy Mapping." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-white/10 text-xs uppercase text-slate-400">
                  <th className="py-3 pr-4">Obligation</th>
                  <th className="py-3 pr-4">Mapped Policy</th>
                  <th className="py-3 pr-4">Section</th>
                  <th className="py-3 pr-4">Coverage</th>
                  <th className="py-3 pr-4">Evidence Verification</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/5">
                {mappings.map((m) => (
                  <tr key={m.id} className="hover:bg-slate-800/50">
                    <td className="py-3 pr-4 text-white max-w-md truncate">{obligations[m.obligation_id]?.requirement || m.obligation_id}</td>
                    <td className="py-3 pr-4 text-slate-300">{policyMap[m.policy_id]?.title || m.policy_id}</td>
                    <td className="py-3 pr-4 text-slate-400">{m.section_reference || '—'}</td>
                    <td className="py-3 pr-4"><StatusBadge value={m.coverage_status} /></td>
                    <td className="py-3 pr-4"><StatusBadge value={m.evidence_verification_status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </GlassCard>
    </AppShell>
  );
}
