'use client';

import React, { useEffect, useState } from 'react';
import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import {
  LayoutDashboard,
  FileText,
  ListChecks,
  GitBranch,
  AlertTriangle,
  ClipboardList,
  ShieldCheck,
  RefreshCw,
  History,
  Menu,
  X,
  Scale,
  LogOut,
  UserCheck,
  Eye,
  MessageSquareText,
} from 'lucide-react';
import { apiGet } from '@/lib/api';
import { usePersona } from '@/lib/persona';

const NAV_GROUPS = [
  {
    label: 'Main',
    items: [
      { href: '/', label: 'Overview', icon: LayoutDashboard },
      { href: '/documents', label: 'Regulatory Documents', icon: FileText },
      { href: '/obligations', label: 'Obligations', icon: ListChecks },
      { href: '/policy-mapping', label: 'Policy Mapping', icon: GitBranch },
    ],
  },
  {
    label: 'Analysis & Actions',
    items: [
      { href: '/gap-analysis', label: 'Gap Analysis', icon: AlertTriangle },
      { href: '/action-plans', label: 'Action Plans', icon: ClipboardList },
      { href: '/review', label: 'Review & Approvals', icon: ShieldCheck },
    ],
  },
  {
    label: 'Governance',
    items: [
      { href: '/remediation', label: 'Remediation Tracking', icon: RefreshCw },
      { href: '/traceability', label: 'Traceability & Audit', icon: History },
      { href: '/policy-qa', label: 'Employee Policy Q&A', icon: MessageSquareText },
    ],
  },
];

export function AppShell({
  title,
  subtitle,
  children,
}: {
  title: string;
  subtitle?: string;
  children: React.ReactNode;
}) {
  const pathname = usePathname();
  const router = useRouter();
  const { persona, ready, signOut } = usePersona();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [engineActive, setEngineActive] = useState<boolean | null>(null);

  useEffect(() => {
    if (ready && !persona) {
      router.replace('/login');
    }
  }, [ready, persona, router]);

  useEffect(() => {
    apiGet<{ analysis_engine_active: boolean }>('/api/health')
      .then((h) => setEngineActive(h.analysis_engine_active))
      .catch(() => setEngineActive(false));
  }, []);

  if (!ready || !persona) {
    return (
      <div className="min-h-screen bg-[#020617] text-slate-400 flex items-center justify-center text-sm">
        Loading workspace...
      </div>
    );
  }

  const handleSwitchPersona = () => {
    signOut();
    router.push('/login');
  };

  return (
    <div className="min-h-screen bg-[#020617] text-white">
      {/* Global Branding Top Bar */}
      <header className="fixed top-0 left-0 w-full bg-[#0f172a]/80 backdrop-blur-md border-b border-white/5 z-50 px-4 sm:px-8 py-3.5 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <button
            onClick={() => setSidebarOpen((v) => !v)}
            className="lg:hidden p-2 rounded-lg bg-slate-800/80 text-slate-300 hover:text-white border border-slate-700"
            aria-label="Toggle navigation"
          >
            {sidebarOpen ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
          </button>
          <div className="p-2 bg-gradient-to-br from-emerald-400 to-cyan-500 rounded-lg shadow-lg shadow-emerald-500/20">
            <Scale className="w-5 h-5 text-white" />
          </div>
          <div>
            <div className="text-lg sm:text-xl font-bold text-transparent bg-clip-text bg-gradient-to-r from-emerald-400 to-cyan-400 leading-tight">
              VigilantAI
            </div>
            <p className="text-[10px] uppercase tracking-widest text-slate-400 font-semibold">
              Regulatory Intelligence &amp; Governance
            </p>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <div className="hidden sm:flex items-center gap-2 text-xs text-slate-400 bg-slate-900/80 px-3 py-1.5 rounded-lg border border-white/5">
            <span>VigilantAI</span>
            <span>/</span>
            <span className="text-emerald-400 font-medium">{title}</span>
          </div>
          <div
            className={`flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs font-medium border ${
              engineActive === null
                ? 'bg-slate-800/60 text-slate-400 border-slate-700'
                : engineActive
                ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20'
                : 'bg-amber-500/10 text-amber-400 border-amber-500/20'
            }`}
          >
            <span
              className={`w-2 h-2 rounded-full ${
                engineActive === null
                  ? 'bg-slate-500'
                  : engineActive
                  ? 'bg-emerald-400'
                  : 'bg-amber-400'
              }`}
            />
            {engineActive === null
              ? 'Checking Status'
              : engineActive
              ? 'Analysis Engine Active'
              : 'Analysis Engine Offline'}
          </div>
        </div>
      </header>

      <div className="flex pt-[72px]">
        {/* Left Sidebar */}
        <aside
          className={`fixed lg:sticky top-[72px] left-0 z-40 h-[calc(100vh-72px)] w-64 shrink-0 bg-[#0f172a] border-r border-white/5 p-4 flex flex-col justify-between transition-transform duration-200 ${
            sidebarOpen ? 'translate-x-0' : '-translate-x-full lg:translate-x-0'
          }`}
        >
          <nav className="space-y-5 overflow-y-auto">
            {NAV_GROUPS.map((group) => (
              <div key={group.label}>
                <div className="px-3 mb-2 text-[10px] font-semibold uppercase tracking-widest text-slate-500">
                  {group.label}
                </div>
                <div className="space-y-1">
                  {group.items.map((item) => {
                    const Icon = item.icon;
                    const active = pathname === item.href;
                    return (
                      <Link
                        key={item.href}
                        href={item.href}
                        onClick={() => setSidebarOpen(false)}
                        className={`flex items-center gap-3 px-3 py-2.5 rounded-xl text-sm font-medium transition-all ${
                          active
                            ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 shadow-sm'
                            : 'text-slate-300 hover:bg-slate-800/70 hover:text-white border border-transparent'
                        }`}
                      >
                        <Icon className={`w-4 h-4 ${active ? 'text-emerald-400' : 'text-slate-400'}`} />
                        <span>{item.label}</span>
                      </Link>
                    );
                  })}
                </div>
              </div>
            ))}
          </nav>

          <div className="pt-4 border-t border-white/5 space-y-3">
            <div className="p-3 rounded-xl bg-slate-900/90 border border-slate-800">
              <div className="flex items-center gap-2 mb-1">
                <UserCheck className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                <span className="text-xs font-semibold text-white truncate">{persona.name}</span>
              </div>
              <div className="text-[11px] text-slate-400 mb-2">{persona.badge}</div>
              <button
                type="button"
                onClick={handleSwitchPersona}
                className="w-full py-1.5 px-2.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-[11px] font-medium text-slate-200 flex items-center justify-center gap-1.5 transition-colors"
              >
                <LogOut className="w-3 h-3" />
                Switch Persona
              </button>
            </div>
            <div className="text-[11px] text-slate-400 leading-relaxed px-2">
              Automated analysis supports review; compliance officers retain final decision authority.
            </div>
          </div>
        </aside>

        {/* Main Content Area */}
        <main className="flex-1 min-w-0 p-4 sm:p-6 lg:p-8">
          <div className="max-w-[1500px] mx-auto bg-[#0f172a] rounded-3xl p-6 sm:p-8 border border-slate-700/80 shadow-2xl">
            {!persona.canMutate && (
              <div className="mb-6 px-4 py-2.5 rounded-xl bg-amber-500/10 border border-amber-500/20 text-amber-300 text-xs flex items-center gap-2">
                <Eye className="w-4 h-4 text-amber-400 shrink-0" />
                <span>
                  <strong>Internal Auditor (Read-Only Assurance):</strong> You can inspect all dashboards, traceability, and export CSV/JSON reports. Modifications and approvals are disabled.
                </span>
              </div>
            )}
            <div className="mb-8 pb-6 border-b border-white/5">
              <h1 className="text-2xl sm:text-3xl font-bold text-white tracking-tight">
                {title}
              </h1>
              {subtitle && (
                <p className="text-sm text-slate-400 mt-1.5">{subtitle}</p>
              )}
            </div>
            {children}
          </div>
        </main>
      </div>
    </div>
  );
}
