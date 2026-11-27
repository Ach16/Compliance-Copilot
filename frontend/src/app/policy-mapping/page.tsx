'use client';

import React, { useEffect, useState } from 'react';
import { GitBranch, Play, RefreshCw, Upload, FolderOpen } from 'lucide-react';
import { AppShell } from '@/components/AppShell';
import { ConfidenceBadge, EmptyState, ExportButtons, GlassCard, StatusBadge } from '@/components/ui';
import { apiGet, apiPost, apiUpload } from '@/lib/api';

const DOC_CATEGORIES = [
  { label: 'Internal Policy', sourceType: 'POLICY', category: 'Internal Policy' },
  { label: 'Control Register', sourceType: 'CONTROL', category: 'Control Register' },
  { label: 'Organization Profile', sourceType: 'STANDARD', category: 'Organization Profile' },
  { label: 'Department & Owner-Role Reference', sourceType: 'GUIDELINE', category: 'Department & Owner-Role Reference' },
] as const;

export default function PolicyMappingPage() {
  const [policies, setPolicies] = useState<any[]>([]);
  const [consistency, setConsistency] = useState<any>(null);
  const [docs, setDocs] = useState<any[]>([]);
  const [selectedDocId, setSelectedDocId] = useState('');
  const [mappings, setMappings] = useState<any[]>([]);
  const [obligations, setObligations] = useState<Record<string, any>>({});
  const [policyMap, setPolicyMap] = useState<Record<string, any>>({});
  const [file, setFile] = useState<File | null>(null);
  const [polTitle, setPolTitle] = useState('');
  const [docCategory, setDocCategory] = useState<string>('Internal Policy');
  const [dept, setDept] = useState('');
  const [inventoryFilter, setInventoryFilter] = useState<string>('ALL');
  const [folderStatus, setFolderStatus] = useState<any>(null);
  const [showFolderPanel, setShowFolderPanel] = useState(false);
  const [folderIngesting, setFolderIngesting] = useState(false);
  const [bulkResult, setBulkResult] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  // Control Entry Form State
  const [activeTab, setActiveTab] = useState<'policy' | 'control'>('policy');
  const [ctrlId, setCtrlId] = useState('');
  const [ctrlTitle, setCtrlTitle] = useState('');
  const [ctrlDesc, setCtrlDesc] = useState('');
  const [ctrlDept, setCtrlDept] = useState('');
  const [ctrlOwner, setCtrlOwner] = useState('');
  const [ctrlFreq, setCtrlFreq] = useState('');
  const [ctrlObj, setCtrlObj] = useState('');

  const loadPolicies = async () => {
    const res = await apiGet<{ policies: any[]; consistency?: any }>('/api/policies');
    setPolicies(res.policies);
    if (res.consistency) setConsistency(res.consistency);
  };

  const loadFolderStatus = async () => {
    try {
      const s = await apiGet<any>('/api/policies/folder-status');
      setFolderStatus(s);
    } catch {
      setFolderStatus(null);
    }
  };

  useEffect(() => {
    loadPolicies().catch(() => {});
    loadFolderStatus();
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
      const catMeta = DOC_CATEGORIES.find((c) => c.category === docCategory) || DOC_CATEGORIES[0];
      const fd = new FormData();
      fd.append('file', file);
      fd.append('title', polTitle);
      fd.append('source_type', catMeta.sourceType);
      fd.append('policy_category', catMeta.category);
      fd.append('department', dept);
      await apiUpload('/api/policies/upload', fd);
      setMsg(`${catMeta.category} uploaded. Click Reindex to include it in coverage matching.`);
      setFile(null);
      setPolTitle('');
      await loadPolicies();
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleBulkFolderIngest = async () => {
    setFolderIngesting(true);
    setBulkResult(null);
    setErr(null);
    setMsg(null);
    try {
      const fd = new FormData();
      fd.append('folder', 'compliance_documents');
      const res = await apiUpload<any>('/api/policies/ingest-folder', fd);
      setBulkResult(res);
      setMsg(res.message);
      await loadPolicies();
      await loadFolderStatus();
    } catch (e: any) {
      setErr(`Folder ingest failed: ${e.message}`);
    } finally {
      setFolderIngesting(false);
    }
  };

  const handleAddControl = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!ctrlId || !ctrlTitle || !ctrlDesc) {
      setErr('Please fill in Control ID, Title, and Description.');
      return;
    }
    setBusy(true);
    setErr(null);
    try {
      await apiPost('/api/policies/control', {
        control_id: ctrlId,
        title: ctrlTitle,
        description: ctrlDesc,
        department: ctrlDept || null,
        owner_role: ctrlOwner || null,
        control_frequency: ctrlFreq || null,
        control_objective: ctrlObj || null,
      });
      setMsg(`Control ${ctrlId} successfully saved. Click Reindex to update coverage matching.`);
      setCtrlId('');
      setCtrlTitle('');
      setCtrlDesc('');
      setCtrlDept('');
      setCtrlOwner('');
      setCtrlFreq('');
      setCtrlObj('');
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
    setMsg('Reindexing active policies & references...');
    try {
      const stats = await apiPost<any>('/api/policies/reindex', { force: false });
      setMsg(`Policy index updated (${stats.active_policies} active documents, ${stats.chunks_embedded ?? 0} chunks embedded).`);
      await loadPolicies();
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleRunMapping = async () => {
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      if (consistency && !consistency.is_consistent) {
        setMsg('Vector index needs update — indexing policies first...');
        await apiPost<any>('/api/policies/reindex', { force: false });
        await loadPolicies();
      }
      setMsg('Running semantic retrieval & AI policy mapping...');
      const sum = await apiPost<any>('/api/mappings/run', { document_id: selectedDocId, top_k: 5 });
      if (sum.total_obligations_considered === 0) {
        setErr('No obligations found for this document. Run Obligation Analysis on the Obligations page first.');
        setMsg(null);
      } else if (sum.total_mappings_created === 0 && sum.warnings?.length) {
        setMsg(`Processed ${sum.obligations_processed} obligation(s), 0 mappings created. Note: ${sum.warnings[0]}`);
      } else {
        setMsg(`Mapping complete: ${sum.total_mappings_created} mapping(s) created across ${sum.obligations_processed} obligation(s).`);
      }
      await loadMappings(selectedDocId);
    } catch (e: any) {
      setErr(e.message);
      setMsg(null);
    } finally {
      setBusy(false);
    }
  };

  const filteredPolicies = policies.filter((p) => {
    if (inventoryFilter === 'ALL') return true;
    const cat = p.policy_category || (p.source_type === 'Control' || p.source_type === 'CONTROL' ? 'Control Register' : 'Internal Policy');
    return cat === inventoryFilter;
  });

  return (
    <AppShell
      title="Internal Policies, Controls & References"
      subtitle="Upload and categorize internal policies, control registers, organization profiles, and department/owner-role references"
    >
      {msg && <div className="mb-4 p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/20 text-emerald-300 text-sm">{msg}</div>}
      {err && <div className="mb-4 p-3 rounded-xl bg-red-500/10 border border-red-500/20 text-red-300 text-sm">{err}</div>}

      {/* Compliance Documents Folder Ingestion Banner */}
      <div className="mb-6 p-5 rounded-2xl bg-slate-900/80 border border-slate-700/60 shadow-lg backdrop-blur-sm">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="flex items-start sm:items-center gap-3">
            <div className="p-2.5 rounded-xl bg-cyan-500/10 border border-cyan-500/20 text-cyan-400 shrink-0">
              <FolderOpen className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                Compliance Documents & References Folder
                <span className="text-xs px-2 py-0.5 rounded-full bg-slate-800 text-slate-300 border border-slate-700">
                  {folderStatus?.total_files ?? 0} file{(folderStatus?.total_files ?? 0) === 1 ? '' : 's'} available
                </span>
              </h3>
              <p className="text-xs text-slate-400 mt-0.5">
                Organize files in <code className="text-cyan-300 bg-slate-950/60 px-1 py-0.5 rounded">compliance_documents/</code>{' '}
                (<code className="text-slate-300">internal_policies</code>, <code className="text-slate-300">control_register</code>, <code className="text-slate-300">organization_profile</code>, <code className="text-slate-300">department_reference</code>).
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={loadFolderStatus}
              title="Refresh Folder Status"
              className="p-2 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-300 transition-colors"
            >
              <RefreshCw className="w-4 h-4" />
            </button>
            <button
              type="button"
              onClick={() => setShowFolderPanel(!showFolderPanel)}
              className="px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-medium text-slate-200 transition-colors"
            >
              {showFolderPanel ? 'Hide Files' : 'View Folder Files'}
            </button>
            <button
              type="button"
              onClick={handleBulkFolderIngest}
              disabled={folderIngesting || !folderStatus?.total_files}
              className="px-4 py-2 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-slate-950 font-semibold text-xs transition-all disabled:opacity-40 disabled:cursor-not-allowed flex items-center gap-2 shadow-sm"
            >
              <Upload className="w-3.5 h-3.5" />
              {folderIngesting ? 'Ingesting Folder...' : 'Bulk Ingest All Folder Docs'}
            </button>
          </div>
        </div>

        {showFolderPanel && folderStatus && (
          <div className="mt-4 pt-4 border-t border-slate-800">
            {folderStatus.files.length === 0 ? (
              <p className="text-xs text-slate-400 italic">
                No supported files (PDF, TXT, CSV, JSON, MD) found in <code className="text-slate-300">{folderStatus.folder}</code>.
              </p>
            ) : (
              <div className="overflow-x-auto max-h-48 overflow-y-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="text-slate-400 border-b border-slate-800">
                      <th className="py-1.5 pr-4">File Path</th>
                      <th className="py-1.5 pr-4">Category</th>
                      <th className="py-1.5 pr-4">Size</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/50">
                    {folderStatus.files.map((f: any, i: number) => (
                      <tr key={i} className="text-slate-300">
                        <td className="py-1.5 pr-4 font-mono text-cyan-400">{f.file}</td>
                        <td className="py-1.5 pr-4 font-semibold text-white">{f.category}</td>
                        <td className="py-1.5 pr-4 text-slate-400">{f.size_mb} MB</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {bulkResult && (
          <div className="mt-4 p-3 rounded-xl bg-slate-950/70 border border-slate-800 text-xs">
            <div className="font-semibold text-slate-200 mb-2">
              Ingest Results: {bulkResult.ingested} Ingested, {bulkResult.duplicates} Duplicates Skipped, {bulkResult.failed} Failed
            </div>
            <div className="space-y-1 max-h-32 overflow-y-auto">
              {bulkResult.results.map((r: any, i: number) => (
                <div key={i} className="flex items-center justify-between text-slate-400 py-0.5">
                  <span className="font-mono text-slate-300">{r.file} ({r.category})</span>
                  <span className={`px-2 py-0.5 rounded text-[10px] font-semibold ${
                    r.status === 'SUCCESS' ? 'bg-emerald-500/20 text-emerald-300' :
                    r.status === 'DUPLICATE' ? 'bg-cyan-500/20 text-cyan-300' :
                    'bg-red-500/20 text-red-300'
                  }`}>
                    {r.status} {r.total_chunks !== undefined ? `(${r.total_chunks} chunks)` : ''}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 mb-8">
        <GlassCard
          title={activeTab === 'policy' ? 'Upload Document / Reference' : 'Register Single Control'}
          action={
            <div className="flex rounded-lg bg-slate-900 border border-slate-700 p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setActiveTab('policy')}
                className={`px-2.5 py-1 rounded-md transition-colors ${
                  activeTab === 'policy' ? 'bg-emerald-500 text-slate-950 font-semibold' : 'text-slate-400 hover:text-white'
                }`}
              >
                Upload File
              </button>
              <button
                type="button"
                onClick={() => setActiveTab('control')}
                className={`px-2.5 py-1 rounded-md transition-colors ${
                  activeTab === 'control' ? 'bg-emerald-500 text-slate-950 font-semibold' : 'text-slate-400 hover:text-white'
                }`}
              >
                Add Control
              </button>
            </div>
          }
        >
          {activeTab === 'policy' ? (
            <form onSubmit={handleUploadPolicy} className="space-y-3">
              <div>
                <label className="block text-xs text-slate-400 mb-1">Document Category</label>
                <select
                  value={docCategory}
                  onChange={(e) => setDocCategory(e.target.value)}
                  className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-emerald-500"
                >
                  {DOC_CATEGORIES.map((c) => (
                    <option key={c.category} value={c.category}>{c.label}</option>
                  ))}
                </select>
              </div>
              <label className="block border-2 border-dashed border-slate-600 rounded-xl p-4 text-center cursor-pointer bg-slate-900/50 hover:border-emerald-400/60 transition-colors">
                <Upload className="w-5 h-5 text-emerald-400 mx-auto mb-1" />
                <span className="text-xs text-slate-300">
                  {file
                    ? file.name
                    : docCategory === 'Internal Policy'
                    ? 'Select PDF, TXT, or MD policy'
                    : 'Select CSV file'}
                </span>
                <input
                  type="file"
                  accept={docCategory === 'Internal Policy' ? '.pdf,.txt,.md' : '.csv'}
                  className="hidden"
                  onChange={(e) => setFile(e.target.files?.[0] || null)}
                />
              </label>
              <input
                type="text"
                value={polTitle}
                onChange={(e) => setPolTitle(e.target.value)}
                placeholder="Policy Title"
                className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-sm text-white focus:outline-none focus:border-emerald-500"
              />
              <input
                type="text"
                value={dept}
                onChange={(e) => setDept(e.target.value)}
                placeholder="Department (optional)"
                className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-sm text-white focus:outline-none focus:border-emerald-500"
              />
              <div className="flex gap-2">
                <button type="submit" disabled={!file || busy} className="flex-1 py-2 rounded-xl bg-emerald-500 text-slate-950 font-semibold text-xs disabled:opacity-50 hover:bg-emerald-400 transition-colors">
                  Upload Policy
                </button>
                <button type="button" onClick={handleReindex} disabled={busy} className="flex items-center gap-1.5 px-3 py-2 rounded-xl bg-slate-800 border border-slate-600 text-xs text-white hover:bg-slate-700 transition-colors">
                  <RefreshCw className="w-3.5 h-3.5" /> Reindex
                </button>
              </div>
            </form>
          ) : (
            <form onSubmit={handleAddControl} className="space-y-3">
              <div className="grid grid-cols-2 gap-2">
                <input
                  type="text"
                  value={ctrlId}
                  onChange={(e) => setCtrlId(e.target.value)}
                  placeholder="Control ID (e.g. CTRL-SEC-01)"
                  className="bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-emerald-500"
                />
                <input
                  type="text"
                  value={ctrlTitle}
                  onChange={(e) => setCtrlTitle(e.target.value)}
                  placeholder="Control Title"
                  className="bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-emerald-500"
                />
              </div>
              <textarea
                value={ctrlDesc}
                onChange={(e) => setCtrlDesc(e.target.value)}
                rows={2}
                placeholder="Control Description..."
                className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-emerald-500"
              />
              <div className="grid grid-cols-2 gap-2">
                <input
                  type="text"
                  value={ctrlDept}
                  onChange={(e) => setCtrlDept(e.target.value)}
                  placeholder="Department (Optional)"
                  className="bg-slate-900 border border-slate-700 rounded-xl px-3 py-1.5 text-xs text-white focus:outline-none focus:border-emerald-500"
                />
                <input
                  type="text"
                  value={ctrlOwner}
                  onChange={(e) => setCtrlOwner(e.target.value)}
                  placeholder="Owner Role (Optional)"
                  className="bg-slate-900 border border-slate-700 rounded-xl px-3 py-1.5 text-xs text-white focus:outline-none focus:border-emerald-500"
                />
              </div>
              <div className="grid grid-cols-2 gap-2">
                <input
                  type="text"
                  value={ctrlFreq}
                  onChange={(e) => setCtrlFreq(e.target.value)}
                  placeholder="Frequency (e.g. Annual)"
                  className="bg-slate-900 border border-slate-700 rounded-xl px-3 py-1.5 text-xs text-white focus:outline-none focus:border-emerald-500"
                />
                <input
                  type="text"
                  value={ctrlObj}
                  onChange={(e) => setCtrlObj(e.target.value)}
                  placeholder="Objective (Optional)"
                  className="bg-slate-900 border border-slate-700 rounded-xl px-3 py-1.5 text-xs text-white focus:outline-none focus:border-emerald-500"
                />
              </div>
              <div className="flex gap-2 pt-1">
                <button type="submit" disabled={busy} className="flex-1 py-2 rounded-xl bg-emerald-500 text-slate-950 font-semibold text-xs disabled:opacity-50 hover:bg-emerald-400 transition-colors">
                  Add Control Entry
                </button>
                <button type="button" onClick={handleReindex} disabled={busy} className="flex items-center gap-1.5 px-3 py-2 rounded-xl bg-slate-800 border border-slate-600 text-xs text-white hover:bg-slate-700 transition-colors">
                  <RefreshCw className="w-3.5 h-3.5" /> Reindex
                </button>
              </div>
            </form>
          )}
        </GlassCard>

        <GlassCard
          title={`Repository Inventory (${filteredPolicies.length})`}
          className="lg:col-span-2"
          action={
            <div className="flex flex-wrap gap-1.5">
              {['ALL', ...DOC_CATEGORIES.map((c) => c.category)].map((cat) => (
                <button
                  key={cat}
                  type="button"
                  onClick={() => setInventoryFilter(cat)}
                  className={`px-2.5 py-1 rounded-lg text-[11px] font-medium transition-colors ${
                    inventoryFilter === cat
                      ? 'bg-emerald-500 text-slate-950 font-semibold'
                      : 'bg-slate-900 text-slate-400 border border-slate-700 hover:text-white'
                  }`}
                >
                  {cat === 'ALL' ? 'All' : cat === 'Department & Owner-Role Reference' ? 'Dept / Owner Ref' : cat}
                </button>
              ))}
            </div>
          }
        >
          {filteredPolicies.length === 0 ? (
            <EmptyState icon={GitBranch} title="No documents in this category" description="Upload files on the left or drop them into compliance_documents/ and bulk ingest." />
          ) : (
            <div className="overflow-x-auto max-h-72 overflow-y-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="border-b border-white/10 text-xs uppercase text-slate-400">
                    <th className="py-2 pr-4">Title</th>
                    <th className="py-2 pr-4">Category</th>
                    <th className="py-2 pr-4">Department</th>
                    <th className="py-2 pr-4">Version</th>
                    <th className="py-2 pr-4">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/5">
                  {filteredPolicies.map((p) => {
                    const cat = p.policy_category || (p.source_type === 'Control' || p.source_type === 'CONTROL' ? 'Control Register' : 'Internal Policy');
                    return (
                      <tr key={p.id}>
                        <td className="py-2 pr-4 text-white font-medium">{p.title || p.source}</td>
                        <td className="py-2 pr-4 text-xs text-cyan-300">{cat}</td>
                        <td className="py-2 pr-4 text-slate-400">{p.department || '—'}</td>
                        <td className="py-2 pr-4 text-slate-300">v{p.version_number}</td>
                        <td className="py-2 pr-4"><StatusBadge value={p.status} /></td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </GlassCard>
      </div>

      <GlassCard
        title="Obligation-to-Policy Coverage"
        action={
          <div className="flex flex-wrap items-center gap-3">
            {consistency && (
              <span
                className={`px-2.5 py-1 rounded-lg text-[11px] font-medium border ${
                  consistency.is_consistent
                    ? 'bg-emerald-500/10 border-emerald-500/20 text-emerald-300'
                    : 'bg-amber-500/10 border-amber-500/20 text-amber-300'
                }`}
              >
                Index: {consistency.indexed_chunks}/{consistency.sqlite_active_chunks} chunks{' '}
                {consistency.is_consistent ? '(Ready)' : '(Needs Reindex)'}
              </span>
            )}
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
            <ExportButtons
              rows={mappings.map((m) => ({
                ...m,
                obligation_requirement: obligations[m.obligation_id]?.requirement || '',
                policy_title: policyMap[m.policy_id]?.title || '',
              }))}
              filenameBase="policy_mappings_export"
            />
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
                  <th className="py-3 pr-4">Confidence</th>
                  <th className="py-3 pr-4">Evidence Verification</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/5">
                {mappings.map((m) => (
                  <tr key={m.id} className="hover:bg-slate-800/50">
                    <td className="py-3 pr-4 text-white min-w-[260px] max-w-xl whitespace-normal break-words leading-relaxed align-top">{obligations[m.obligation_id]?.requirement || m.obligation_id}</td>
                    <td className="py-3 pr-4 text-slate-300">{policyMap[m.policy_id]?.title || m.policy_id}</td>
                    <td className="py-3 pr-4 text-slate-400">{m.section_reference || '—'}</td>
                    <td className="py-3 pr-4"><StatusBadge value={m.coverage_status} /></td>
                    <td className="py-3 pr-4"><ConfidenceBadge score={m.confidence_score} /></td>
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
