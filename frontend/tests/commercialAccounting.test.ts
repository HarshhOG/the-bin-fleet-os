import test from "node:test";
import assert from "node:assert/strict";

import {
  calculateGrossSeparateTotals,
  formatBasisLabel,
  normalizeChargePayload,
  validateMultiAllocations,
} from "../src/lib/commercialHelpers.ts";

test("commercialHelpers formats contract rental bases clearly", () => {
  assert.equal(formatBasisLabel("PER_TRIP"), "Per Trip Fixed");
  assert.equal(formatBasisLabel("DAILY"), "Daily Rate");
  assert.equal(formatBasisLabel("MONTHLY_PRORATED"), "Monthly Prorated");
  assert.equal(formatBasisLabel("NONE"), "None / Profit Share Only");
});

test("normalizeChargePayload forces direction and filters blank items", () => {
  const charges = normalizeChargePayload(
    [
      { code: " gps_fee ", label: " GPS Fee ", amount: "250.5" },
      { code: "EMPTY", label: "   ", amount: "100" },
    ],
    "VENDOR_OWES_BIN",
    "CHARGE",
  );
  assert.equal(charges.length, 1);
  assert.equal(charges[0].code, "GPS_FEE");
  assert.equal(charges[0].direction, "VENDOR_OWES_BIN");
  assert.equal(charges[0].amount, 250.5);
});

test("validateMultiAllocations supports multi-trip splits and blocks cross-direction netting or over-allocation", () => {
  const ok = validateMultiAllocations(10000, "RECEIVABLE", [
    { obligation_id: "o1", obligation_code: "OBL-1", direction: "RECEIVABLE", outstanding_amount: 6000, allocated_amount: 6000 },
    { obligation_id: "o2", obligation_code: "OBL-2", direction: "RECEIVABLE", outstanding_amount: 5000, allocated_amount: 4000 },
  ]);
  assert.equal(ok.valid, true);
  assert.equal(ok.total, 10000);
  assert.equal(ok.items.length, 2);

  const crossDirection = validateMultiAllocations(10000, "RECEIVABLE", [
    { obligation_id: "o3", obligation_code: "OBL-3", direction: "PAYABLE", outstanding_amount: 5000, allocated_amount: 2000 },
  ]);
  assert.equal(crossDirection.valid, false);
  assert.match(crossDirection.error || "", /Gross receivables and payables must stay separate/);

  const overAlloc = validateMultiAllocations(3000, "PAYABLE", [
    { obligation_id: "o3", obligation_code: "OBL-3", direction: "PAYABLE", outstanding_amount: 5000, allocated_amount: 3500 },
  ]);
  assert.equal(overAlloc.valid, false);
  assert.match(overAlloc.error || "", /exceeds payment unallocated balance/);
});

test("calculateGrossSeparateTotals maintains separate gross receivables and gross payables", () => {
  const totals = calculateGrossSeparateTotals([
    { direction: "RECEIVABLE", amount_due: 5000, amount_settled: 2000, outstanding_amount: 3000, status: "PARTIALLY_SETTLED" },
    { direction: "PAYABLE", amount_due: 4000, amount_settled: 1000, outstanding_amount: 3000, status: "PARTIALLY_SETTLED" },
    { direction: "RECEIVABLE", amount_due: 999, amount_settled: 0, outstanding_amount: 999, status: "REVERSED" },
  ]);
  assert.equal(totals.grossReceivableDue, 5000);
  assert.equal(totals.grossReceivableOutstanding, 3000);
  assert.equal(totals.grossPayableDue, 4000);
  assert.equal(totals.grossPayableOutstanding, 3000);
});
