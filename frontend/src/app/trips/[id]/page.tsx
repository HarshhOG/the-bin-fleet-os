"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { CheckCircle2, Clock, Lock, MapPin, XCircle } from "lucide-react";
import { apiFetch, formatINR } from "@/lib/api";
import { BootstrapLiabilityShape, resolveEffectiveLiabilityOptions } from "@/lib/adminHelpers";

interface TripDetail {
  trip: {
    id: string;
    trip_code: string;
    trip_type: string;
    booking_date: string;
    origin_location: string;
    destination_location: string;
    expected_distance_km: number | null;
    starting_km: number | null;
    ending_km: number | null;
    total_km: number | null;
    payment_terms: string;
    collection_owner_party: string;
    expected_revenue_amt: number;
    expected_arrival_at: string | null;
    last_known_location: string | null;
    current_lifecycle_step: number;
    operational_status: string;
    verification_status: string;
    financial_status: string;
    pod_received: boolean;
    pod_verified: boolean;
  };
  truck: { id: string; vehicle_number: string; vehicle_type: string } | null;
  vendor: { id: string; business_name: string } | null;
  team: { id: string; name: string } | null;
  lifecycle_steps: Array<{ step: number; code: string; label: string }>;
  milestones: Array<{
    id: string;
    milestone_step: number;
    milestone_code: string;
    occurred_at: string;
    employee_name: string;
    odometer_km: number | null;
    location_text: string | null;
  }>;
  sla_breaches: Array<{
    id: string;
    breach_code: string;
    breach_type: string;
    hours_delayed: number;
    status: string;
  }>;
  expenses: Array<{
    id: string;
    expense_code: string;
    category_id: string;
    description: string;
    is_estimated: boolean;
    amount: number;
    paid_by_type: string;
    responsible_party: string;
    verification_status: string;
  }>;
  closure_eligibility: {
    eligible_for_closure: boolean;
    gates: Array<{ code: string; passed: boolean; detail: string }>;
  };
}

interface ReconReport {
  id: string;
  reconciliation_code: string;
  estimated_expense_total: number;
  actual_expense_total: number;
  difference_amt: number;
  difference_pct: number;
  vendor_payable_amt: number;
  company_payable_amt: number;
  employee_reimbursement_amt: number;
  verification_status: string;
  lines?: Array<{
    expense_id: string;
    expense_code: string;
    category_name: string;
    paid_by: string;
    responsible_party: string;
    actual: number;
  }>;
}

interface Bootstrap extends BootstrapLiabilityShape {
  expense_categories: Array<{ id: string; code: string; name: string }>;
  configurable_options: {
    paid_by_parties: Array<{ code: string; label: string }>;
    responsible_parties: Array<{ code: string; label: string }>;
  };
}

export default function TripDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [data, setData] = useState<TripDetail | null>(null);
  const [recons, setRecons] = useState<ReconReport[]>([]);
  const [masters, setMasters] = useState<Bootstrap | null>(null);
  const [expenseOverrides, setExpenseOverrides] = useState<
    Record<string, { category_id: string; responsible_party: string; paid_by_type: string }>
  >({});
  const [endKm, setEndKm] = useState("");
  const [locText, setLocText] = useState("");
  const [locOdo, setLocOdo] = useState("");
  const [podRef, setPodRef] = useState("");
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  async function load() {
    const [res, rc, ms] = await Promise.all([
      apiFetch<TripDetail>(`/trips/${id}`),
      apiFetch<ReconReport[]>(`/trips/${id}/reconciliation`).catch(() => []),
      apiFetch<Bootstrap>("/masters/bootstrap").catch(() => null),
    ]);
    setData(res);
    setRecons(rc);
    if (ms) setMasters(ms);
    const nextOv: Record<string, { category_id: string; responsible_party: string; paid_by_type: string }> = {};
    for (const ex of res.expenses) {
      nextOv[ex.id] = {
        category_id: ex.category_id,
        responsible_party: ex.responsible_party,
        paid_by_type: ex.paid_by_type,
      };
    }
    setExpenseOverrides(nextOv);
    if (res.trip.ending_km) setEndKm(String(res.trip.ending_km));
  }

  useEffect(() => {
    load().catch((e) => setErr(e.message));
  }, [id]);

  const liabilityOptions = resolveEffectiveLiabilityOptions(masters);

  async function recordMilestone(code: string) {
    setErr("");
    setMsg("");
    try {
      await apiFetch(`/trips/${id}/milestones`, {
        method: "POST",
        body: JSON.stringify({
          milestone_code: code,
          odometer_km: endKm ? Number(endKm) : undefined,
          location_text: locText || undefined,
        }),
      });
      setMsg(`Milestone ${code} recorded & SLA evaluated.`);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to record milestone");
    }
  }

  async function updateLocation(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    try {
      await apiFetch(`/trips/${id}/location-update`, {
        method: "POST",
        body: JSON.stringify({
          location_text: locText,
          odometer_km: locOdo ? Number(locOdo) : undefined,
          location_source: "MANUAL",
        }),
      });
      setLocText("");
      setLocOdo("");
      setMsg("Location & ETA updated.");
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Location update failed");
    }
  }

  async function runReconciliation() {
    setErr("");
    setMsg("");
    try {
      const ovList = (data?.expenses || [])
        .filter((ex) => ex.verification_status !== "APPROVED" && ex.verification_status !== "REJECTED")
        .map((ex) => ({
          expense_id: ex.id,
          category_id: expenseOverrides[ex.id]?.category_id,
          responsible_party: expenseOverrides[ex.id]?.responsible_party,
          paid_by_type: expenseOverrides[ex.id]?.paid_by_type,
        }));
      const r = await apiFetch<ReconReport>(`/trips/${id}/reconciliation`, {
        method: "POST",
        body: JSON.stringify({
          final_odometer_km: endKm ? Number(endKm) : undefined,
          expense_overrides: ovList,
        }),
      });
      setMsg(`Reconciliation ${r.reconciliation_code} generated.`);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Reconciliation failed");
    }
  }

  async function uploadPod(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    await apiFetch(`/trips/${id}/documents`, {
      method: "POST",
      body: JSON.stringify({
        document_type: "POD",
        document_number: podRef || "POD-MANUAL",
        file_url: `s3://bin-docs/pod/${podRef || "pod"}.pdf`,
      }),
    });
    setPodRef("");
    setMsg("POD uploaded.");
    await load();
  }

  async function closeFinancially() {
    setErr("");
    try {
      await apiFetch(`/trips/${id}/financial-close`, { method: "POST" });
      setMsg("Trip financially closed!");
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Cannot close trip");
    }
  }

  if (!data) return <div className="text-sm text-slate-500">{err || "Loading trip..."}</div>;
  const { trip } = data;
  const completedCodes = new Set(data.milestones.map((m) => m.milestone_code));
  const editableExpenses = data.expenses.filter(
    (ex) => ex.verification_status !== "APPROVED" && ex.verification_status !== "REJECTED",
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <Link href="/trips" className="text-xs font-semibold text-slate-500 hover:text-slate-800">← Back to Trip Register</Link>
          <h1 className="text-2xl font-bold text-slate-900 mt-1">{trip.trip_code}</h1>
          <p className="text-sm text-slate-500">
            {trip.origin_location} → {trip.destination_location} · {data.truck?.vehicle_number} · {data.team?.name || "No Team"}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <span className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-sky-100 text-sky-800">Step {trip.current_lifecycle_step}/13 · {trip.operational_status}</span>
          <span className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-amber-100 text-amber-800">{trip.verification_status}</span>
          <span className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${trip.financial_status === "CLOSED" ? "bg-emerald-100 text-emerald-800" : "bg-rose-100 text-rose-800"}`}>
            {trip.financial_status}
          </span>
        </div>
      </div>

      {msg && <div className="bg-emerald-50 border border-emerald-200 text-emerald-800 px-4 py-2.5 rounded-lg text-sm">{msg}</div>}
      {err && <div className="bg-rose-50 border border-rose-200 text-rose-700 px-4 py-2.5 rounded-lg text-sm">{err}</div>}

      <div className="bg-white border border-slate-200 rounded-xl p-4 flex flex-wrap gap-4 items-center justify-between">
        <div className="flex items-center gap-2 text-xs text-slate-700">
          <Clock className="w-4 h-4 text-[#FF5728]" />
          <span>ETA: <strong>{trip.expected_arrival_at ? new Date(trip.expected_arrival_at).toLocaleString() : "—"}</strong></span>
          <span>· Last Location: <strong>{trip.last_known_location || "—"}</strong></span>
        </div>
        {data.sla_breaches.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {data.sla_breaches.map((b) => (
              <span key={b.id} className="px-2 py-0.5 rounded bg-rose-100 text-rose-800 text-[11px] font-bold">
                {b.breach_type} (+{b.hours_delayed}h)
              </span>
            ))}
          </div>
        )}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="font-semibold text-slate-900">13-Step Structured Lifecycle</h2>
            <input
              type="number"
              placeholder="Odometer KM"
              value={endKm}
              onChange={(e) => setEndKm(e.target.value)}
              className="w-32 rounded-lg border border-slate-300 px-2.5 py-1 text-xs"
            />
          </div>
          <div className="space-y-1.5 max-h-80 overflow-y-auto pr-1">
            {data.lifecycle_steps.map((st) => {
              const done = completedCodes.has(st.code);
              return (
                <div key={st.code} className="flex items-center justify-between p-2 rounded-lg bg-slate-50 text-xs">
                  <div className="flex items-center gap-2">
                    {done ? <CheckCircle2 className="w-4 h-4 text-emerald-600" /> : <span className="w-4 h-4 rounded-full border border-slate-300 inline-block text-center text-[10px]">{st.step}</span>}
                    <span className={done ? "font-semibold text-slate-900" : "text-slate-600"}>{st.step}. {st.label}</span>
                  </div>
                  {!done && (
                    <button onClick={() => recordMilestone(st.code)} className="px-2.5 py-1 rounded bg-slate-900 text-white text-[11px] font-semibold">
                      Record
                    </button>
                  )}
                </div>
              );
            })}
          </div>

          <form onSubmit={updateLocation} className="pt-3 border-t border-slate-100 flex flex-wrap gap-2">
            <input required value={locText} onChange={(e) => setLocText(e.target.value)} placeholder="Manual checkpoint (e.g. Tumakuru Toll)" className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs" />
            <input type="number" value={locOdo} onChange={(e) => setLocOdo(e.target.value)} placeholder="Odo KM" className="w-24 rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
            <button type="submit" className="px-3 py-1.5 rounded-lg bg-indigo-600 text-white text-xs font-semibold flex items-center gap-1">
              <MapPin className="w-3.5 h-3.5" /> Update Loc
            </button>
          </form>

          <form onSubmit={uploadPod} className="pt-2 flex gap-2">
            <input value={podRef} onChange={(e) => setPodRef(e.target.value)} placeholder="POD Reference" className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs" />
            <button type="submit" className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-semibold">Upload POD</button>
          </form>
        </div>

        <div className="space-y-4">
          <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="font-semibold text-slate-900">Estimated vs Actual Reconciliation</h2>
              <button onClick={runReconciliation} className="px-3 py-1.5 rounded-lg bg-[#FF5728] text-white text-xs font-semibold">
                Generate Reconciliation
              </button>
            </div>

            {editableExpenses.length > 0 && (
              <div className="space-y-2 border border-slate-200 rounded-lg p-3 bg-slate-50/70">
                <div className="text-[11px] font-semibold text-slate-700">
                  Independent Expense Classification & Liability Review (Unapproved Lines)
                </div>
                {editableExpenses.map((ex) => {
                  const ov = expenseOverrides[ex.id] || {
                    category_id: ex.category_id,
                    responsible_party: ex.responsible_party,
                    paid_by_type: ex.paid_by_type,
                  };
                  return (
                    <div key={ex.id} className="p-2 rounded bg-white border border-slate-200 space-y-1.5">
                      <div className="text-xs font-semibold text-slate-800">
                        {ex.expense_code} · {formatINR(ex.amount)} — {ex.description}
                      </div>
                      <div className="grid grid-cols-1 sm:grid-cols-3 gap-1.5">
                        <select
                          value={ov.category_id}
                          onChange={(e) =>
                            setExpenseOverrides((p) => ({ ...p, [ex.id]: { ...ov, category_id: e.target.value } }))
                          }
                          className="rounded border border-slate-300 px-2 py-1 text-[11px]"
                        >
                          {masters?.expense_categories.map((c) => (
                            <option key={c.id} value={c.id}>{c.name}</option>
                          ))}
                        </select>
                        <select
                          value={ov.responsible_party}
                          onChange={(e) =>
                            setExpenseOverrides((p) => ({ ...p, [ex.id]: { ...ov, responsible_party: e.target.value } }))
                          }
                          className="rounded border border-slate-300 px-2 py-1 text-[11px]"
                        >
                          {liabilityOptions.map((lp) => (
                            <option key={lp.code} value={lp.code}>{lp.label}</option>
                          ))}
                        </select>
                        <select
                          value={ov.paid_by_type}
                          onChange={(e) =>
                            setExpenseOverrides((p) => ({ ...p, [ex.id]: { ...ov, paid_by_type: e.target.value } }))
                          }
                          className="rounded border border-slate-300 px-2 py-1 text-[11px]"
                        >
                          {(masters?.configurable_options.paid_by_parties || []).map((pb) => (
                            <option key={pb.code} value={pb.code}>{pb.label}</option>
                          ))}
                        </select>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {recons.length === 0 ? (
              <div className="text-xs text-slate-500">Click Generate Reconciliation to compare estimated vs actual trip expenses.</div>
            ) : (
              recons.map((r) => (
                <div key={r.id} className="p-3 rounded-lg bg-slate-50 text-xs space-y-1.5">
                  <div className="flex justify-between font-bold">
                    <span>{r.reconciliation_code}</span>
                    <span>{r.verification_status}</span>
                  </div>
                  <div className="grid grid-cols-3 gap-2 pt-1">
                    <div>Est: <strong>{formatINR(r.estimated_expense_total)}</strong></div>
                    <div>Act: <strong>{formatINR(r.actual_expense_total)}</strong></div>
                    <div>Diff: <strong>{formatINR(r.difference_amt)} ({r.difference_pct}%)</strong></div>
                  </div>
                  <div className="text-slate-600">
                    Vendor Payable: {formatINR(r.vendor_payable_amt)} · Company: {formatINR(r.company_payable_amt)} · Reimburse: {formatINR(r.employee_reimbursement_amt)}
                  </div>
                  {r.lines && r.lines.length > 0 && (
                    <div className="pt-1 space-y-1 text-[11px] text-slate-600 border-t border-slate-200">
                      {r.lines.map((ln) => (
                        <div key={ln.expense_id} className="flex justify-between">
                          <span>{ln.expense_code} · {ln.category_name}</span>
                          <span>{ln.paid_by} → {ln.responsible_party} · {formatINR(ln.actual)}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ))
            )}
          </div>

          <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-2">
            <div className="flex items-center justify-between">
              <h2 className="font-semibold text-slate-900 flex items-center gap-2"><Lock className="w-4 h-4" /> 7-Gate Financial Closure</h2>
              {trip.financial_status !== "CLOSED" && (
                <button
                  onClick={closeFinancially}
                  disabled={!data.closure_eligibility.eligible_for_closure}
                  className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-semibold disabled:opacity-40"
                >
                  Close Financially
                </button>
              )}
            </div>
            {data.closure_eligibility.gates.map((g) => (
              <div key={g.code} className="flex items-center justify-between text-xs p-2 rounded bg-slate-50">
                <span className="flex items-center gap-1.5 font-semibold">
                  {g.passed ? <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" /> : <XCircle className="w-3.5 h-3.5 text-rose-500" />}
                  {g.code}
                </span>
                <span className="text-slate-500">{g.detail}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
