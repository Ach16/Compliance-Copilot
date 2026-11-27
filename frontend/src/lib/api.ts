import { getStoredPersona } from './persona';

function getPersonaHeaders(): Record<string, string> {
  const p = getStoredPersona();
  if (!p) return {};
  return {
    'X-Reviewer-Id': p.id,
    'X-Reviewer-Name': p.name,
    'X-Reviewer-Role': p.role,
  };
}

function resolveApiBase(): string {
  // In the browser on localhost, call FastAPI directly to avoid Next.js dev proxy timeouts on long LLM runs
  if (typeof window !== "undefined") {
    const host = window.location.hostname;
    if (host === "localhost" || host === "127.0.0.1") {
      return `http://${host}:8000`;
    }
    return "";
  }
  // On the server (SSR), resolve full backend URL
  const envUrl = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_API_URL;
  if (envUrl && envUrl.trim()) {
    const trimmed = envUrl.trim().replace(/\/+$/, "");
    if (trimmed.startsWith("http://") || trimmed.startsWith("https://")) {
      return trimmed;
    }
    const hostPart = trimmed.split("/")[0].split(":")[0];
    if (hostPart === "localhost" || hostPart === "127.0.0.1" || hostPart.endsWith(".internal")) {
      return `http://${trimmed}`;
    }
    if (!hostPart.includes(".")) {
      return process.env.RENDER ? `https://${hostPart}.onrender.com` : `http://${trimmed}`;
    }
    return `https://${trimmed}`;
  }
  return "http://localhost:8000";
}

export const API_BASE = resolveApiBase();

export async function apiGet<T>(path: string): Promise<T> {
  const url = `${API_BASE}${path.startsWith('/') ? path : `/${path}`}`;
  const res = await fetch(url, { cache: "no-store", headers: getPersonaHeaders() });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Request failed (${res.status})`);
  }
  return res.json();
}

export async function apiPost<T>(path: string, body: unknown): Promise<T> {
  const url = `${API_BASE}${path.startsWith('/') ? path : `/${path}`}`;
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...getPersonaHeaders() },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Request failed (${res.status})`);
  }
  return res.json();
}

export async function apiUpload<T>(path: string, formData: FormData): Promise<T> {
  const url = `${API_BASE}${path.startsWith('/') ? path : `/${path}`}`;
  const res = await fetch(url, {
    method: "POST",
    headers: getPersonaHeaders(),
    body: formData,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Upload failed (${res.status})`);
  }
  return res.json();
}
