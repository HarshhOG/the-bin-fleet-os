import assert from "node:assert/strict";
import test from "node:test";

import {
  buildExpenseCategoryCreatePayload,
  buildLiabilityPartyCreatePayload,
  buildUserUpdatePayload,
  getConfigTypeLabel,
  resolveEffectiveLiabilityOptions,
} from "../src/lib/adminHelpers.ts";

test("expense category creation requires only Category Name and never sets a default liability", () => {
  const payload = buildExpenseCategoryCreatePayload({ categoryName: "  Border Permit  " });
  assert.deepEqual(payload, {
    category_name: "Border Permit",
    requires_receipt: true,
  });
  assert.equal("default_liability" in payload, false);
  assert.throws(() => buildExpenseCategoryCreatePayload({ categoryName: "   " }), /Category Name is required/);
});

test("liability parties are constructed independently of categories", () => {
  const payload = buildLiabilityPartyCreatePayload({
    partyName: "Transit Insurer",
    partyType: "other",
    description: "Cargo policy claims",
  });
  assert.deepEqual(payload, {
    party_name: "Transit Insurer",
    party_type: "OTHER",
    description: "Cargo policy claims",
  });
});

test("resolveEffectiveLiabilityOptions prefers dedicated liability_parties master", () => {
  const opts = resolveEffectiveLiabilityOptions({
    liability_parties: [
      { id: "1", code: "TRANSIT_INSURER", name: "Transit Insurer", party_type: "OTHER" },
      { id: "2", code: "COMPANY", name: "Company", party_type: "COMPANY" },
    ],
    configurable_options: {
      responsible_parties: [{ code: "FALLBACK", label: "Fallback" }],
    },
  });
  assert.deepEqual(opts, [
    { code: "TRANSIT_INSURER", label: "Transit Insurer", party_type: "OTHER" },
    { code: "COMPANY", label: "Company", party_type: "COMPANY" },
  ]);
});

test("config history labels cover SLA, Transit, Idle and System Policies consistently", () => {
  assert.equal(getConfigTypeLabel("SLA_RULES"), "SLA Rules");
  assert.equal(getConfigTypeLabel("TRANSIT_RULES"), "Transit Rules");
  assert.equal(getConfigTypeLabel("IDLE_POLICY"), "Idle Rules");
  assert.equal(getConfigTypeLabel("FINANCIAL_RULES"), "System Policy");
});

test("user edit payload validation enforces name, email and roles", () => {
  const valid = buildUserUpdatePayload({
    fullName: "  Asha Rao  ",
    email: "  Asha@TheBin.in ",
    roleCodes: ["TEAM_LEAD", "TEAM_LEAD", "LOGISTICS_EXEC"],
    teamId: "",
    status: "active",
  });
  assert.equal(valid.full_name, "Asha Rao");
  assert.equal(valid.email, "asha@thebin.in");
  assert.deepEqual(valid.role_codes, ["TEAM_LEAD", "LOGISTICS_EXEC"]);
  assert.equal(valid.team_id, null);
  assert.equal(valid.status, "ACTIVE");

  assert.throws(
    () =>
      buildUserUpdatePayload({
        fullName: "Asha",
        email: "invalid-email",
        roleCodes: ["TEAM_LEAD"],
        status: "ACTIVE",
      }),
    /Valid email address/,
  );
  assert.throws(
    () =>
      buildUserUpdatePayload({
        fullName: "Asha",
        email: "asha@thebin.in",
        roleCodes: [],
        status: "ACTIVE",
      }),
    /Select at least one role/,
  );
});
