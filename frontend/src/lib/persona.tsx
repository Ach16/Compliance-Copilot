'use client';

import React, { createContext, useContext, useEffect, useState } from 'react';

export type PersonaId =
  | 'chief_compliance_officer'
  | 'risk_operations_owner'
  | 'internal_auditor';

export interface Persona {
  id: PersonaId;
  name: string;
  role: 'COMPLIANCE_REVIEWER' | 'RISK_IMPLEMENTER' | 'INTERNAL_AUDITOR';
  badge: string;
  subtitle: string;
  responsibilities: string[];
  defaultRoute: string;
  canApprove: boolean;
  canMutate: boolean;
  accent: 'emerald' | 'cyan' | 'amber';
}

export const PERSONAS: Persona[] = [
  {
    id: 'chief_compliance_officer',
    name: 'Chief Compliance Officer',
    role: 'COMPLIANCE_REVIEWER',
    badge: 'Approver & Reviewer',
    subtitle: 'Regulatory oversight, approvals, and closure sign-off',
    responsibilities: [
      'Approve or reject gap findings, action plans, and policy amendments',
      'Verify remediation evidence and authorize action closure',
      'Full oversight of compliance posture and immutable audit trail',
    ],
    defaultRoute: '/',
    canApprove: true,
    canMutate: true,
    accent: 'emerald',
  },
  {
    id: 'risk_operations_owner',
    name: 'Risk & Operations Owner',
    role: 'RISK_IMPLEMENTER',
    badge: 'Analyst & Implementer',
    subtitle: 'Document ingestion, AI analysis, and remediation execution',
    responsibilities: [
      'Upload regulatory circulars, internal policies, and CSV references',
      'Run obligation extraction, policy mapping, and gap analysis',
      'Execute corrective actions, update progress, and upload evidence',
    ],
    defaultRoute: '/documents',
    canApprove: false,
    canMutate: true,
    accent: 'cyan',
  },
  {
    id: 'internal_auditor',
    name: 'Internal Auditor',
    role: 'INTERNAL_AUDITOR',
    badge: 'Read-Only Assurance',
    subtitle: 'Independent assurance, traceability, and audit exports',
    responsibilities: [
      'Inspect compliance KPIs, findings, and remediation progress',
      'Audit end-to-end traceability from clauses to closure',
      'Export CSV & JSON reports (read-only access, no modifications)',
    ],
    defaultRoute: '/traceability',
    canApprove: false,
    canMutate: false,
    accent: 'amber',
  },
];

export const PERSONA_STORAGE_KEY = 'cc_active_persona_id';

export function getStoredPersona(): Persona | null {
  if (typeof window === 'undefined') return null;
  const savedId = window.localStorage.getItem(PERSONA_STORAGE_KEY);
  if (!savedId) return null;
  return PERSONAS.find((p) => p.id === savedId) || null;
}

interface PersonaContextValue {
  persona: Persona | null;
  ready: boolean;
  signIn: (id: PersonaId) => Persona;
  signOut: () => void;
}

const PersonaContext = createContext<PersonaContextValue>({
  persona: null,
  ready: false,
  signIn: () => PERSONAS[0],
  signOut: () => {},
});

export function PersonaProvider({ children }: { children: React.ReactNode }) {
  const [persona, setPersona] = useState<Persona | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    setPersona(getStoredPersona());
    setReady(true);
  }, []);

  const signIn = (id: PersonaId): Persona => {
    const found = PERSONAS.find((p) => p.id === id) || PERSONAS[0];
    if (typeof window !== 'undefined') {
      window.localStorage.setItem(PERSONA_STORAGE_KEY, found.id);
    }
    setPersona(found);
    return found;
  };

  const signOut = () => {
    if (typeof window !== 'undefined') {
      window.localStorage.removeItem(PERSONA_STORAGE_KEY);
    }
    setPersona(null);
  };

  return (
    <PersonaContext.Provider value={{ persona, ready, signIn, signOut }}>
      {children}
    </PersonaContext.Provider>
  );
}

export function usePersona() {
  return useContext(PersonaContext);
}
