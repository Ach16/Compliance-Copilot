'use client';

import React, { useEffect, useState } from 'react';
import {
  MessageSquareText,
  Send,
  BookOpen,
  Shield,
  Sparkles,
  FileSearch,
} from 'lucide-react';
import { AppShell } from '@/components/AppShell';
import { ConfidenceBadge, EmptyState } from '@/components/ui';
import { apiGet } from '@/lib/api';

interface PolicyOption {
  id: string;
  title: string | null;
  source: string | null;
}

interface PolicyQACitation {
  policy_id: string;
  policy_title: string;
  section_reference: string | null;
  page_number: number | null;
  similarity_score: number;
  excerpt: string;
}

interface PolicyQAControlHit {
  control_id: string;
  control_name: string;
  owner: string;
  department: string;
  status: string;
}

interface PolicyQAResponse {
  question: string;
  answer: string;
  mode: string;
  confidence_score: number;
  citations: PolicyQACitation[];
  related_controls: PolicyQAControlHit[];
  note: string | null;
}

const SAMPLE_QUESTIONS = [
  'What is our KYC verification process for new customers?',
  'How quickly must a cyber incident or data breach be reported?',
  'What are the customer data retention and consent rules?',
  'Which department handles customer grievance redressal?',
];

export default function PolicyQAPage() {
  const [policies, setPolicies] = useState<PolicyOption[]>([]);
  const [selectedPolicyId, setSelectedPolicyId] = useState<string>('');
  const [question, setQuestion] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [history, setHistory] = useState<PolicyQAResponse[]>([]);

  useEffect(() => {
    apiGet<{ policies: PolicyOption[] }>('/api/policies')
      .then((res) => setPolicies(res.policies || []))
      .catch(() => setPolicies([]));
  }, []);

  const handleAsk = async (qOverride?: string) => {
    const q = (qOverride ?? question).trim();
    if (!q || loading) return;
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams({ question: q, top_k: '5' });
      if (selectedPolicyId) params.set('policy_id', selectedPolicyId);
      const res = await apiGet<PolicyQAResponse>(`/api/policies/qa?${params.toString()}`);
      setHistory((prev) => [res, ...prev]);
      if (!qOverride) setQuestion('');
    } catch (err: any) {
      setError(err?.message || 'Failed to answer policy question.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <AppShell
      title="Employee Policy Q&A Assistant"
      subtitle="Ask compliance & internal policy questions grounded in VigilantAI's indexed policy repository"
    >
      <div className="space-y-6">
        {/* Ask Box */}
        <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-5">
          <div className="flex flex-col gap-4">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-200">
                <MessageSquareText className="w-4 h-4 text-emerald-400" />
                Ask a Policy or Compliance Question
              </div>
              <div className="flex items-center gap-2">
                <label className="text-xs text-slate-400">Scope:</label>
                <select
                  value={selectedPolicyId}
                  onChange={(e) => setSelectedPolicyId(e.target.value)}
                  className="bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-xs text-slate-200 focus:outline-none focus:border-emerald-500"
                >
                  <option value="">All Internal Policies ({policies.length})</option>
                  {policies.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.title || p.source || p.id}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <form
              onSubmit={(e) => {
                e.preventDefault();
                handleAsk();
              }}
              className="flex flex-col sm:flex-row gap-3"
            >
              <input
                type="text"
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="e.g., What are the KYC requirements for high-risk customers?"
                className="flex-1 bg-slate-900/90 border border-slate-700 rounded-xl px-4 py-2.5 text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-emerald-500"
              />
              <button
                type="submit"
                disabled={loading || !question.trim()}
                className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-sm font-medium transition-colors"
              >
                <Send className="w-4 h-4" />
                {loading ? 'Searching Policies...' : 'Ask Assistant'}
              </button>
            </form>

            {/* Sample quick-ask chips */}
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[11px] uppercase tracking-wider text-slate-500 font-semibold">
                Try asking:
              </span>
              {SAMPLE_QUESTIONS.map((sq) => (
                <button
                  key={sq}
                  type="button"
                  disabled={loading}
                  onClick={() => {
                    setQuestion(sq);
                    handleAsk(sq);
                  }}
                  className="text-xs px-3 py-1 rounded-full bg-slate-800/80 hover:bg-slate-700 border border-slate-700/80 text-slate-300 transition-colors"
                >
                  {sq}
                </button>
              ))}
            </div>

            {error && (
              <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-300">
                {error}
              </div>
            )}
          </div>
        </div>

        {/* Q&A Results */}
        {history.length === 0 ? (
          <EmptyState
            title="Ask your first policy question"
            description="Answers are grounded in your indexed internal policies and Control Register, with section-level citations and confidence scores."
            icon={BookOpen}
          />
        ) : (
          <div className="space-y-4">
            {history.map((item, idx) => (
              <div
                key={`${item.question}-${idx}`}
                className="rounded-xl border border-slate-800 bg-slate-900/60 p-5 space-y-4"
              >
                <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-800 pb-3">
                  <div>
                    <div className="text-xs uppercase tracking-wider text-slate-500 font-semibold mb-1">
                      Question
                    </div>
                    <h3 className="text-base font-semibold text-slate-100">{item.question}</h3>
                  </div>
                  <div className="flex items-center gap-2">
                    <span
                      className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-medium border ${
                        item.mode === 'ai_grounded'
                          ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30'
                          : 'bg-amber-500/10 text-amber-300 border-amber-500/30'
                      }`}
                    >
                      {item.mode === 'ai_grounded' ? (
                        <>
                          <Sparkles className="w-3 h-3" />
                          AI Grounded
                        </>
                      ) : (
                        <>
                          <FileSearch className="w-3 h-3" />
                          Extractive Policy Match
                        </>
                      )}
                    </span>
                    <ConfidenceBadge score={item.confidence_score} />
                  </div>
                </div>

                {item.note && (
                  <div className="rounded-lg border border-amber-500/25 bg-amber-500/10 px-3.5 py-2 text-xs text-amber-200">
                    {item.note}
                  </div>
                )}

                <div className="text-sm text-slate-200 whitespace-pre-wrap leading-relaxed">
                  {item.answer}
                </div>

                {item.related_controls.length > 0 && (
                  <div className="pt-2">
                    <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-400 uppercase tracking-wider mb-2">
                      <Shield className="w-3.5 h-3.5 text-sky-400" />
                      Related Internal Controls
                    </div>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                      {item.related_controls.map((c) => (
                        <div
                          key={c.control_id}
                          className="rounded-lg border border-slate-800 bg-slate-900/60 px-3 py-2 text-xs"
                        >
                          <div className="font-semibold text-slate-200">
                            {c.control_id} · {c.control_name}
                          </div>
                          <div className="text-slate-400 mt-0.5">
                            Owner: {c.owner || 'Unassigned'} ({c.department || 'General'}) · Status:{' '}
                            {c.status || 'Unknown'}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {item.citations.length > 0 && (
                  <div className="pt-2">
                    <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-400 uppercase tracking-wider mb-2">
                      <BookOpen className="w-3.5 h-3.5 text-emerald-400" />
                      Policy Citations ({item.citations.length})
                    </div>
                    <div className="space-y-2">
                      {item.citations.map((cit, cIdx) => (
                        <div
                          key={`${cit.policy_id}-${cIdx}`}
                          className="rounded-lg border border-slate-800 bg-slate-900/50 p-3 text-xs space-y-1.5"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="font-semibold text-emerald-300">
                              {cit.policy_title}
                              {cit.section_reference ? ` · Section ${cit.section_reference}` : ''}
                              {cit.page_number ? ` · p. ${cit.page_number}` : ''}
                            </span>
                            <span className="text-[11px] text-slate-400">
                              Match: {Math.round(cit.similarity_score * 100)}%
                            </span>
                          </div>
                          <p className="text-slate-300 leading-relaxed">{cit.excerpt}</p>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </AppShell>
  );
}
