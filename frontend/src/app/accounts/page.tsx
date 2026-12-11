"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { apiFetch, formatINR } from "@/lib/api";
import { validateMultiAllocations } from "@/lib/commercialHelpers";

interface ObligationRow {
  id: string;
  obligation_code: string;
  queue_type: string;
  obligation_type: string;
  direction: string;
  party_type: string;
  party_name: string;
  vendor_id?: string | null;
  trip_id: string | null;
  trip_code: string | null;
  amount_due: number;
  amount_settled: number;
  outstanding_amount: number;
  due_date?: string | null;
  ageing_days?: number;
  status: string;
  verification_status?: string;
  adjusted_from_obligation_id?: string | null;
}

interface VendorGrossRow {
  vendor_id: string;
  vendor_code: string;
  business_name: string;
  gross_receivable_outstanding: number;
  gross_payable_outstanding: number;
  unallocated_receivable_advances: number;
  unallocated_payable_advances: number;
}

interface PaymentRow {
  id: string;
  payment_code: string;
  classification_type: string;
  direction: string;
  payer_type: string;
  recipient_type: string;
  linked_vendor_id?: string | null;
  linked_trip_id?: string | null;
  amount: number;
  allocated_amount: number;
  unallocated_amount: number;
  payment_date: string;
  payment_mode: string;
  utr_number: string | null;
  status: string;
  is_advance: boolean;
  allocations?: Array<{
    id: string;
    obligation_id: string;
    obligation_code: string | null;
    trip_id: string | null;
    allocated_amount: number;
    is_reversed: boolean;
  }>;
}

interface VendorOption {
  id: string;
  vendor_code: string;
  business_name: string;
}

interface Bootstrap {
  payment_modes: Array<{ id: string; code: string; name: string }>;
}

const QUEUES = [
  { key: "VENDOR_RECEIVABLE", label: "1. Vendor Receivables (BIN Owes <- Vendor)" },
  { key: "VENDOR_PAYABLE", label: "2. Vendor Payables (BIN -> Vendor)" },
  { key: "REIMBURSEMENT", label: "3. Driver / Emp Reimbursement" },
  { key: "CUSTOMER_RECEIVABLE", label: "4. Customer Receivables" },
  { key: "COMPANY_EXPENSE", label: "5. Company Expenses" },
];

export default function AccountsPage() {
  const [activeQueue, setActiveQueue] = useState("VENDOR_RECEIVABLE");
  const [obligations, setObligations] = useState<ObligationRow[]>([]);
  const [allOpenObligations, setAllOpenObligations] = useState<ObligationRow[]>([]);
  const [vendorSummary, setVendorSummary] = useState<VendorGrossRow[]>([]);
  const [vendors, setVendors] = useState<VendorOption[]>([]);
  const [payments, setPayments] = useState<PaymentRow[]>([]);
  const [modes, setModes] = useState<Bootstrap["payment_modes"]>([]);

  const [selectedObl, setSelectedObl] = useState<ObligationRow | null>(null);
  const [payAmount, setPayAmount] = useState("");
  const [modeId, setModeId] = useState("");
  const [utr, setUtr] = useState("");

  const [showGeneralPayment, setShowGeneralPayment] = useState(false);
  const [genDirection, setGenDirection] = useState<"RECEIVABLE" | "PAYABLE">("RECEIVABLE");
  const [genVendorId, setGenVendorId] = useState("");
  const [genAmount, setGenAmount] = useState("");
  const [genIsAdvance, setGenIsAdvance] = useState(true);
  const [genUtr, setGenUtr] = useState("");
  const [genRemarks, setGenRemarks] = useState("");

  const [allocPayment, setAllocPayment] = useState<PaymentRow | null>(null);
  const [allocAmounts, setAllocAmounts] = useState<Record<string, string>>({});

  const [adjObl, setAdjObl] = useState<ObligationRow | null>(null);
  const [adjType, setAdjType] = useState<"ADDITIONAL_CHARGE" | "CREDIT_OR_WAIVER">("CREDIT_OR_WAIVER");
  const [adjAmount, setAdjAmount] = useState("");
  const [adjReason, setAdjReason] = useState("");

  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  async function loadAll(queueKey = activeQueue) {
    const [obls, pays, ms, gross, vnds, vRecv, vPay, reim, cust] = await Promise.all([
      apiFetch<ObligationRow[]>(`/accounts/queues/${queueKey}`),
      apiFetch<PaymentRow[]>("/payments"),
      apiFetch<Bootstrap>("/masters/bootstrap"),
      apiFetch<VendorGrossRow[]>("/accounts/vendor-gross-summary").catch(() => []),
      apiFetch<VendorOption[]>("/vendors").catch(() => []),
      apiFetch<ObligationRow[]>("/accounts/queues/VENDOR_RECEIVABLE").catch(() => []),
      apiFetch<ObligationRow[]>("/accounts/queues/VENDOR_PAYABLE").catch(() => []),
      apiFetch<ObligationRow[]>("/accounts/queues/REIMBURSEMENT").catch(() => []),
      apiFetch<ObligationRow[]>("/accounts/queues/CUSTOMER_RECEIVABLE").catch(() => []),
    ]);
    setObligations(obls);
    setPayments(pays);
    setModes(ms.payment_modes);
    if (ms.payment_modes.length && !modeId) setModeId(ms.payment_modes[0].id);
    setVendorSummary(gross);
    setVendors(vnds);
    if (vnds.length && !genVendorId) setGenVendorId(vnds[0].id);
    setAllOpenObligations([...vRecv, ...vPay, ...reim, ...cust].filter((o) => o.outstanding_amount > 0));
  }

  useEffect(() => {
    loadAll(activeQueue).catch((e) => setErr(e.message));
  }, [activeQueue]);

  const grossTotals = useMemo(() => {
    return vendorSummary.reduce(
      (acc, v) => {
        acc.recv += Number(v.gross_receivable_outstanding || 0);
        acc.pay += Number(v.gross_payable_outstanding || 0);
        acc.advRecv += Number(v.unallocated_receivable_advances || 0);
        acc.advPay += Number(v.unallocated_payable_advances || 0);
        return acc;
      },
      { recv: 0, pay: 0, advRecv: 0, advPay: 0 },
    );
  }, [vendorSummary]);

  async function recordPaymentForObligation(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedObl) return;
    setErr("");
    setMsg("");
    try {
      const isRecv = selectedObl.direction === "RECEIVABLE";
      const isVendorRecv = selectedObl.queue_type === "VENDOR_RECEIVABLE";
      const pay = await apiFetch<{ id: string; payment_code: string }>("/payments", {
        method: "POST",
        body: JSON.stringify({
          classification_type: isRecv ? (isVendorRecv ? "VENDOR_RECEIPT" : "CUSTOMER_COLLECTION") : "VENDOR_SETTLEMENT",
          direction: selectedObl.direction,
          payer_type: isRecv ? selectedObl.party_type : "NINJACART",
          recipient_type: isRecv ? "NINJACART" : selectedObl.party_type,
          linked_trip_id: selectedObl.trip_id,
          linked_vendor_id: selectedObl.vendor_id || null,
          amount: Number(payAmount),
          payment_date: new Date().toISOString().slice(0, 10),
          payment_mode_id: modeId,
          utr_number: utr || null,
          remarks: `Created for ${selectedObl.obligation_code}`,
        }),
      });
      setMsg(`Payment ${pay.payment_code} created (Pending Maker-Checker Approval).`);
      setSelectedObl(null);
      setPayAmount("");
      setUtr("");
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to record payment");
    }
  }

  async function recordGeneralVendorPayment(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    try {
      const isRecv = genDirection === "RECEIVABLE";
      const pay = await apiFetch<{ id: string; payment_code: string }>("/payments", {
        method: "POST",
        body: JSON.stringify({
          classification_type: isRecv ? (genIsAdvance ? "ADVANCE_RECOVERY" : "VENDOR_RECEIPT") : "VENDOR_SETTLEMENT",
          direction: genDirection,
          payer_type: isRecv ? "VENDOR" : "NINJACART",
          recipient_type: isRecv ? "NINJACART" : "VENDOR",
          linked_vendor_id: genVendorId,
          amount: Number(genAmount),
          payment_date: new Date().toISOString().slice(0, 10),
          payment_mode_id: modeId,
          utr_number: genUtr || null,
          is_advance: genIsAdvance,
          remarks: genRemarks || (genIsAdvance ? "Vendor unallocated advance" : "Vendor settlement/receipt"),
        }),
      });
      setMsg(`Payment ${pay.payment_code} recorded (Pending Maker-Checker Approval).`);
      setShowGeneralPayment(false);
      setGenAmount("");
      setGenUtr("");
      setGenRemarks("");
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to record payment");
    }
  }

  async function approvePayment(paymentId: string) {
    setErr("");
    setMsg("");
    try {
      await apiFetch(`/payments/${paymentId}/approve`, { method: "POST" });
      setMsg("Payment approved & posted.");
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Approval failed");
    }
  }

  function openAllocationModal(payment: PaymentRow) {
    setErr("");
    setAllocPayment(payment);
    setAllocAmounts({});
  }

  async function submitMultiAllocation(e: React.FormEvent) {
    e.preventDefault();
    if (!allocPayment) return;
    setErr("");
    setMsg("");

    const matchingCandidates = allOpenObligations
      .filter((o) => o.direction === allocPayment.direction)
      .filter((o) => !allocPayment.linked_vendor_id || o.vendor_id === allocPayment.linked_vendor_id);

    const validation = validateMultiAllocations(
      allocPayment.unallocated_amount,
      allocPayment.direction,
      matchingCandidates.map((o) => ({
        obligation_id: o.id,
        obligation_code: o.obligation_code,
        direction: o.direction,
        outstanding_amount: o.outstanding_amount,
        allocated_amount: allocAmounts[o.id] || 0,
      })),
    );
    if (!validation.valid) {
      setErr(validation.error || "Invalid allocation");
      return;
    }

    try {
      await apiFetch(`/payments/${allocPayment.id}/allocations`, {
        method: "POST",
        body: JSON.stringify({ allocations: validation.items }),
      });
      setMsg(`Allocated ${formatINR(validation.total)} across ${validation.items.length} obligation(s) from ${allocPayment.payment_code}.`);
      setAllocPayment(null);
      setAllocAmounts({});
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Allocation failed");
    }
  }

  async function submitAdjustment(e: React.FormEvent) {
    e.preventDefault();
    if (!adjObl) return;
    setErr("");
    setMsg("");
    try {
      const res = await apiFetch<{ adjustment_code: string }>(`/obligations/${adjObl.id}/adjustments`, {
        method: "POST",
        body: JSON.stringify({
          adjustment_type: adjType,
          amount: Number(adjAmount),
          reason: adjReason.trim(),
        }),
      });
      setMsg(`Recorded append-only adjustment ${res.adjustment_code} against ${adjObl.obligation_code}.`);
      setAdjObl(null);
      setAdjAmount("");
      setAdjReason("");
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Adjustment failed");
    }
  }

  async function reversePayment(paymentId: string) {
    const reason = window.prompt("Enter mandatory reversal reason:");
    if (!reason) return;
    setErr("");
    setMsg("");
    try {
      await apiFetch(`/payments/${paymentId}/reverse`, {
        method: "POST",
        body: JSON.stringify({ reason }),
      });
      setMsg("Payment reversed with counter-entry.");
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Reversal failed");
    }
  }

  const candidateAllocObls = allocPayment
    ? allOpenObligations.filter(
        (o) =>
          o.direction === allocPayment.direction &&
          (!allocPayment.linked_vendor_id || o.vendor_id === allocPayment.linked_vendor_id),
      )
    : [];

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Accounts & Reconciliation Control</h1>
          <p className="text-sm text-slate-500">
            Separate gross receivables & gross payables, multi-trip payment allocations, advances, adjustments & non-destructive reversals
          </p>
        </div>
        <button
          onClick={() => setShowGeneralPayment((v) => !v)}
          className="px-3.5 py-2 rounded-lg bg-[#FF5728] text-white text-xs font-semibold hover:bg-[#e54d22]"
        >
          {showGeneralPayment ? "Close Payment Form" : "+ Record Vendor Payment / Advance"}
        </button>
      </div>

      {/* Gross Receivables vs Gross Payables Summary */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <div className="bg-white border border-sky-200 rounded-xl p-4">
          <div className="text-[11px] font-semibold uppercase text-sky-700">Gross Vendor Receivables</div>
          <div className="text-lg font-bold text-slate-900 mt-1">{formatINR(grossTotals.recv)}</div>
          <div className="text-[11px] text-slate-500">Vendor owes BIN (never auto-netted)</div>
        </div>
        <div className="bg-white border border-amber-200 rounded-xl p-4">
          <div className="text-[11px] font-semibold uppercase text-amber-700">Gross Vendor Payables</div>
          <div className="text-lg font-bold text-slate-900 mt-1">{formatINR(grossTotals.pay)}</div>
          <div className="text-[11px] text-slate-500">BIN owes vendor (never auto-netted)</div>
        </div>
        <div className="bg-white border border-slate-200 rounded-xl p-4">
          <div className="text-[11px] font-semibold uppercase text-slate-500">Unallocated Receipt Advances</div>
          <div className="text-lg font-bold text-emerald-700 mt-1">{formatINR(grossTotals.advRecv)}</div>
          <div className="text-[11px] text-slate-500">Pending allocation to vendor receivables</div>
        </div>
        <div className="bg-white border border-slate-200 rounded-xl p-4">
          <div className="text-[11px] font-semibold uppercase text-slate-500">Unallocated Payout Advances</div>
          <div className="text-lg font-bold text-indigo-700 mt-1">{formatINR(grossTotals.advPay)}</div>
          <div className="text-[11px] text-slate-500">Pending allocation to vendor payables</div>
        </div>
      </div>

      {msg && <div className="bg-emerald-50 border border-emerald-200 text-emerald-800 px-4 py-2.5 rounded-lg text-sm">{msg}</div>}
      {err && <div className="bg-rose-50 border border-rose-200 text-rose-700 px-4 py-2.5 rounded-lg text-sm">{err}</div>}

      {showGeneralPayment && (
        <form onSubmit={recordGeneralVendorPayment} className="bg-white border border-slate-200 rounded-xl p-4 grid grid-cols-1 md:grid-cols-6 gap-3 items-end text-xs">
          <div>
            <label className="block font-semibold text-slate-600">Direction</label>
            <select value={genDirection} onChange={(e) => setGenDirection(e.target.value as "RECEIVABLE" | "PAYABLE")} className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5">
              <option value="RECEIVABLE">RECEIVABLE (Vendor -&gt; BIN)</option>
              <option value="PAYABLE">PAYABLE (BIN -&gt; Vendor)</option>
            </select>
          </div>
          <div>
            <label className="block font-semibold text-slate-600">Vendor *</label>
            <select required value={genVendorId} onChange={(e) => setGenVendorId(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5">
              {vendors.map((v) => <option key={v.id} value={v.id}>{v.business_name} ({v.vendor_code})</option>)}
            </select>
          </div>
          <div>
            <label className="block font-semibold text-slate-600">Amount (₹) *</label>
            <input type="number" step="0.01" required min={0.01} value={genAmount} onChange={(e) => setGenAmount(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5" />
          </div>
          <div>
            <label className="block font-semibold text-slate-600">Mode & UTR</label>
            <div className="mt-1 grid grid-cols-2 gap-1">
              <select value={modeId} onChange={(e) => setModeId(e.target.value)} className="rounded-lg border border-slate-300 px-2 py-1.5">
                {modes.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
              </select>
              <input value={genUtr} onChange={(e) => setGenUtr(e.target.value)} placeholder="UTR" className="rounded-lg border border-slate-300 px-2 py-1.5" />
            </div>
          </div>
          <div>
            <label className="flex items-center gap-2 font-semibold text-slate-700 mb-1">
              <input type="checkbox" checked={genIsAdvance} onChange={(e) => setGenIsAdvance(e.target.checked)} />
              Unallocated Advance
            </label>
            <input value={genRemarks} onChange={(e) => setGenRemarks(e.target.value)} placeholder="Remarks" className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5" />
          </div>
          <button type="submit" className="px-3 py-2 rounded-lg bg-emerald-600 text-white font-semibold">Save Payment</button>
        </form>
      )}

      {/* 5 Work Queues Tabs */}
      <div className="flex flex-wrap gap-2">
        {QUEUES.map((q) => (
          <button
            key={q.key}
            onClick={() => setActiveQueue(q.key)}
            className={`px-3.5 py-2 rounded-lg text-xs font-semibold ${
              activeQueue === q.key ? "bg-slate-900 text-white" : "bg-white border border-slate-300 text-slate-700"
            }`}
          >
            {q.label}
          </button>
        ))}
      </div>

      {selectedObl && (
        <form onSubmit={recordPaymentForObligation} className="bg-white border border-emerald-300 rounded-xl p-4 grid grid-cols-1 md:grid-cols-5 gap-3 items-end">
          <div>
            <div className="text-xs font-semibold text-slate-500">Target Obligation ({selectedObl.direction})</div>
            <div className="text-sm font-bold text-slate-900">{selectedObl.obligation_code} ({selectedObl.party_name})</div>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Amount (₹)</label>
            <input type="number" step="0.01" required value={payAmount} onChange={(e) => setPayAmount(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Mode</label>
            <select value={modeId} onChange={(e) => setModeId(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm">
              {modes.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">UTR / Ref</label>
            <input value={utr} onChange={(e) => setUtr(e.target.value)} placeholder="UTR123456" className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-sm" />
          </div>
          <div className="flex gap-2">
            <button type="submit" className="px-3 py-2 rounded-lg bg-emerald-600 text-white text-xs font-semibold hover:bg-emerald-700">
              Record
            </button>
            <button type="button" onClick={() => setSelectedObl(null)} className="px-3 py-2 rounded-lg border border-slate-300 text-xs font-semibold">
              Cancel
            </button>
          </div>
        </form>
      )}

      {adjObl && (
        <form onSubmit={submitAdjustment} className="bg-amber-50/50 border border-amber-300 rounded-xl p-4 grid grid-cols-1 md:grid-cols-5 gap-3 items-end text-xs">
          <div>
            <div className="font-semibold text-slate-600">Append-Only Adjustment Target</div>
            <div className="font-bold text-slate-900">{adjObl.obligation_code} (Out: {formatINR(adjObl.outstanding_amount)})</div>
          </div>
          <div>
            <label className="block font-semibold text-slate-600">Adjustment Type</label>
            <select value={adjType} onChange={(e) => setAdjType(e.target.value as "ADDITIONAL_CHARGE" | "CREDIT_OR_WAIVER")} className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 bg-white">
              <option value="CREDIT_OR_WAIVER">Credit / Waiver (Reduce Open)</option>
              <option value="ADDITIONAL_CHARGE">Additional Charge (Append Line)</option>
            </select>
          </div>
          <div>
            <label className="block font-semibold text-slate-600">Amount (₹) *</label>
            <input type="number" step="0.01" min={0.01} required value={adjAmount} onChange={(e) => setAdjAmount(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 bg-white" />
          </div>
          <div>
            <label className="block font-semibold text-slate-600">Mandatory Reason *</label>
            <input required value={adjReason} onChange={(e) => setAdjReason(e.target.value)} placeholder="Approved credit / rate delta" className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-1.5 bg-white" />
          </div>
          <div className="flex gap-2">
            <button type="submit" className="px-3 py-2 rounded-lg bg-amber-700 text-white font-semibold">Post Adjustment</button>
            <button type="button" onClick={() => setAdjObl(null)} className="px-3 py-2 rounded-lg border border-slate-300 bg-white font-semibold">Cancel</button>
          </div>
        </form>
      )}

      {/* Active Queue Table */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-50 border-b text-xs uppercase text-slate-500">
            <tr>
              <th className="px-4 py-3">Obligation</th>
              <th className="px-4 py-3">Party & Type</th>
              <th className="px-4 py-3">Trip Ref</th>
              <th className="px-4 py-3">Due</th>
              <th className="px-4 py-3">Settled</th>
              <th className="px-4 py-3">Outstanding</th>
              <th className="px-4 py-3">Ageing / Status</th>
              <th className="px-4 py-3"></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {obligations.length === 0 ? (
              <tr><td colSpan={8} className="px-4 py-6 text-center text-sm text-slate-500">No items in this queue.</td></tr>
            ) : obligations.map((o) => (
              <tr key={o.id}>
                <td className="px-4 py-3 font-mono text-xs font-semibold">
                  {o.obligation_code}
                  {o.adjusted_from_obligation_id && <div className="text-[10px] text-amber-700">ADJUSTMENT</div>}
                </td>
                <td className="px-4 py-3">
                  <div className="font-semibold text-slate-900">{o.party_name}</div>
                  <div className="text-xs text-slate-500">{o.obligation_type}</div>
                </td>
                <td className="px-4 py-3 text-xs">
                  {o.trip_id ? <Link href={`/trips/${o.trip_id}`} className="font-mono text-emerald-700 hover:underline">{o.trip_code}</Link> : "—"}
                </td>
                <td className="px-4 py-3">{formatINR(o.amount_due)}</td>
                <td className="px-4 py-3 text-emerald-700">{formatINR(o.amount_settled)}</td>
                <td className="px-4 py-3 font-bold text-rose-700">{formatINR(o.outstanding_amount)}</td>
                <td className="px-4 py-3 text-xs font-semibold">
                  <div>{o.status}</div>
                  <div className="text-[11px] text-slate-500">{o.ageing_days ?? 0}d age</div>
                </td>
                <td className="px-4 py-3 text-right space-x-1">
                  {o.outstanding_amount > 0 && (
                    <button
                      onClick={() => {
                        setSelectedObl(o);
                        setPayAmount(String(o.outstanding_amount));
                      }}
                      className="px-2.5 py-1 rounded bg-slate-900 text-white text-xs font-semibold"
                    >
                      Record Payment
                    </button>
                  )}
                  <button
                    onClick={() => setAdjObl(o)}
                    className="px-2 py-1 rounded border border-slate-300 text-slate-700 text-xs font-semibold"
                  >
                    Adjust
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Multi-Trip / Multi-Obligation Allocation Panel */}
      {allocPayment && (
        <form onSubmit={submitMultiAllocation} className="bg-white border-2 border-sky-400 rounded-xl p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="font-bold text-slate-900 text-sm">
                Allocate {allocPayment.payment_code} ({allocPayment.direction})
              </h3>
              <p className="text-xs text-slate-600">
                Available unallocated: <strong>{formatINR(allocPayment.unallocated_amount)}</strong> · Select 1 or multiple matching-direction trip obligations.
              </p>
            </div>
            <button type="button" onClick={() => setAllocPayment(null)} className="px-3 py-1 rounded border border-slate-300 text-xs font-semibold">
              Close
            </button>
          </div>
          {candidateAllocObls.length === 0 ? (
            <div className="text-xs text-slate-500 py-2">No matching open {allocPayment.direction} obligations available.</div>
          ) : (
            <div className="overflow-x-auto max-h-72">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 text-slate-500 uppercase">
                  <tr>
                    <th className="px-3 py-2">Obligation</th>
                    <th className="px-3 py-2">Trip</th>
                    <th className="px-3 py-2">Party / Type</th>
                    <th className="px-3 py-2">Open Balance</th>
                    <th className="px-3 py-2">Allocate (₹)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {candidateAllocObls.map((o) => (
                    <tr key={o.id}>
                      <td className="px-3 py-2 font-mono font-semibold">{o.obligation_code}</td>
                      <td className="px-3 py-2 font-mono">{o.trip_code || "—"}</td>
                      <td className="px-3 py-2">{o.party_name} · {o.obligation_type}</td>
                      <td className="px-3 py-2 font-semibold">{formatINR(o.outstanding_amount)}</td>
                      <td className="px-3 py-2">
                        <input
                          type="number"
                          step="0.01"
                          min={0}
                          max={o.outstanding_amount}
                          value={allocAmounts[o.id] || ""}
                          onChange={(e) => setAllocAmounts((p) => ({ ...p, [o.id]: e.target.value }))}
                          placeholder="0.00"
                          className="w-28 rounded border border-slate-300 px-2 py-1"
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="flex justify-end gap-2">
            <button type="submit" disabled={candidateAllocObls.length === 0} className="px-4 py-2 rounded-lg bg-sky-600 text-white text-xs font-semibold disabled:opacity-40">
              Confirm Multi-Obligation Allocation
            </button>
          </div>
        </form>
      )}

      {/* Payment Register */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
        <div className="px-4 py-3 border-b border-slate-200 font-semibold text-sm text-slate-900">Payment Register & Multi-Trip Allocations</div>
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-50 border-b text-xs uppercase text-slate-500">
            <tr>
              <th className="px-4 py-3">Payment ID</th>
              <th className="px-4 py-3">Direction & Flow</th>
              <th className="px-4 py-3">Amount</th>
              <th className="px-4 py-3">Unallocated</th>
              <th className="px-4 py-3">Allocations</th>
              <th className="px-4 py-3">Status</th>
              <th className="px-4 py-3">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {payments.map((p) => (
              <tr key={p.id}>
                <td className="px-4 py-3 font-mono text-xs font-semibold">
                  {p.payment_code}
                  <div className="text-[11px] text-slate-500">{p.payment_date} · {p.utr_number || p.payment_mode}</div>
                </td>
                <td className="px-4 py-3 text-xs">
                  <span className={`px-1.5 py-0.5 rounded font-semibold mr-1 ${p.direction === "RECEIVABLE" ? "bg-sky-100 text-sky-800" : "bg-amber-100 text-amber-800"}`}>
                    {p.direction}
                  </span>
                  {p.payer_type} → {p.recipient_type}
                  {p.is_advance && <span className="ml-1 text-[10px] px-1 rounded bg-indigo-100 text-indigo-800 font-semibold">ADVANCE</span>}
                </td>
                <td className="px-4 py-3 font-semibold">{formatINR(p.amount)}</td>
                <td className="px-4 py-3 font-semibold text-amber-700">{formatINR(p.unallocated_amount)}</td>
                <td className="px-4 py-3 text-xs">
                  {(p.allocations || []).length === 0
                    ? "Unallocated"
                    : (p.allocations || []).map((a) => (
                        <div key={a.id} className={a.is_reversed ? "line-through text-slate-400" : "text-slate-700"}>
                          {a.obligation_code}: {formatINR(a.allocated_amount)}
                        </div>
                      ))}
                </td>
                <td className="px-4 py-3 text-xs font-semibold">{p.status}</td>
                <td className="px-4 py-3 flex flex-wrap gap-1.5">
                  {p.status === "PENDING_APPROVAL" && (
                    <button onClick={() => approvePayment(p.id)} className="px-2 py-1 rounded bg-emerald-600 text-white text-xs font-semibold">
                      Approve (Checker)
                    </button>
                  )}
                  {(p.status === "POSTED" || p.status === "PARTIALLY_ALLOCATED") && p.unallocated_amount > 0 && (
                    <button onClick={() => openAllocationModal(p)} className="px-2 py-1 rounded bg-sky-600 text-white text-xs font-semibold">
                      Allocate (Multi-Trip)
                    </button>
                  )}
                  {p.status !== "REVERSED" && p.classification_type !== "REVERSAL" && (
                    <button onClick={() => reversePayment(p.id)} className="px-2 py-1 rounded bg-rose-100 text-rose-800 text-xs font-semibold">
                      Reverse
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
