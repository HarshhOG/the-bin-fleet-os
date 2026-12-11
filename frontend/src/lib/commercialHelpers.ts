export interface ContractChargeItemInput {
  code: string;
  label: string;
  amount: number | string;
  direction?: "VENDOR_OWES_BIN" | "BIN_OWES_VENDOR" | string;
  category?: string;
  active?: boolean;
}

export interface NormalizedContractChargeItem {
  code: string;
  label: string;
  amount: number;
  direction: "VENDOR_OWES_BIN" | "BIN_OWES_VENDOR";
  category: string;
  active: boolean;
}

export interface AllocationCandidateRow {
  obligation_id: string;
  obligation_code?: string;
  direction: string;
  outstanding_amount: number;
  allocated_amount: number | string;
}

export function formatBasisLabel(basis?: string | null): string {
  switch ((basis || "").toUpperCase()) {
    case "PER_TRIP":
      return "Per Trip Fixed";
    case "DAILY":
      return "Daily Rate";
    case "MONTHLY_PRORATED":
      return "Monthly Prorated";
    case "NONE":
      return "None / Profit Share Only";
    default:
      return basis || "Monthly Prorated";
  }
}

export function normalizeChargePayload(
  items: ContractChargeItemInput[],
  forcedDirection: "VENDOR_OWES_BIN" | "BIN_OWES_VENDOR",
  defaultCategory: string,
): NormalizedContractChargeItem[] {
  return items
    .filter((it) => (it.label || "").trim().length > 0 && Number(it.amount || 0) > 0)
    .map((it, idx) => ({
      code: (it.code || `CHG_${idx + 1}`).trim().toUpperCase().replace(/\s+/g, "_"),
      label: it.label.trim(),
      amount: Math.round(Number(it.amount) * 100) / 100,
      direction: forcedDirection,
      category: (it.category || defaultCategory).trim().toUpperCase(),
      active: it.active !== false,
    }));
}

export function validateMultiAllocations(
  unallocatedAmount: number,
  paymentDirection: string,
  rows: AllocationCandidateRow[],
): { valid: boolean; total: number; items: Array<{ obligation_id: string; allocated_amount: number }>; error: string | null } {
  const items: Array<{ obligation_id: string; allocated_amount: number }> = [];
  let total = 0;

  for (const row of rows) {
    const raw = Number(row.allocated_amount || 0);
    if (!Number.isFinite(raw) || raw <= 0) continue;
    const amt = Math.round(raw * 100) / 100;
    if (row.direction !== paymentDirection) {
      return {
        valid: false,
        total: 0,
        items: [],
        error: `Cannot allocate a ${paymentDirection} payment to a ${row.direction} obligation (${row.obligation_code || row.obligation_id}). Gross receivables and payables must stay separate.`,
      };
    }
    if (amt > Number(row.outstanding_amount) + 0.001) {
      return {
        valid: false,
        total: 0,
        items: [],
        error: `Allocation ${amt.toFixed(2)} exceeds obligation outstanding ${Number(row.outstanding_amount).toFixed(2)} for ${row.obligation_code || row.obligation_id}.`,
      };
    }
    total = Math.round((total + amt) * 100) / 100;
    items.push({ obligation_id: row.obligation_id, allocated_amount: amt });
  }

  if (items.length === 0) {
    return {
      valid: false,
      total: 0,
      items: [],
      error: "Enter at least one positive allocation amount.",
    };
  }
  if (total > Number(unallocatedAmount) + 0.001) {
    return {
      valid: false,
      total,
      items: [],
      error: `Total allocated (${total.toFixed(2)}) exceeds payment unallocated balance (${Number(unallocatedAmount).toFixed(2)}).`,
    };
  }

  return { valid: true, total, items, error: null };
}

export function calculateGrossSeparateTotals(
  obligations: Array<{
    direction: string;
    amount_due: number;
    amount_settled: number;
    outstanding_amount: number;
    status?: string;
  }>,
): {
  grossReceivableDue: number;
  grossReceivableSettled: number;
  grossReceivableOutstanding: number;
  grossPayableDue: number;
  grossPayableSettled: number;
  grossPayableOutstanding: number;
} {
  let grossReceivableDue = 0;
  let grossReceivableSettled = 0;
  let grossReceivableOutstanding = 0;
  let grossPayableDue = 0;
  let grossPayableSettled = 0;
  let grossPayableOutstanding = 0;

  for (const o of obligations) {
    if (o.status === "REVERSED") continue;
    const due = Number(o.amount_due || 0);
    const settled = Number(o.amount_settled || 0);
    const out = Number(o.outstanding_amount || 0);
    if (o.direction === "RECEIVABLE") {
      grossReceivableDue += due;
      grossReceivableSettled += settled;
      grossReceivableOutstanding += out;
    } else if (o.direction === "PAYABLE") {
      grossPayableDue += due;
      grossPayableSettled += settled;
      grossPayableOutstanding += out;
    }
  }

  const r = (v: number) => Math.round(v * 100) / 100;
  return {
    grossReceivableDue: r(grossReceivableDue),
    grossReceivableSettled: r(grossReceivableSettled),
    grossReceivableOutstanding: r(grossReceivableOutstanding),
    grossPayableDue: r(grossPayableDue),
    grossPayableSettled: r(grossPayableSettled),
    grossPayableOutstanding: r(grossPayableOutstanding),
  };
}
