'use client';

import React, { useEffect, useState } from 'react';
import { FileText, Upload, CheckCircle2, AlertTriangle, FolderOpen, RefreshCw, Globe, ExternalLink } from 'lucide-react';
import { AppShell } from '@/components/AppShell';
import { EmptyState, GlassCard, StatusBadge } from '@/components/ui';
import { apiGet, apiUpload, apiPost } from '@/lib/api';

interface DocItem {
  id: string;
  title: string;
  authority: string;
  reference_number: string | null;
  publication_date: string | null;
  effective_date: string | null;
  status: string;
  version_number: number;
  clause_count: number;
}

interface ClauseItem {
  id: string;
  clause_number: string | null;
  sequence_order: number;
  page_number: number;
  end_page: number | null;
  parent_clause_id: string | null;
  clause_text: string;
  normalized_text: string | null;
}

interface FolderFile {
  file: string;
  authority: string;
  size_mb: number;
}

interface FolderStatus {
  folder: string;
  exists: boolean;
  total_pdfs: number;
  files: FolderFile[];
  subfolders: string[];
}

interface BulkIngestResult {
  total_found: number;
  ingested: number;
  duplicates: number;
  failed: number;
  message: string;
  results: Array<{ file: string; authority: string; status: string; document_id?: string; total_clauses?: number; error?: string }>;
}

export default function DocumentsPage() {
  const [docs, setDocs] = useState<DocItem[]>([]);
  const [selectedDocId, setSelectedDocId] = useState<string>('');
  const [clauses, setClauses] = useState<ClauseItem[]>([]);
  const [selectedClauseId, setSelectedClauseId] = useState<string>('');
  const [file, setFile] = useState<File | null>(null);
  const [authority, setAuthority] = useState('RBI');
  const [title, setTitle] = useState('');
  const [refNum, setRefNum] = useState('');
  const [pubDate, setPubDate] = useState('');
  const [effDate, setEffDate] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [message, setMessage] = useState<{ kind: 'success' | 'error'; text: string } | null>(null);

  // Folder ingest state
  const [folderStatus, setFolderStatus] = useState<FolderStatus | null>(null);
  const [folderIngesting, setFolderIngesting] = useState(false);
  const [bulkResult, setBulkResult] = useState<BulkIngestResult | null>(null);
  const [showFolderPanel, setShowFolderPanel] = useState(false);

  // Live regulator website monitor state
  const [monitorAuth, setMonitorAuth] = useState<'ALL' | 'RBI' | 'SEBI'>('ALL');
  const [monitorLoading, setMonitorLoading] = useState(false);
  const [monitorData, setMonitorData] = useState<{
    total_items: number;
    new_count: number;
    source_status: Record<string, string>;
    items: Array<{
      authority: string;
      title: string;
      link: string;
      published_at: string;
      already_ingested: boolean;
      matched_document_id: string | null;
    }>;
  } | null>(null);
  const [ingestingUrl, setIngestingUrl] = useState<string | null>(null);

  const loadDocs = async () => {
    const list = await apiGet<DocItem[]>('/api/documents');
    setDocs(list);
    if (list.length > 0 && !selectedDocId) {
      setSelectedDocId(list[0].id);
    }
  };

  const loadFolderStatus = async () => {
    try {
      const status = await apiGet<FolderStatus>('/api/documents/folder-status');
      setFolderStatus(status);
    } catch {
      setFolderStatus(null);
    }
  };

  useEffect(() => {
    loadDocs().catch((e) => setMessage({ kind: 'error', text: e.message }));
    loadFolderStatus();
  }, []);

  useEffect(() => {
    if (!selectedDocId) return;
    apiGet<ClauseItem[]>(`/api/documents/${selectedDocId}/clauses`)
      .then((c) => {
        setClauses(c);
        setSelectedClauseId(c[0]?.id || '');
      })
      .catch(() => setClauses([]));
  }, [selectedDocId]);

  const handleUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!file) {
      setMessage({ kind: 'error', text: 'Please select a PDF file before uploading.' });
      return;
    }
    setSubmitting(true);
    setMessage(null);
    try {
      const fd = new FormData();
      fd.append('file', file);
      fd.append('authority', authority);
      fd.append('title', title);
      fd.append('reference_number', refNum);
      fd.append('publication_date', pubDate);
      fd.append('effective_date', effDate);
      const res = await apiUpload<{ document_title: string; ingestion_status: string; total_clauses: number; document_id?: string }>('/api/documents/upload', fd);
      setMessage({
        kind: 'success',
        text: `Processed "${res.document_title}" (${res.ingestion_status}) — ${res.total_clauses} clauses extracted.`,
      });
      await loadDocs();
      if (res.document_id) setSelectedDocId(res.document_id);
      setFile(null);
      setTitle('');
      setRefNum('');
    } catch (err: any) {
      setMessage({ kind: 'error', text: err.message });
    } finally {
      setSubmitting(false);
    }
  };

  const handleBulkIngest = async () => {
    setFolderIngesting(true);
    setBulkResult(null);
    setMessage(null);
    try {
      const fd = new FormData();
      fd.append('folder', 'regulatory_documents');
      fd.append('dry_run', 'false');
      const res = await apiUpload<BulkIngestResult>('/api/documents/ingest-folder', fd);
      setBulkResult(res);
      setMessage({ kind: 'success', text: res.message });
      await loadDocs();
      await loadFolderStatus();
    } catch (err: any) {
      setMessage({ kind: 'error', text: `Bulk ingest failed: ${err.message}` });
    } finally {
      setFolderIngesting(false);
    }
  };

  const handleCheckMonitor = async (authOverride?: 'ALL' | 'RBI' | 'SEBI') => {
    const targetAuth = authOverride || monitorAuth;
    setMonitorLoading(true);
    setMessage(null);
    try {
      const data = await apiGet<any>(`/api/documents/monitor?authority=${targetAuth}&limit=10`);
      setMonitorData(data);
    } catch (err: any) {
      setMessage({ kind: 'error', text: `Monitor check failed: ${err.message}` });
    } finally {
      setMonitorLoading(false);
    }
  };

  const handleMonitorIngest = async (item: { authority: string; title: string; link: string; published_at: string }) => {
    setIngestingUrl(item.link);
    setMessage(null);
    try {
      const res = await apiPost<{ document_title: string; ingestion_status: string; total_clauses: number; document_id?: string }>(
        '/api/documents/monitor/ingest',
        {
          authority: item.authority,
          title: item.title,
          url: item.link,
          published_at: item.published_at,
        }
      );
      setMessage({
        kind: 'success',
        text: `Fetched & ingested "${res.document_title}" (${res.ingestion_status}) — ${res.total_clauses} clauses extracted.`,
      });
      await loadDocs();
      await loadFolderStatus();
      await handleCheckMonitor();
      if (res.document_id) setSelectedDocId(res.document_id);
    } catch (err: any) {
      setMessage({ kind: 'error', text: `Failed to fetch/ingest circular: ${err.message}` });
    } finally {
      setIngestingUrl(null);
    }
  };

  const activeClause = clauses.find((c) => c.id === selectedClauseId);

  return (
    <AppShell
      title="Regulatory Documents"
      subtitle="Upload, ingest, and inspect regulatory circulars from RBI, SEBI, IRDAI, MeitY, and other authorities"
    >
      {message && (
        <div
          className={`mb-6 p-4 rounded-xl border flex items-center gap-3 text-sm ${
            message.kind === 'success'
              ? 'bg-emerald-500/10 border-emerald-500/20 text-emerald-300'
              : 'bg-red-500/10 border-red-500/20 text-red-300'
          }`}
        >
          {message.kind === 'success' ? (
            <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
          ) : (
            <AlertTriangle className="w-4 h-4 text-red-400 shrink-0" />
          )}
          <span>{message.text}</span>
        </div>
      )}

      {/* Regulatory Documents Folder Ingestion Banner */}
      <div className="mb-6 p-5 rounded-2xl bg-slate-900/80 border border-slate-700/60 shadow-lg backdrop-blur-sm">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="flex items-start sm:items-center gap-3">
            <div className="p-2.5 rounded-xl bg-emerald-500/10 border border-emerald-500/20 text-emerald-400 shrink-0">
              <FolderOpen className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                Regulatory Documents Folder
                <span className="text-xs px-2 py-0.5 rounded-full bg-slate-800 text-slate-300 border border-slate-700">
                  {folderStatus?.total_pdfs ?? 0} PDF{(folderStatus?.total_pdfs ?? 0) === 1 ? '' : 's'} available
                </span>
              </h3>
              <p className="text-xs text-slate-400 mt-0.5">
                Place PDF circulars in <code className="text-emerald-300 bg-slate-950/60 px-1 py-0.5 rounded">regulatory_documents/&lt;Authority&gt;/</code> (e.g., RBI, SEBI, IRDAI, MeitY) and bulk ingest them all at once.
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
              onClick={handleBulkIngest}
              disabled={folderIngesting || !folderStatus?.total_pdfs}
              className="px-4 py-2 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-semibold text-xs transition-all disabled:opacity-40 disabled:cursor-not-allowed flex items-center gap-2 shadow-sm"
            >
              <Upload className="w-3.5 h-3.5" />
              {folderIngesting ? 'Ingesting Folder...' : 'Bulk Ingest All Folder PDFs'}
            </button>
          </div>
        </div>

        {showFolderPanel && folderStatus && (
          <div className="mt-4 pt-4 border-t border-slate-800">
            {folderStatus.files.length === 0 ? (
              <p className="text-xs text-slate-400 italic">
                No PDF files currently found in <code className="text-slate-300">{folderStatus.folder}</code>. Drop any regulatory PDF in an authority subfolder to auto-ingest.
              </p>
            ) : (
              <div className="overflow-x-auto max-h-48 overflow-y-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="text-slate-400 border-b border-slate-800">
                      <th className="py-1.5 pr-4">File Path</th>
                      <th className="py-1.5 pr-4">Regulator</th>
                      <th className="py-1.5 pr-4">Size</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/50">
                    {folderStatus.files.map((f, i) => (
                      <tr key={i} className="text-slate-300">
                        <td className="py-1.5 pr-4 font-mono text-emerald-400">{f.file}</td>
                        <td className="py-1.5 pr-4 font-semibold text-white">{f.authority}</td>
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
              {bulkResult.results.map((r, i) => (
                <div key={i} className="flex items-center justify-between text-slate-400 py-0.5">
                  <span className="font-mono text-slate-300">{r.file} ({r.authority})</span>
                  <span className={`px-2 py-0.5 rounded text-[10px] font-semibold ${
                    r.status === 'SUCCESS' ? 'bg-emerald-500/20 text-emerald-300' :
                    r.status === 'DUPLICATE' ? 'bg-cyan-500/20 text-cyan-300' :
                    'bg-red-500/20 text-red-300'
                  }`}>
                    {r.status} {r.total_clauses !== undefined ? `(${r.total_clauses} clauses)` : ''}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* Live RBI & SEBI Website Monitor */}
      <div className="mb-6 p-5 rounded-2xl bg-slate-900/80 border border-slate-700/60 shadow-lg backdrop-blur-sm">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="flex items-start sm:items-center gap-3">
            <div className="p-2.5 rounded-xl bg-cyan-500/10 border border-cyan-500/20 text-cyan-400 shrink-0">
              <Globe className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                Live Regulator Website Monitor (RBI &amp; SEBI)
                {monitorData && (
                  <span className="text-xs px-2 py-0.5 rounded-full bg-cyan-500/15 text-cyan-300 border border-cyan-500/30">
                    {monitorData.new_count} new / {monitorData.total_items} live
                  </span>
                )}
              </h3>
              <p className="text-xs text-slate-400 mt-0.5">
                Polls live RBI &amp; SEBI notification feeds for newly published circulars and lets you download &amp; ingest them in 1 click.
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <select
              value={monitorAuth}
              onChange={(e) => setMonitorAuth(e.target.value as 'ALL' | 'RBI' | 'SEBI')}
              className="bg-slate-800 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white"
            >
              <option value="ALL">All (RBI + SEBI)</option>
              <option value="RBI">RBI Only</option>
              <option value="SEBI">SEBI Only</option>
            </select>
            <button
              type="button"
              onClick={() => handleCheckMonitor()}
              disabled={monitorLoading}
              className="px-4 py-2 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-slate-950 font-semibold text-xs transition-all disabled:opacity-50 flex items-center gap-2"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${monitorLoading ? 'animate-spin' : ''}`} />
              {monitorLoading ? 'Checking Live Feeds...' : 'Check Live Updates'}
            </button>
          </div>
        </div>

        {monitorData && (
          <div className="mt-4 pt-4 border-t border-slate-800 space-y-3">
            <div className="flex flex-wrap gap-2 text-[11px]">
              {Object.entries(monitorData.source_status).map(([src, st]) => (
                <span key={src} className="px-2.5 py-1 rounded-lg bg-slate-950/70 border border-slate-800 text-slate-300">
                  <strong>{src}:</strong> {st}
                </span>
              ))}
            </div>
            <div className="overflow-x-auto max-h-64 overflow-y-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="text-slate-400 border-b border-slate-800">
                    <th className="py-2 pr-4">Regulator</th>
                    <th className="py-2 pr-4">Circular / Notification</th>
                    <th className="py-2 pr-4">Published</th>
                    <th className="py-2 pr-4">Status</th>
                    <th className="py-2 pr-4 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60">
                  {monitorData.items.map((item, idx) => (
                    <tr key={idx} className="hover:bg-slate-800/40">
                      <td className="py-2 pr-4 font-semibold text-cyan-300">{item.authority}</td>
                      <td className="py-2 pr-4 text-slate-200 max-w-lg whitespace-normal break-words">
                        <a
                          href={item.link}
                          target="_blank"
                          rel="noreferrer"
                          className="hover:text-emerald-300 inline-flex items-center gap-1"
                        >
                          <span>{item.title}</span>
                          <ExternalLink className="w-3 h-3 shrink-0 text-slate-400" />
                        </a>
                      </td>
                      <td className="py-2 pr-4 text-slate-400 whitespace-nowrap">{item.published_at || '—'}</td>
                      <td className="py-2 pr-4">
                        <StatusBadge value={item.already_ingested ? 'SUCCESS' : 'PENDING'} />
                      </td>
                      <td className="py-2 pr-4 text-right">
                        <button
                          type="button"
                          disabled={item.already_ingested || ingestingUrl === item.link}
                          onClick={() => handleMonitorIngest(item)}
                          className="px-3 py-1 rounded-lg bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/30 text-emerald-300 text-[11px] font-semibold disabled:opacity-40 disabled:cursor-not-allowed"
                        >
                          {item.already_ingested
                            ? 'Ingested'
                            : ingestingUrl === item.link
                            ? 'Ingesting...'
                            : 'Fetch & Ingest'}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 mb-8">
        <GlassCard title="Upload Regulatory Circular" className="lg:col-span-1">
          <form onSubmit={handleUpload} className="space-y-4">
            <label className="block border-2 border-dashed border-slate-600 hover:border-emerald-400/60 rounded-xl p-5 text-center cursor-pointer transition-colors bg-slate-900/50">
              <Upload className="w-6 h-6 text-emerald-400 mx-auto mb-2" />
              <div className="text-xs text-slate-300 font-medium">
                {file ? file.name : 'Click to select a text-based PDF circular'}
              </div>
              <input
                type="file"
                accept=".pdf"
                className="hidden"
                onChange={(e) => setFile(e.target.files?.[0] || null)}
              />
            </label>

            <div>
              <label className="block text-xs text-slate-400 mb-1">Regulatory Authority</label>
              <select
                value={authority}
                onChange={(e) => setAuthority(e.target.value)}
                className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-sm text-white focus:outline-none focus:border-emerald-500"
              >
                {['RBI', 'SEBI', 'IRDAI', 'MeitY', 'Other'].map((a) => (
                  <option key={a} value={a}>{a}</option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-xs text-slate-400 mb-1">Document Title</label>
              <input
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="e.g., Master Direction - KYC"
                className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-sm text-white focus:outline-none focus:border-emerald-500"
              />
            </div>

            <div>
              <label className="block text-xs text-slate-400 mb-1">Reference Number (Optional)</label>
              <input
                type="text"
                value={refNum}
                onChange={(e) => setRefNum(e.target.value)}
                placeholder="e.g., RBI/DBR/2015-16/18"
                className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-sm text-white focus:outline-none focus:border-emerald-500"
              />
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs text-slate-400 mb-1">Publication Date</label>
                <input
                  type="date"
                  value={pubDate}
                  onChange={(e) => setPubDate(e.target.value)}
                  className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-emerald-500"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-400 mb-1">Effective Date</label>
                <input
                  type="date"
                  value={effDate}
                  onChange={(e) => setEffDate(e.target.value)}
                  className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white focus:outline-none focus:border-emerald-500"
                />
              </div>
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="w-full py-2.5 px-4 rounded-xl bg-gradient-to-r from-emerald-500 to-cyan-500 hover:from-emerald-400 hover:to-cyan-400 text-slate-950 font-semibold text-sm transition-all disabled:opacity-50"
            >
              {submitting ? 'Processing Document...' : 'Upload & Process PDF'}
            </button>
          </form>
        </GlassCard>

        <GlassCard title="Document Inventory" className="lg:col-span-2">
          {docs.length === 0 ? (
            <EmptyState
              icon={FileText}
              title="No documents ingested yet"
              description="Upload a regulatory circular on the left to extract clauses."
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="border-b border-white/10 text-xs uppercase tracking-wider text-slate-400">
                    <th className="py-3 pr-4">Title</th>
                    <th className="py-3 pr-4">Regulator</th>
                    <th className="py-3 pr-4">Reference</th>
                    <th className="py-3 pr-4">Clauses</th>
                    <th className="py-3 pr-4">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/5">
                  {docs.map((d) => (
                    <tr
                      key={d.id}
                      onClick={() => setSelectedDocId(d.id)}
                      className={`cursor-pointer transition-colors ${
                        selectedDocId === d.id ? 'bg-emerald-500/10' : 'hover:bg-slate-800/60'
                      }`}
                    >
                      <td className="py-3 pr-4 font-medium text-white">{d.title}</td>
                      <td className="py-3 pr-4 text-slate-300">{d.authority}</td>
                      <td className="py-3 pr-4 text-slate-400">{d.reference_number || '—'}</td>
                      <td className="py-3 pr-4 text-slate-300">{d.clause_count}</td>
                      <td className="py-3 pr-4"><StatusBadge value={d.status} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </GlassCard>
      </div>

      {docs.length > 0 && (
        <GlassCard title="Clause Inspector">
          {clauses.length === 0 ? (
            <EmptyState
              icon={FileText}
              title="No extracted clauses"
              description="Select another document or upload a text-based PDF."
            />
          ) : (
            <div className="space-y-4">
              <div>
                <label className="block text-xs text-slate-400 mb-1">Select Extracted Clause</label>
                <select
                  value={selectedClauseId}
                  onChange={(e) => setSelectedClauseId(e.target.value)}
                  className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-sm text-white focus:outline-none focus:border-emerald-500"
                >
                  {clauses.map((c) => (
                    <option key={c.id} value={c.id}>
                      [{c.clause_number || `¶${c.sequence_order + 1}`}] (p.{c.page_number}) {(c.normalized_text || c.clause_text).slice(0, 90)}
                    </option>
                  ))}
                </select>
              </div>
              {activeClause && (
                <div className="p-4 rounded-xl bg-slate-900/80 border border-slate-700 text-sm text-slate-200 whitespace-pre-wrap leading-relaxed">
                  {activeClause.normalized_text || activeClause.clause_text}
                </div>
              )}
            </div>
          )}
        </GlassCard>
      )}
    </AppShell>
  );
}
