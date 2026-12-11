"use client";

import { useEffect, useState } from "react";
import { CheckCircle2, ShieldCheck } from "lucide-react";
import { apiFetch, formatINR } from "@/lib/api";
import { BootstrapLiabilityShape, resolveEffectiveLiabilityOptions } from "@/lib/adminHelpers";

interface QueueTrip {
  trip_id: string;
  trip_code: string;
  booking_date: string;
  vehicle_number: string;
  vendor_name: string;
  origin_location: string;
  destination_location: string;
  verification_status: string;
  completed_checks: number;
  total_checks: number;
  pending_expense_count: number;
}

interface ChecklistPayload {
  trip_id: string;
  trip_code: string;
  completed_checks: number;
  total_checks: number;
  items: Array<{ id: string; check_code: string; check_label: string; status: string }>;
  expenses: Array<{
    id: string;
    expense_code: string;
    category_id: string;
    category_name: string;
    description: string;
    amount: number;
    paid_by_type: string;
    paid_to: string;
    responsible_party: string;
    verification_status: string;
  }>;
}

interface Bootstrap extends BootstrapLiabilityShape {
  expense_categories: Array<{ id: string; code: string; name: string }>;
  configurable_options: {
    paid_by_parties: Array<{ code: string; label: string }>;
    responsible_parties: Array<{ code: string; label: string }>;
  };
}

interface ExpenseVerifyOverrides {
  category_id: string;
  responsible_party: string;
  paid_by_type: string;
}

export default function CentralOpsPage() {
  const [queue, setQueue] = useState<QueueTrip[]>([]);
  const [masters, setMasters] = useState<Bootstrap | null>(null);
  const [selectedTripId, setSelectedTripId] = useState<string>("");
  const [checklist, setChecklist] = useState<ChecklistPayload | null>(null);
  const [overrides, setOverrides] = useState<Record<string, ExpenseVerifyOverrides>>({});
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  async function loadQueue() {
    const [q, ms] = await Promise.all([
      apiFetch<QueueTrip[]>("/central-ops/queue"),
      apiFetch<Bootstrap>("/masters/bootstrap"),
    ]);
    setQueue(q);
    setMasters(ms);
    if (q.length && !selectedTripId) {
      setSelectedTripId(q[0].trip_id);
    }
  }

  async function loadChecklist(tripId: string) {
    if (!tripId) return;
    const cl = await apiFetch<ChecklistPayload>(`/central-ops/trips/${tripId}/checklist`);
    setChecklist(cl);
    const nextOverrides: Record<string, ExpenseVerifyOverrides> = {};
    for (const ex of cl.expenses) {
      nextOverrides[ex.id] = {
        category_id: ex.category_id,
        responsible_party: ex.responsible_party,
        paid_by_type: ex.paid_by_type,
      };
    }
    setOverrides(nextOverrides);
  }

  useEffect(() => {
    loadQueue().catch((e) => setErr(e.message));
  }, []);

  useEffect(() => {
    if (selectedTripId) {
      loadChecklist(selectedTripId).catch((e) => setErr(e.message));
    }
  }, [selectedTripId]);

  const liabilityOptions = resolveEffectiveLiabilityOptions(masters);

  async function toggleCheck(checkCode: string, status: string) {
    setErr("");
    try {
      await apiFetch(`/central-ops/trips/${selectedTripId}/checklist/${checkCode}`, {
        method: "PUT",
        body: JSON.stringify({ status }),
      });
      await loadChecklist(selectedTripId);
      await loadQueue();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to update check");
    }
  }

  async function verifyExpense(expenseId: string, decision: string) {
    setErr("");
    setMsg("");
    const ov = overrides[expenseId];
    try {
      const res = await apiFetch<{ obligation_code: string | null }>(`/central-ops/expenses/${expenseId}/verify`, {
        method: "POST",
        body: JSON.stringify({
          decision,
          category_id: ov?.category_id || undefined,
          responsible_party: ov?.responsible_party || undefined,
          paid_by_type: ov?.paid_by_type || undefined,
        }),
      });
      setMsg(
        decision === "APPROVED"
          ? `Expense approved${res.obligation_code ? ` → Queued in Accounts (${res.obligation_code})` : ""}.`
          : `Expense marked ${decision}.`
      );
      await loadChecklist(selectedTripId);
      await loadQueue();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Verification failed");
    }
  }

  async function finalizeTrip(outcome: string) {
    setErr("");
    setMsg("");
    try {
      await apiFetch(`/central-ops/trips/${selectedTripId}/finalize-verification`, {
        method: "POST",
        body: JSON.stringify({ outcome }),
      });
      setMsg(`Trip verification finalized as ${outcome}.`);
      await loadQueue();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Cannot finalize verification");
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2">
          <ShieldCheck className="w-6 h-6 text-emerald-600" />
          Central Ops Control Room
        </h1>
        <p className="text-sm text-slate-500">
          11-point trip audit & independent Category, Liability Party, and Actual Payer expense approval before Accounts queues
        </p>
      </div>

      {msg && <div className="bg-emerald-50 border border-emerald-200 text-emerald-800 px-4 py-2.5 rounded-lg text-sm">{msg}</div>}
      {err && <div className="bg-rose-50 border border-rose-200 text-rose-700 px-4 py-2.5 rounded-lg text-sm">{err}</div>}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="bg-white border border-slate-200 rounded-xl p-4 space-y-2">
          <h2 className="font-semibold text-slate-900 text-sm mb-2">Verification Queue ({queue.length})</h2>
          {queue.length === 0 ? (
            <div className="text-sm text-slate-500 py-4">All submitted trips are verified.</div>
          ) : (
            queue.map((q) => (
              <button
                key={q.trip_id}
                onClick={() => setSelectedTripId(q.trip_id)}
                className={`w-full text-left p-3 rounded-lg border transition ${
                  selectedTripId === q.trip_id ? "border-emerald-600 bg-emerald-50/40" : "border-slate-200 hover:bg-slate-50"
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs font-bold text-slate-900">{q.trip_code}</span>
                  <span className="text-[11px] font-semibold text-amber-700">{q.completed_checks}/{q.total_checks}</span>
                </div>
                <div className="text-xs text-slate-700 mt-1">{q.vehicle_number} · {q.vendor_name}</div>
                <div className="text-[11px] text-slate-500">{q.pending_expense_count} pending expense(s)</div>
              </button>
            ))
          )}
        </div>

        {checklist && (
          <div className="lg:col-span-2 space-y-6">
            <div className="bg-white border border-slate-200 rounded-xl p-5">
              <div className="flex items-center justify-between mb-4">
                <div>
                  <h2 className="font-semibold text-slate-900">11-Point Verification Checklist ({checklist.trip_code})</h2>
                  <div className="text-xs text-slate-500">
                    {checklist.completed_checks} of {checklist.total_checks} checks completed ({Math.round((checklist.completed_checks / checklist.total_checks) * 100)}%)
                  </div>
                </div>
                <div className="flex gap-2">
                  <button
                    onClick={() => finalizeTrip("PARTIALLY_APPROVED")}
                    className="px-3 py-1.5 rounded-lg border border-amber-400 text-amber-800 text-xs font-semibold hover:bg-amber-50"
                  >
                    Partial Approve
                  </button>
                  <button
                    onClick={() => finalizeTrip("APPROVED")}
                    className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-semibold hover:bg-emerald-700"
                  >
                    Approve Trip
                  </button>
                </div>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                {checklist.items.map((it) => (
                  <div key={it.id} className="flex items-center justify-between p-2.5 rounded-lg bg-slate-50 text-xs">
                    <span className="font-medium text-slate-800 flex items-center gap-1.5">
                      <CheckCircle2 className={`w-4 h-4 ${it.status === "PASSED" ? "text-emerald-600" : "text-slate-300"}`} />
                      {it.check_label}
                    </span>
                    <button
                      onClick={() => toggleCheck(it.check_code, it.status === "PASSED" ? "PENDING" : "PASSED")}
                      className={`px-2 py-0.5 rounded font-semibold ${
                        it.status === "PASSED" ? "bg-emerald-100 text-emerald-800" : "bg-white border border-slate-300 text-slate-600"
                      }`}
                    >
                      {it.status === "PASSED" ? "Passed" : "Mark Pass"}
                    </button>
                  </div>
                ))}
              </div>
            </div>

            <div className="bg-white border border-slate-200 rounded-xl p-5">
              <h2 className="font-semibold text-slate-900 mb-3">Line-Item Expense Verification & Reconciliation</h2>
              <div className="space-y-3">
                {checklist.expenses.map((ex) => {
                  const ov = overrides[ex.id] || {
                    category_id: ex.category_id,
                    responsible_party: ex.responsible_party,
                    paid_by_type: ex.paid_by_type,
                  };
                  return (
                    <div key={ex.id} className="p-3.5 rounded-lg border border-slate-200 space-y-2.5">
                      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                        <div>
                          <div className="font-semibold text-sm text-slate-900">
                            {ex.expense_code} · {formatINR(ex.amount)} — {ex.description}
                          </div>
                          <div className="text-xs text-slate-500">
                            Category: <strong>{ex.category_name || "—"}</strong> · Paid by <strong>{ex.paid_by_type}</strong> to {ex.paid_to} · Liability: <strong>{ex.responsible_party}</strong>
                          </div>
                        </div>
                        <span className="text-xs font-semibold">{ex.verification_status}</span>
                      </div>

                      {ex.verification_status !== "APPROVED" && (
                        <div className="flex flex-wrap items-end justify-between gap-2 pt-2 border-t border-slate-100">
                          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 flex-1 min-w-[260px]">
                            <div>
                              <label className="block text-[10px] font-semibold text-slate-500 uppercase">Category</label>
                              <select
                                value={ov.category_id}
                                onChange={(e) =>
                                  setOverrides((p) => ({ ...p, [ex.id]: { ...ov, category_id: e.target.value } }))
                                }
                                className="mt-0.5 w-full rounded border border-slate-300 px-2 py-1 text-xs"
                              >
                                {masters?.expense_categories.map((c) => (
                                  <option key={c.id} value={c.id}>{c.name}</option>
                                ))}
                              </select>
                            </div>
                            <div>
                              <label className="block text-[10px] font-semibold text-slate-500 uppercase">Liability Party</label>
                              <select
                                value={ov.responsible_party}
                                onChange={(e) =>
                                  setOverrides((p) => ({ ...p, [ex.id]: { ...ov, responsible_party: e.target.value } }))
                                }
                                className="mt-0.5 w-full rounded border border-slate-300 px-2 py-1 text-xs"
                              >
                                {liabilityOptions.map((lp) => (
                                  <option key={lp.code} value={lp.code}>{lp.label}</option>
                                ))}
                              </select>
                            </div>
                            <div>
                              <label className="block text-[10px] font-semibold text-slate-500 uppercase">Actual Payer</label>
                              <select
                                value={ov.paid_by_type}
                                onChange={(e) =>
                                  setOverrides((p) => ({ ...p, [ex.id]: { ...ov, paid_by_type: e.target.value } }))
                                }
                                className="mt-0.5 w-full rounded border border-slate-300 px-2 py-1 text-xs"
                              >
                                {(masters?.configurable_options.paid_by_parties || []).map((pb) => (
                                  <option key={pb.code} value={pb.code}>{pb.label}</option>
                                ))}
                              </select>
                            </div>
                          </div>
                          <div className="flex items-center gap-1.5">
                            <button
                              onClick={() => verifyExpense(ex.id, "APPROVED")}
                              className="px-2.5 py-1.5 rounded bg-emerald-600 text-white text-xs font-semibold hover:bg-emerald-700"
                            >
                              Approve
                            </button>
                            <button
                              onClick={() => verifyExpense(ex.id, "CORRECTION_REQUIRED")}
                              className="px-2.5 py-1.5 rounded bg-amber-100 text-amber-800 text-xs font-semibold"
                            >
                              Return
                            </button>
                            <button
                              onClick={() => verifyExpense(ex.id, "REJECTED")}
                              className="px-2.5 py-1.5 rounded bg-rose-100 text-rose-800 text-xs font-semibold"
                            >
                              Reject
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
