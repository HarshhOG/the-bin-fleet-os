"use client";

import { useEffect, useState } from "react";
import { apiFetch, formatINR } from "@/lib/api";
import { BootstrapLiabilityShape, resolveEffectiveLiabilityOptions } from "@/lib/adminHelpers";

interface ExpenseRow {
  id: string;
  expense_code: string;
  trip_code: string | null;
  vehicle_number: string | null;
  category_id: string;
  category_name: string;
  description: string;
  is_estimated: boolean;
  amount: number;
  approved_amount: number | null;
  expense_date: string;
  paid_by_type: string;
  paid_to: string;
  responsible_party: string;
  payable_or_receivable: string;
  verification_status: string;
  settlement_status: string;
  revisions: Array<{ revision_no: number; revision_type: string; amount: number }>;
}

interface Bootstrap extends BootstrapLiabilityShape {
  expense_categories: Array<{ id: string; code: string; name: string }>;
  configurable_options: {
    paid_by_parties: Array<{ code: string; label: string }>;
    responsible_parties: Array<{ code: string; label: string }>;
  };
}

interface TripOpt {
  id: string;
  trip_code: string;
}

interface RevisionDraft {
  amount: string;
  categoryId: string;
  paidBy: string;
  responsibleParty: string;
}

export default function ExpensesPage() {
  const [expenses, setExpenses] = useState<ExpenseRow[]>([]);
  const [trips, setTrips] = useState<TripOpt[]>([]);
  const [masters, setMasters] = useState<Bootstrap | null>(null);
  const [showAdd, setShowAdd] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  // Independent selections: zero hidden default liability or category-to-liability coupling
  const [tripId, setTripId] = useState("");
  const [categoryId, setCategoryId] = useState("");
  const [amount, setAmount] = useState("");
  const [description, setDescription] = useState("");
  const [paidBy, setPaidBy] = useState("");
  const [paidTo, setPaidTo] = useState("");
  const [responsibleParty, setResponsibleParty] = useState("");
  const [isEstimated, setIsEstimated] = useState(false);

  const [revDrafts, setRevDrafts] = useState<Record<string, RevisionDraft>>({});

  async function loadAll() {
    const [ex, tr, ms] = await Promise.all([
      apiFetch<ExpenseRow[]>("/expenses"),
      apiFetch<TripOpt[]>("/trips"),
      apiFetch<Bootstrap>("/masters/bootstrap"),
    ]);
    setExpenses(ex);
    setTrips(tr);
    setMasters(ms);
    if (tr.length && !tripId) setTripId(tr[0].id);

    setRevDrafts((prev) => {
      const next = { ...prev };
      for (const row of ex) {
        if (!next[row.id]) {
          next[row.id] = {
            amount: "",
            categoryId: row.category_id,
            paidBy: row.paid_by_type,
            responsibleParty: row.responsible_party,
          };
        }
      }
      return next;
    });
  }

  useEffect(() => {
    loadAll().catch((e) => setErr(e.message));
  }, []);

  const liabilityOptions = resolveEffectiveLiabilityOptions(masters);

  async function submitExpense(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    if (!categoryId || !responsibleParty || !paidBy) {
      setErr("Select Expense Category, Financially Responsible Party, and Actual Payer independently.");
      return;
    }
    try {
      const res = await apiFetch<{ expense_code: string }>("/expenses", {
        method: "POST",
        body: JSON.stringify({
          trip_id: tripId || null,
          category_id: categoryId,
          description,
          is_estimated: isEstimated,
          amount: Number(amount),
          expense_date: new Date().toISOString().slice(0, 10),
          incurred_by_type: paidBy,
          paid_by_type: paidBy,
          paid_to: paidTo,
          responsible_party: responsibleParty,
          receipt_url: "s3://bin-docs/receipts/uploaded-bill.jpg",
        }),
      });
      setMsg(`Expense ${res.expense_code} recorded.`);
      setShowAdd(false);
      setAmount("");
      setDescription("");
      setPaidTo("");
      setCategoryId("");
      setPaidBy("");
      setResponsibleParty("");
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to submit expense");
    }
  }

  async function addActualRevision(expId: string) {
    const draft = revDrafts[expId];
    const val = Number(draft?.amount || 0);
    if (val <= 0) {
      setErr("Enter an actual revision amount greater than 0.");
      return;
    }
    setErr("");
    setMsg("");
    try {
      await apiFetch(`/expenses/${expId}/revisions`, {
        method: "POST",
        body: JSON.stringify({
          revision_type: "ACTUAL",
          amount: val,
          category_id: draft.categoryId || undefined,
          paid_by_type: draft.paidBy || undefined,
          responsible_party: draft.responsibleParty || undefined,
          notes: "Actual post-trip revision & reconciliation update",
        }),
      });
      setMsg("Actual revision recorded while preserving original estimate.");
      setRevDrafts((prev) => ({
        ...prev,
        [expId]: { ...prev[expId], amount: "" },
      }));
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Revision failed");
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Trip Expenses & Revisions</h1>
          <p className="text-sm text-slate-500">
            Select Expense Category, Financially Responsible Party, and Actual Payer independently at entry & reconciliation.
          </p>
        </div>
        <button onClick={() => setShowAdd(!showAdd)} className="px-4 py-2 rounded-lg bg-[#FF5728] text-white text-xs font-semibold">
          + Record Expense
        </button>
      </div>

      {msg && <div className="bg-emerald-50 border border-emerald-200 text-emerald-800 px-4 py-2.5 rounded-lg text-sm">{msg}</div>}
      {err && <div className="bg-rose-50 border border-rose-200 text-rose-700 px-4 py-2.5 rounded-lg text-sm">{err}</div>}

      {showAdd && (
        <form onSubmit={submitExpense} className="bg-white border border-slate-200 rounded-xl p-5 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 items-end">
          <div>
            <label className="block text-xs font-semibold text-slate-600">Trip</label>
            <select value={tripId} onChange={(e) => setTripId(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm">
              {trips.map((t) => <option key={t.id} value={t.id}>{t.trip_code}</option>)}
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Expense Category *</label>
            <select required value={categoryId} onChange={(e) => setCategoryId(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm">
              <option value="">-- Select Category --</option>
              {masters?.expense_categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Financially Responsible / Liability *</label>
            <select required value={responsibleParty} onChange={(e) => setResponsibleParty(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm">
              <option value="">-- Select Liability Party --</option>
              {liabilityOptions.map((p) => (
                <option key={p.code} value={p.code}>{p.label}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Actual Payer (Paid By) *</label>
            <select required value={paidBy} onChange={(e) => setPaidBy(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm">
              <option value="">-- Select Actual Payer --</option>
              {(masters?.configurable_options.paid_by_parties || []).map((p) => (
                <option key={p.code} value={p.code}>{p.label}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Amount (₹) *</label>
            <input type="number" step="0.01" required value={amount} onChange={(e) => setAmount(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Paid To *</label>
            <input required value={paidTo} onChange={(e) => setPaidTo(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Description *</label>
            <input required value={description} onChange={(e) => setDescription(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
          </div>
          <div className="flex items-center justify-between gap-2">
            <label className="flex items-center gap-1.5 text-xs font-semibold text-slate-700">
              <input type="checkbox" checked={isEstimated} onChange={(e) => setIsEstimated(e.target.checked)} />
              Estimated
            </label>
            <button type="submit" className="px-4 py-2 rounded-lg bg-slate-900 text-white text-xs font-semibold">Submit</button>
          </div>
        </form>
      )}

      {/* Desktop Table */}
      <div className="hidden md:block bg-white border border-slate-200 rounded-xl overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50 border-b text-slate-500 uppercase">
            <tr>
              <th className="px-4 py-3">Expense ID</th>
              <th className="px-4 py-3">Trip / Category</th>
              <th className="px-4 py-3">Original & Revisions</th>
              <th className="px-4 py-3">Actual Payer → Liable Party</th>
              <th className="px-4 py-3">Status</th>
              <th className="px-4 py-3">Actual Revision & Reclassification</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {expenses.map((ex) => {
              const draft = revDrafts[ex.id] || {
                amount: "",
                categoryId: ex.category_id,
                paidBy: ex.paid_by_type,
                responsibleParty: ex.responsible_party,
              };
              return (
                <tr key={ex.id}>
                  <td className="px-4 py-3 font-mono font-bold text-slate-900">
                    {ex.expense_code}
                    <div className="font-sans font-normal text-slate-500">{ex.expense_date} {ex.is_estimated ? "· EST" : ""}</div>
                  </td>
                  <td className="px-4 py-3">
                    <div className="font-semibold text-slate-900">{ex.trip_code || "Non-Trip"} · {ex.category_name}</div>
                    <div className="text-slate-500">{ex.description}</div>
                  </td>
                  <td className="px-4 py-3 font-bold text-slate-900">
                    {formatINR(ex.amount)}
                    {ex.revisions.length > 1 && (
                      <div className="text-[11px] font-normal text-indigo-700">
                        Rev {ex.revisions[ex.revisions.length - 1].revision_no}: {formatINR(ex.revisions[ex.revisions.length - 1].amount)}
                      </div>
                    )}
                  </td>
                  <td className="px-4 py-3">{ex.paid_by_type} → {ex.responsible_party}</td>
                  <td className="px-4 py-3">{ex.verification_status}</td>
                  <td className="px-4 py-3">
                    <div className="flex flex-wrap gap-1.5 items-center">
                      <select
                        value={draft.categoryId}
                        onChange={(e) =>
                          setRevDrafts((p) => ({ ...p, [ex.id]: { ...draft, categoryId: e.target.value } }))
                        }
                        className="rounded border border-slate-300 px-1.5 py-1 text-[11px]"
                        aria-label="Revision category"
                      >
                        {masters?.expense_categories.map((c) => (
                          <option key={c.id} value={c.id}>{c.name}</option>
                        ))}
                      </select>
                      <select
                        value={draft.responsibleParty}
                        onChange={(e) =>
                          setRevDrafts((p) => ({ ...p, [ex.id]: { ...draft, responsibleParty: e.target.value } }))
                        }
                        className="rounded border border-slate-300 px-1.5 py-1 text-[11px]"
                        aria-label="Revision liability party"
                      >
                        {liabilityOptions.map((lp) => (
                          <option key={lp.code} value={lp.code}>{lp.label}</option>
                        ))}
                      </select>
                      <select
                        value={draft.paidBy}
                        onChange={(e) =>
                          setRevDrafts((p) => ({ ...p, [ex.id]: { ...draft, paidBy: e.target.value } }))
                        }
                        className="rounded border border-slate-300 px-1.5 py-1 text-[11px]"
                        aria-label="Revision actual payer"
                      >
                        {(masters?.configurable_options.paid_by_parties || []).map((pb) => (
                          <option key={pb.code} value={pb.code}>{pb.label}</option>
                        ))}
                      </select>
                      <input
                        type="number"
                        placeholder="Actual ₹"
                        value={draft.amount}
                        onChange={(e) =>
                          setRevDrafts((p) => ({ ...p, [ex.id]: { ...draft, amount: e.target.value } }))
                        }
                        className="w-20 rounded border border-slate-300 px-2 py-1 text-xs"
                      />
                      <button onClick={() => addActualRevision(ex.id)} className="px-2 py-1 rounded bg-slate-900 text-white text-[11px]">
                        Revise
                      </button>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {/* Mobile Cards */}
      <div className="md:hidden space-y-3">
        {expenses.map((ex) => (
          <div key={ex.id} className="bg-white border border-slate-200 rounded-xl p-4 space-y-1.5">
            <div className="flex justify-between">
              <span className="font-mono text-xs font-bold">{ex.expense_code}</span>
              <span className="text-xs font-bold">{formatINR(ex.amount)}</span>
            </div>
            <div className="text-sm font-semibold">{ex.category_name} · {ex.trip_code || "Non-Trip"}</div>
            <div className="text-xs text-slate-500">{ex.paid_by_type} → {ex.responsible_party} · {ex.verification_status}</div>
          </div>
        ))}
      </div>
    </div>
  );
}
