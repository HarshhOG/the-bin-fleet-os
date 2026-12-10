import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  buildSessionScopeKey,
  isTokenValidForUser,
  ScopedGetCache,
} from "../src/lib/scopedSession.ts";
import type { SessionUser } from "../src/lib/scopedSession.ts";

function makeJwt(payload: Record<string, unknown>): string {
  const encode = (obj: Record<string, unknown>) =>
    Buffer.from(JSON.stringify(obj), "utf-8").toString("base64url");
  return `${encode({ alg: "HS256", typ: "JWT" })}.${encode(payload)}.signature`;
}

function makeUser(id: string, tenantId: string, email: string): SessionUser {
  return {
    id,
    email,
    tenant_id: tenantId,
    tenant_name: `Tenant ${tenantId}`,
    employee_id: null,
    full_name: email,
    designation: "Admin",
    roles: ["ADMIN"],
    permissions: [],
  };
}

describe("JWT validation and multi-tenant cache isolation", () => {
  it("rejects expired, malformed, and tenant-mismatched JWTs", () => {
    const nowMs = 1_700_000_000_000;
    const nowSec = Math.floor(nowMs / 1000);
    const userA = makeUser("user-1", "tenant-a", "a@example.com");

    const validToken = makeJwt({
      sub: "user-1",
      tenant_id: "tenant-a",
      iat: nowSec - 60,
      exp: nowSec + 3600,
    });
    assert.equal(isTokenValidForUser(validToken, userA, nowMs).valid, true);

    const expiredToken = makeJwt({
      sub: "user-1",
      tenant_id: "tenant-a",
      iat: nowSec - 3600,
      exp: nowSec - 1,
    });
    assert.equal(isTokenValidForUser(expiredToken, userA, nowMs).valid, false);

    const wrongTenantToken = makeJwt({
      sub: "user-1",
      tenant_id: "tenant-b",
      iat: nowSec - 60,
      exp: nowSec + 3600,
    });
    assert.equal(isTokenValidForUser(wrongTenantToken, userA, nowMs).valid, false);

    const wrongSubjectToken = makeJwt({
      sub: "user-999",
      tenant_id: "tenant-a",
      iat: nowSec - 60,
      exp: nowSec + 3600,
    });
    assert.equal(isTokenValidForUser(wrongSubjectToken, userA, nowMs).valid, false);

    assert.equal(isTokenValidForUser("not-a-jwt", userA, nowMs).valid, false);
    assert.equal(isTokenValidForUser(validToken, null, nowMs).valid, false);
  });

  it("isolates cache entries across tenants and users and deduplicates concurrent GETs", async () => {
    const cache = new ScopedGetCache();
    const userA = makeUser("user-1", "tenant-a", "a@example.com");
    const userB = makeUser("user-2", "tenant-b", "b@example.com");
    const scopeA = buildSessionScopeKey(userA, { iat: 100 });
    const scopeB = buildSessionScopeKey(userB, { iat: 100 });

    let callsA = 0;
    let callsB = 0;

    // Concurrent calls in Scope A trigger only 1 loader execution
    const [a1, a2] = await Promise.all([
      cache.getOrLoad(scopeA, "/masters/bootstrap", 60_000, async () => {
        callsA += 1;
        return { tenant: "A" };
      }),
      cache.getOrLoad(scopeA, "/masters/bootstrap", 60_000, async () => {
        callsA += 1;
        return { tenant: "A-dup" };
      }),
    ]);
    assert.equal(callsA, 1);
    assert.deepEqual(a1, { tenant: "A" });
    assert.deepEqual(a2, { tenant: "A" });

    // Scope B on exact same path never receives Scope A cached value
    const b1 = await cache.getOrLoad(scopeB, "/masters/bootstrap", 60_000, async () => {
      callsB += 1;
      return { tenant: "B" };
    });
    assert.equal(callsB, 1);
    assert.deepEqual(b1, { tenant: "B" });

    // Invalidating Scope A leaves Scope B untouched
    cache.invalidateScope(scopeA);
    assert.equal(cache.getCached(scopeA, "/masters/bootstrap"), undefined);
    assert.deepEqual(cache.getCached(scopeB, "/masters/bootstrap"), { tenant: "B" });

    // clearAll wipes every scope cleanly
    cache.clearAll();
    assert.equal(cache.getCached(scopeB, "/masters/bootstrap"), undefined);
  });
});
