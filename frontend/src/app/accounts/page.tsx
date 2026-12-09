"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { apiFetch, formatINR } from "@/lib/api";

interface ObligationRow {
  id: string;
  obligation_code: string;
  queue_type: string;
  obligation_type: string;
  direction: string;
  party_type: string;
  party_name: string;
  trip_id: string | null;
  trip_code: string | null;
  amount_due: number;
  amount_settled: number;
  outstanding_amount: number;
  status: string;
}

interface PaymentRow {
  id: string;
  payment_code: string;
  classification_type: string;
  direction: string;
  payer_type: string;
  recipient_type: string;
  amount: number;
  allocated_amount: number;
  unallocated_amount: number;
  payment_date: string;
  payment_mode: string;
  utr_number: string | null;
  status: string;
  is_advance: boolean;
}

interface Bootstrap {
  payment_modes: Array<{ id: string; code: string; name: string }>;
}

const QUEUES = [
  { key: "VENDOR_PAYABLE", label: "1. Vendor Payable" },
  { key: "REIMBURSEMENT", label: "2. Driver / Emp Reimbursement" },
  { key: "CUSTOMER_RECEIVABLE", label: "3. Customer Receivables" },
  { key: "COMPANY_EXPENSE", label: "4. Company Expenses" },
];

export default function AccountsPage() {
  const [activeQueue, setActiveQueue] = useState("VENDOR_PAYABLE");
  const [obligations, setObligations] = useState<ObligationRow[]>([]);
  const [payments, setPayments] = useState<PaymentRow[]>([]);
  const [modes, setModes] = useState<Bootstrap["payment_modes"]>([]);
  const [selectedObl, setSelectedObl] = useState<ObligationRow | null>(null);
  const [payAmount, setPayAmount] = useState("");
  const [modeId, setModeId] = useState("");
  const [utr, setUtr] = useState("");
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  async function loadAll(queueKey = activeQueue) {
    const [obls, pays, ms] = await Promise.all([
      apiFetch<ObligationRow[]>(`/accounts/queues/${queueKey}`),
      apiFetch<PaymentRow[]>("/payments"),
      apiFetch<Bootstrap>("/masters/bootstrap"),
    ]);
    setObligations(obls);
    setPayments(pays);
    setModes(ms.payment_modes);
    if (ms.payment_modes.length && !modeId) setModeId(ms.payment_modes[0].id);
  }

  useEffect(() => {
    loadAll(activeQueue).catch((e) => setErr(e.message));
  }, [activeQueue]);

  async function recordPaymentForObligation(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedObl) return;
    setErr("");
    setMsg("");
    try {
      const isRecv = selectedObl.direction === "RECEIVABLE";
      const pay = await apiFetch<{ id: string; payment_code: string }>("/payments", {
        method: "POST",
        body: JSON.stringify({
          classification_type: isRecv ? "CUSTOMER_COLLECTION" : "VENDOR_SETTLEMENT",
          direction: selectedObl.direction,
          payer_type: isRecv ? selectedObl.party_type : "NINJACART",
          recipient_type: isRecv ? "NINJACART" : selectedObl.party_type,
          linked_trip_id: selectedObl.trip_id,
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

  async function quickAllocate(payment: PaymentRow) {
    const target = obligations.find((o) => o.outstanding_amount > 0);
    if (!target) {
      setErr("No open obligation in current queue tab to allocate against.");
      return;
    }
    const amt = Math.min(payment.unallocated_amount, target.outstanding_amount);
    setErr("");
    setMsg("");
    try {
      await apiFetch(`/payments/${payment.id}/allocations`, {
        method: "POST",
        body: JSON.stringify({
          allocations: [{ obligation_id: target.id, allocated_amount: amt }],
        }),
      });
      setMsg(`Allocated ${formatINR(amt)} from ${payment.payment_code} to ${target.obligation_code}.`);
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Allocation failed");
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

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Accounts & Reconciliation Control</h1>
        <p className="text-sm text-slate-500">4 verified Accounts queues, maker-checker payouts, partial allocations, and non-destructive reversals</p>
      </div>

      {msg && <div className="bg-emerald-50 border border-emerald-200 text-emerald-800 px-4 py-2.5 rounded-lg text-sm">{msg}</div>}
      {err && <div className="bg-rose-50 border border-rose-200 text-rose-700 px-4 py-2.5 rounded-lg text-sm">{err}</div>}

      {/* 4 Work Queues Tabs */}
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
            <div className="text-xs font-semibold text-slate-500">Target Obligation</div>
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
              <th className="px-4 py-3">Status</th>
              <th className="px-4 py-3"></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {obligations.length === 0 ? (
              <tr><td colSpan={8} className="px-4 py-6 text-center text-sm text-slate-500">No items in this queue.</td></tr>
            ) : obligations.map((o) => (
              <tr key={o.id}>
                <td className="px-4 py-3 font-mono text-xs font-semibold">{o.obligation_code}</td>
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
                <td className="px-4 py-3 text-xs font-semibold">{o.status}</td>
                <td className="px-4 py-3 text-right">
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
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Payment Register */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
        <div className="px-4 py-3 border-b border-slate-200 font-semibold text-sm text-slate-900">Payment Register & Allocations</div>
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-50 border-b text-xs uppercase text-slate-500">
            <tr>
              <th className="px-4 py-3">Payment ID</th>
              <th className="px-4 py-3">Direction & Flow</th>
              <th className="px-4 py-3">Amount</th>
              <th className="px-4 py-3">Unallocated</th>
              <th className="px-4 py-3">Mode / UTR</th>
              <th className="px-4 py-3">Status</th>
              <th className="px-4 py-3">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {payments.map((p) => (
              <tr key={p.id}>
                <td className="px-4 py-3 font-mono text-xs font-semibold">
                  {p.payment_code}
                  <div className="text-[11px] text-slate-500">{p.payment_date}</div>
                </td>
                <td className="px-4 py-3 text-xs">{p.payer_type} → {p.recipient_type} ({p.classification_type})</td>
                <td className="px-4 py-3 font-semibold">{formatINR(p.amount)}</td>
                <td className="px-4 py-3 font-semibold text-amber-700">{formatINR(p.unallocated_amount)}</td>
                <td className="px-4 py-3 text-xs">{p.payment_mode} · {p.utr_number || "—"}</td>
                <td className="px-4 py-3 text-xs font-semibold">{p.status}</td>
                <td className="px-4 py-3 flex gap-1.5">
                  {p.status === "PENDING_APPROVAL" && (
                    <button onClick={() => approvePayment(p.id)} className="px-2 py-1 rounded bg-emerald-600 text-white text-xs font-semibold">
                      Approve (Checker)
                    </button>
                  )}
                  {(p.status === "POSTED" || p.status === "PARTIALLY_ALLOCATED") && p.unallocated_amount > 0 && (
                    <button onClick={() => quickAllocate(p)} className="px-2 py-1 rounded bg-sky-600 text-white text-xs font-semibold">
                      Allocate to Queue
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
