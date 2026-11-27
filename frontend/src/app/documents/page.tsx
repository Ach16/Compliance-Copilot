'use client';

import React, { useEffect, useState } from 'react';
import { FileText, Upload, CheckCircle2, AlertTriangle } from 'lucide-react';
import { AppShell } from '@/components/AppShell';
import { EmptyState, GlassCard, StatusBadge } from '@/components/ui';
import { apiGet, apiUpload } from '@/lib/api';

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

  const loadDocs = async () => {
    const list = await apiGet<DocItem[]>('/api/documents');
    setDocs(list);
    if (list.length > 0 && !selectedDocId) {
      setSelectedDocId(list[0].id);
    }
  };

  useEffect(() => {
    loadDocs().catch((e) => setMessage({ kind: 'error', text: e.message }));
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
