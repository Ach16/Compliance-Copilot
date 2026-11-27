'use client';

import React from 'react';
import { useRouter } from 'next/navigation';
import { Scale, ShieldCheck, Wrench, Eye, ArrowRight, CheckCircle2 } from 'lucide-react';
import { PERSONAS, Persona, PersonaId, usePersona } from '@/lib/persona';

const PERSONA_ICONS: Record<PersonaId, React.ComponentType<{ className?: string }>> = {
  chief_compliance_officer: ShieldCheck,
  risk_operations_owner: Wrench,
  internal_auditor: Eye,
};

const ACCENT_STYLES: Record<Persona['accent'], { border: string; iconBg: string; iconText: string; badge: string; btn: string }> = {
  emerald: {
    border: 'hover:border-emerald-500/50',
    iconBg: 'bg-emerald-500/10 border-emerald-500/20',
    iconText: 'text-emerald-400',
    badge: 'bg-emerald-500/10 text-emerald-300 border-emerald-500/20',
    btn: 'bg-emerald-500 hover:bg-emerald-400 text-slate-950',
  },
  cyan: {
    border: 'hover:border-cyan-500/50',
    iconBg: 'bg-cyan-500/10 border-cyan-500/20',
    iconText: 'text-cyan-400',
    badge: 'bg-cyan-500/10 text-cyan-300 border-cyan-500/20',
    btn: 'bg-cyan-500 hover:bg-cyan-400 text-slate-950',
  },
  amber: {
    border: 'hover:border-amber-500/50',
    iconBg: 'bg-amber-500/10 border-amber-500/20',
    iconText: 'text-amber-400',
    badge: 'bg-amber-500/10 text-amber-300 border-amber-500/20',
    btn: 'bg-amber-500 hover:bg-amber-400 text-slate-950',
  },
};

export default function LoginPage() {
  const router = useRouter();
  const { signIn } = usePersona();

  const handleSelectPersona = (id: PersonaId) => {
    const p = signIn(id);
    router.push(p.defaultRoute);
  };

  return (
    <div className="min-h-screen bg-[#020617] text-white flex flex-col justify-center px-4 py-12 relative overflow-hidden">
      <div className="absolute inset-0 bg-[radial-gradient(ellipse_at_top,_var(--tw-gradient-stops))] from-emerald-900/20 via-[#020617] to-[#020617] pointer-events-none" />

      <div className="relative max-w-5xl mx-auto w-full">
        {/* Header */}
        <div className="text-center mb-10">
          <div className="inline-flex items-center gap-3 px-4 py-2 rounded-2xl bg-slate-900/80 border border-slate-800 mb-5 shadow-lg">
            <div className="p-2 rounded-xl bg-emerald-500/15 border border-emerald-500/30">
              <Scale className="w-5 h-5 text-emerald-400" />
            </div>
            <div className="text-left">
              <div className="text-sm font-bold text-white tracking-tight">VigilantAI</div>
              <div className="text-[11px] text-slate-400">Regulatory Intelligence &amp; Governance</div>
            </div>
          </div>

          <h1 className="text-3xl sm:text-4xl font-bold tracking-tight text-white">
            Select Your Governance Persona
          </h1>
          <p className="text-sm text-slate-400 mt-2 max-w-2xl mx-auto">
            Sign in with a role-based persona to enforce separation of duties across regulatory ingestion, compliance review, remediation, and audit assurance.
          </p>
        </div>

        {/* 3 Persona Cards */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
          {PERSONAS.map((p) => {
            const Icon = PERSONA_ICONS[p.id];
            const style = ACCENT_STYLES[p.accent];
            return (
              <div
                key={p.id}
                className={`bg-[#0f172a]/90 rounded-3xl p-6 border border-slate-800 ${style.border} transition-all flex flex-col justify-between shadow-2xl`}
              >
                <div>
                  <div className="flex items-start justify-between gap-3 mb-4">
                    <div className={`p-3 rounded-2xl border ${style.iconBg}`}>
                      <Icon className={`w-6 h-6 ${style.iconText}`} />
                    </div>
                    <span className={`px-2.5 py-1 rounded-full text-[11px] font-semibold border ${style.badge}`}>
                      {p.badge}
                    </span>
                  </div>

                  <h2 className="text-lg font-bold text-white">{p.name}</h2>
                  <p className="text-xs text-slate-400 mt-1 mb-5">{p.subtitle}</p>

                  <ul className="space-y-2.5 mb-6">
                    {p.responsibilities.map((item, idx) => (
                      <li key={idx} className="flex items-start gap-2 text-xs text-slate-300 leading-relaxed">
                        <CheckCircle2 className={`w-4 h-4 shrink-0 mt-0.5 ${style.iconText}`} />
                        <span>{item}</span>
                      </li>
                    ))}
                  </ul>
                </div>

                <button
                  type="button"
                  onClick={() => handleSelectPersona(p.id)}
                  className={`w-full py-2.5 px-4 rounded-xl font-semibold text-sm flex items-center justify-center gap-2 transition-all ${style.btn}`}
                >
                  <span>Sign In as {p.name.split(' ')[0]}</span>
                  <ArrowRight className="w-4 h-4" />
                </button>
              </div>
            );
          })}
        </div>

        <div className="text-center mt-8 text-xs text-slate-500">
          All review approvals, evidence uploads, and remediation updates are immutably logged under the active persona identity.
        </div>
      </div>
    </div>
  );
}
