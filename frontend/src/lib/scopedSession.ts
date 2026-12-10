export interface SessionUser {
  id: string;
  email: string;
  tenant_id: string;
  tenant_name: string;
  employee_id: string | null;
  team_id?: string | null;
  vendor_id?: string | null;
  full_name: string;
  designation: string;
  roles: string[];
  permissions: string[];
}

export interface JwtClaims {
  sub?: string;
  tenant_id?: string;
  exp?: number;
  iat?: number;
}

function decodeBase64Url(segment: string): string {
  const normalized = segment.replace(/-/g, "+").replace(/_/g, "/");
  const padding = normalized.length % 4 === 0 ? "" : "=".repeat(4 - (normalized.length % 4));
  const binary = atob(normalized + padding);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return new TextDecoder().decode(bytes);
}

export function parseJwtClaims(token: string): JwtClaims | null {
  try {
    const parts = token.split(".");
    if (parts.length !== 3 || !parts[1]) return null;
    const parsed = JSON.parse(decodeBase64Url(parts[1])) as unknown;
    if (!parsed || typeof parsed !== "object") return null;
    return parsed as JwtClaims;
  } catch {
    return null;
  }
}

export function isTokenValidForUser(
  token: string | null | undefined,
  user: SessionUser | null | undefined,
  nowMs: number = Date.now(),
): { valid: boolean; claims: JwtClaims | null } {
  if (!token || !user || !user.id || !user.tenant_id) {
    return { valid: false, claims: null };
  }
  const claims = parseJwtClaims(token);
  if (!claims) {
    return { valid: false, claims: null };
  }
  if (typeof claims.exp !== "number" || claims.exp * 1000 <= nowMs) {
    return { valid: false, claims: null };
  }
  if (!claims.tenant_id || claims.tenant_id !== user.tenant_id) {
    return { valid: false, claims: null };
  }
  if (!claims.sub || String(claims.sub) !== String(user.id)) {
    return { valid: false, claims: null };
  }
  return { valid: true, claims };
}

export function buildSessionScopeKey(user: SessionUser, claims: JwtClaims | null): string {
  return `${user.tenant_id}:${user.id}:${claims?.iat ?? 0}`;
}

export class ScopedGetCache {
  private entries = new Map<string, { value: unknown; expiresAt: number }>();
  private inFlight = new Map<string, Promise<unknown>>();

  private key(scopeKey: string, path: string): string {
    return `${scopeKey}::${path}`;
  }

  getCached<T>(scopeKey: string, path: string, nowMs: number = Date.now()): T | undefined {
    const k = this.key(scopeKey, path);
    const hit = this.entries.get(k);
    if (!hit) return undefined;
    if (hit.expiresAt <= nowMs) {
      this.entries.delete(k);
      return undefined;
    }
    return hit.value as T;
  }

  async getOrLoad<T>(
    scopeKey: string,
    path: string,
    ttlMs: number,
    loader: () => Promise<T>,
    nowMs: number = Date.now(),
  ): Promise<T> {
    if (ttlMs > 0) {
      const cached = this.getCached<T>(scopeKey, path, nowMs);
      if (cached !== undefined) {
        return cached;
      }
    }

    const k = this.key(scopeKey, path);
    const existing = this.inFlight.get(k) as Promise<T> | undefined;
    if (existing) {
      return existing;
    }

    const promise = loader()
      .then((result) => {
        if (ttlMs > 0) {
          this.entries.set(k, { value: result, expiresAt: Date.now() + ttlMs });
        }
        return result;
      })
      .finally(() => {
        this.inFlight.delete(k);
      });

    this.inFlight.set(k, promise);
    return promise;
  }

  invalidateScope(scopeKey: string, pathPrefix?: string): void {
    const scopePrefix = `${scopeKey}::${pathPrefix ?? ""}`;
    for (const k of this.entries.keys()) {
      if (k.startsWith(scopePrefix)) {
        this.entries.delete(k);
      }
    }
    for (const k of this.inFlight.keys()) {
      if (k.startsWith(scopePrefix)) {
        this.inFlight.delete(k);
      }
    }
  }

  clearAll(): void {
    this.entries.clear();
    this.inFlight.clear();
  }
}
