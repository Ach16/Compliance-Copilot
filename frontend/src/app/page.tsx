'use client';

import React, { useEffect, useState } from 'react';
import {
  PieChart,
  Pie,
  Cell,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  Legend,
} from 'recharts';
import {
  FileText,
  ListChecks,
  CheckCircle2,
  AlertCircle,
  XCircle,
  Clock,
  ClipboardList,
  AlertTriangle,
  History,
  ShieldAlert,
} from 'lucide-react';
import { AppShell } from '@/components/AppShell';
import { EmptyState, GlassCard } from '@/components/ui';
import { apiGet } from '@/lib/api';

interface OverviewData {
  kpis: {
    total_docs: number;
    total_obligations: number;
    compliant: number;
    partial: number;
    non_compliant: number;
    no_policy: number;
    pending_reviews: number;
    open_actions: number;
    overdue: number;
    in_progress_rem: number;
    completed_rem: number;
    total_audit_events: number;
    total_findings: number;
  };
  status_distribution: { name: string; value: number }[];
  severity_distribution: { name: string; value: number }[];
  obligations_by_regulator: { name: string; value: number }[];
  remediation_progress: { name: string; value: number }[];
  recent_activity: { timestamp: string; type: string; detail: string }[];
  priority_attention: { critical: number; non_compliant: number; overdue: number };
}

const STATUS_COLORS = ['#10b981', '#f59e0b', '#ef4444', '#8b5cf6', '#06b6d4', '#64748b'];

export default function OverviewPage() {
  const [data, setData] = useState<OverviewData | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiGet<OverviewData>('/api/overview')
      .then(setData)
      .catch((e) => setError(e.message));
  }, []);

  if (error) {
    return (
      <AppShell title="Compliance Overview" subtitle="Real-time regulatory compliance posture across your organization">
        <div className="p-4 rounded-xl bg-red-500/10 border border-red-500/20 text-red-400 text-sm">
          Failed to load dashboard metrics: {error}
        </div>
      </AppShell>
    );
  }

  if (!data) {
    return (
      <AppShell title="Compliance Overview" subtitle="Real-time regulatory compliance posture across your organization">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {[...Array(8)].map((_, i) => (
            <div key={i} className="bg-[#1e293b]/50 rounded-2xl p-6 border border-slate-700 animate-pulse h-28" />
          ))}
        </div>
      </AppShell>
    );
  }

  const { kpis } = data;
  const kpiCards = [
    { label: 'Regulatory Documents', value: kpis.total_docs, sub: 'Ingested circulars', icon: FileText, color: 'text-cyan-400', bg: 'bg-cyan-500/10' },
    { label: 'Obligations Identified', value: kpis.total_obligations, sub: 'Extracted & verified', icon: ListChecks, color: 'text-indigo-400', bg: 'bg-indigo-500/10' },
    { label: 'Compliant Obligations', value: kpis.compliant, sub: 'Full policy coverage', icon: CheckCircle2, color: 'text-emerald-400', bg: 'bg-emerald-500/10' },
    { label: 'Partial Coverage', value: kpis.partial, sub: 'Requires strengthening', icon: AlertCircle, color: 'text-amber-400', bg: 'bg-amber-500/10' },
    { label: 'Non-Compliant', value: kpis.non_compliant + kpis.no_policy, sub: 'Gaps & missing policies', icon: XCircle, color: 'text-red-400', bg: 'bg-red-500/10' },
    { label: 'Pending Reviews', value: kpis.pending_reviews, sub: 'Awaiting officer decision', icon: Clock, color: 'text-amber-400', bg: 'bg-amber-500/10' },
    { label: 'Open Corrective Actions', value: kpis.open_actions, sub: 'Approved remediation plans', icon: ClipboardList, color: 'text-blue-400', bg: 'bg-blue-500/10' },
    { label: 'Overdue Remediation', value: kpis.overdue, sub: 'Past target date', icon: AlertTriangle, color: 'text-red-400', bg: 'bg-red-500/10' },
  ];

  const nonZeroStatus = data.status_distribution.filter((d) => d.value > 0);
  const hasSeverity = data.severity_distribution.some((d) => d.value > 0);
  const hasRemediation = data.remediation_progress.some((d) => d.value > 0);

  return (
    <AppShell title="Compliance Overview" subtitle="Real-time regulatory compliance posture across your organization">
      {/* KPI Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 mb-8">
        {kpiCards.map((card) => {
          const Icon = card.icon;
          return (
            <div
              key={card.label}
              className="bg-[#1e293b]/50 rounded-2xl p-5 border border-slate-700 backdrop-blur shadow-lg hover:shadow-xl transition-all duration-300 hover:-translate-y-0.5"
            >
              <div className="flex items-center justify-between mb-3">
                <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                  {card.label}
                </span>
                <div className={`p-2 rounded-lg ${card.bg}`}>
                  <Icon className={`w-4 h-4 ${card.color}`} />
                </div>
              </div>
              <div className="text-3xl font-bold text-white tracking-tight">{card.value}</div>
              <div className="text-xs text-slate-400 mt-1">{card.sub}</div>
            </div>
          );
        })}
      </div>

      {/* Charts Row 1 */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 mb-6">
        <GlassCard title="Compliance Status Distribution">
          {nonZeroStatus.length > 0 ? (
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={nonZeroStatus}
                    cx="50%"
                    cy="50%"
                    innerRadius={55}
                    outerRadius={80}
                    paddingAngle={4}
                    dataKey="value"
                  >
                    {nonZeroStatus.map((_, idx) => (
                      <Cell key={idx} fill={STATUS_COLORS[idx % STATUS_COLORS.length]} />
                    ))}
                  </Pie>
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#0f172a',
                      border: '1px solid rgba(255,255,255,0.1)',
                      borderRadius: '10px',
                      color: '#fff',
                    }}
                  />
                  <Legend verticalAlign="bottom" height={36} iconType="circle" />
                </PieChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <EmptyState
              icon={AlertTriangle}
              title="No compliance findings yet"
              description="Run Gap Analysis on ingested obligations to populate status distribution."
            />
          )}
        </GlassCard>

        <GlassCard title="Risk Severity Distribution">
          {hasSeverity ? (
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={data.severity_distribution}>
                  <XAxis dataKey="name" stroke="#94a3b8" fontSize={12} />
                  <YAxis stroke="#94a3b8" fontSize={12} allowDecimals={false} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#0f172a',
                      border: '1px solid rgba(255,255,255,0.1)',
                      borderRadius: '10px',
                      color: '#fff',
                    }}
                  />
                  <Bar dataKey="value" fill="#10b981" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <EmptyState
              icon={ShieldAlert}
              title="No severity scores yet"
              description="Severity distribution appears once Gap Analysis evaluates obligations."
            />
          )}
        </GlassCard>

        <GlassCard title="Obligations by Regulator">
          {data.obligations_by_regulator.length > 0 ? (
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={data.obligations_by_regulator}>
                  <XAxis dataKey="name" stroke="#94a3b8" fontSize={12} />
                  <YAxis stroke="#94a3b8" fontSize={12} allowDecimals={false} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#0f172a',
                      border: '1px solid rgba(255,255,255,0.1)',
                      borderRadius: '10px',
                      color: '#fff',
                    }}
                  />
                  <Bar dataKey="value" fill="#06b6d4" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <EmptyState
              icon={ListChecks}
              title="No obligations extracted"
              description="Upload regulatory circulars and run Obligation Analysis."
            />
          )}
        </GlassCard>
      </div>

      {/* Charts Row 2 */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <GlassCard title="Remediation Progress">
          {hasRemediation ? (
            <div className="h-60 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={data.remediation_progress}>
                  <XAxis dataKey="name" stroke="#94a3b8" fontSize={12} />
                  <YAxis stroke="#94a3b8" fontSize={12} allowDecimals={false} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#0f172a',
                      border: '1px solid rgba(255,255,255,0.1)',
                      borderRadius: '10px',
                      color: '#fff',
                    }}
                  />
                  <Bar dataKey="value" fill="#6366f1" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <EmptyState
              icon={ClipboardList}
              title="No active remediation"
              description="Approved corrective actions appear here as remediation progresses."
            />
          )}
        </GlassCard>

        <GlassCard title="Recent Activity">
          {data.recent_activity.length > 0 ? (
            <div className="space-y-3 max-h-60 overflow-y-auto pr-1">
              {data.recent_activity.map((item, idx) => (
                <div
                  key={idx}
                  className="flex items-start justify-between gap-3 p-3 rounded-xl bg-slate-900/60 border border-white/5"
                >
                  <div>
                    <span className="text-xs font-semibold text-emerald-400">{item.type}</span>
                    <p className="text-xs text-slate-200 mt-0.5">{item.detail}</p>
                  </div>
                  <span className="text-[11px] text-slate-500 whitespace-nowrap">
                    {item.timestamp.slice(0, 16).replace('T', ' ')}
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <EmptyState
              icon={History}
              title="No recent activity"
              description="Document uploads and officer review decisions will appear here."
            />
          )}
        </GlassCard>

        <GlassCard title="Priority Attention">
          <div className="space-y-3">
            {data.priority_attention.critical > 0 && (
              <div className="p-3.5 rounded-xl bg-red-500/10 border border-red-500/20 text-sm text-red-300">
                <strong className="text-red-400">{data.priority_attention.critical} critical severity finding(s)</strong> require immediate compliance review.
              </div>
            )}
            {data.priority_attention.non_compliant > 0 && (
              <div className="p-3.5 rounded-xl bg-amber-500/10 border border-amber-500/20 text-sm text-amber-300">
                <strong className="text-amber-400">{data.priority_attention.non_compliant} non-compliant obligation(s)</strong> lack adequate internal policy coverage.
              </div>
            )}
            {data.priority_attention.overdue > 0 && (
              <div className="p-3.5 rounded-xl bg-red-500/10 border border-red-500/20 text-sm text-red-300">
                <strong className="text-red-400">{data.priority_attention.overdue} remediation action(s)</strong> are past their target completion date.
              </div>
            )}
            {data.priority_attention.critical === 0 &&
              data.priority_attention.non_compliant === 0 &&
              data.priority_attention.overdue === 0 && (
                <div className="p-4 rounded-xl bg-emerald-500/10 border border-emerald-500/20 text-sm text-emerald-300">
                  No critical findings or overdue remediation items detected.
                </div>
              )}
          </div>
        </GlassCard>
      </div>
    </AppShell>
  );
}
