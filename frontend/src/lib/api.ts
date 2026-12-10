import {
  buildSessionScopeKey,
  isTokenValidForUser,
  ScopedGetCache,
  SessionUser,
} from "./scopedSession";

export type { SessionUser };

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api/v1";

const scopedCache = new ScopedGetCache();

const CACHE_TTL_MS_BY_PREFIX: Array<[string, number]> = [
  ["/masters/bootstrap", 60_000],
  ["/attendance/idle-alerts", 20_000],
];

function getCacheTtlMs(path: string): number {
  for (const [prefix, ttl] of CACHE_TTL_MS_BY_PREFIX) {
    if (path.startsWith(prefix)) {
      return ttl;
    }
  }
  return 0;
}

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem("bin_access_token");
}

export function getStoredUser(): SessionUser | null {
  if (typeof window === "undefined") return null;
  const raw = localStorage.getItem("bin_user");
  if (!raw) return null;
  try {
    return JSON.parse(raw) as SessionUser;
  } catch {
    return null;
  }
}

export function clearSession(): void {
  scopedCache.clearAll();
  if (typeof window === "undefined") return;
  localStorage.removeItem("bin_access_token");
  localStorage.removeItem("bin_user");
}

export function saveSession(token: string, user: SessionUser): void {
  scopedCache.clearAll();
  if (typeof window === "undefined") return;
  localStorage.setItem("bin_access_token", token);
  localStorage.setItem("bin_user", JSON.stringify(user));
}

export function getValidatedSession(): {
  token: string;
  user: SessionUser;
  scopeKey: string;
} | null {
  if (typeof window === "undefined") return null;
  const token = getStoredToken();
  const user = getStoredUser();
  const check = isTokenValidForUser(token, user);
  if (!check.valid || !token || !user) {
    clearSession();
    return null;
  }
  return {
    token,
    user,
    scopeKey: buildSessionScopeKey(user, check.claims),
  };
}

export function invalidateApiCache(pathPrefix?: string): void {
  const session = getValidatedSession();
  if (!session) {
    scopedCache.clearAll();
    return;
  }
  scopedCache.invalidateScope(session.scopeKey, pathPrefix);
}

async function performApiFetch<T>(
  path: string,
  init: RequestInit,
  token: string | null,
  user: SessionUser | null,
): Promise<T> {
  const headers = new Headers(init.headers);
  if (!headers.has("Content-Type") && init.body) {
    headers.set("Content-Type", "application/json");
  }
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (user?.tenant_id) {
    headers.set("X-Tenant-ID", user.tenant_id);
  }

  const res = await fetch(`${API_BASE}${path}`, { ...init, headers });
  if (res.status === 401 && typeof window !== "undefined") {
    clearSession();
    if (!window.location.pathname.startsWith("/login")) {
      window.location.replace("/login");
    }
    throw new Error("Session expired");
  }
  if (!res.ok) {
    let message = `HTTP ${res.status}`;
    try {
      const err = await res.json();
      message = err.detail || err.error?.message || message;
    } catch {
      // ignore
    }
    throw new Error(message);
  }
  return (await res.json()) as T;
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method || "GET").toUpperCase();
  const isLoginRequest = path === "/auth/login";

  if (isLoginRequest) {
    return performApiFetch<T>(path, init, null, null);
  }

  const session = getValidatedSession();
  if (!session) {
    if (typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
      window.location.replace("/login");
    }
    throw new Error("Authentication required");
  }

  if (method === "GET" && init.cache !== "no-store") {
    const ttlMs = getCacheTtlMs(path);
    return scopedCache.getOrLoad<T>(session.scopeKey, path, ttlMs, () =>
      performApiFetch<T>(path, init, session.token, session.user),
    );
  }

  const result = await performApiFetch<T>(path, init, session.token, session.user);
  if (method !== "GET") {
    scopedCache.invalidateScope(session.scopeKey);
  }
  return result;
}

export async function apiDownload(path: string, filename: string): Promise<void> {
  const session = getValidatedSession();
  if (!session) {
    if (typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
      window.location.replace("/login");
    }
    throw new Error("Authentication required");
  }
  const headers = new Headers();
  headers.set("Authorization", `Bearer ${session.token}`);
  headers.set("X-Tenant-ID", session.user.tenant_id);

  const res = await fetch(`${API_BASE}${path}`, { headers });
  if (res.status === 401 && typeof window !== "undefined") {
    clearSession();
    if (!window.location.pathname.startsWith("/login")) {
      window.location.replace("/login");
    }
    throw new Error("Session expired");
  }
  if (!res.ok) throw new Error(`Download failed (HTTP ${res.status})`);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function formatINR(amount: number | string | null | undefined): string {
  const num = Number(amount ?? 0);
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(num);
}
