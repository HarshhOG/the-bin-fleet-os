"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { CheckCircle2, Clock, FileSpreadsheet, Lock, MapPin, ShieldAlert, XCircle } from "lucide-react";
import { apiFetch, formatINR } from "@/lib/api";
import { BootstrapLiabilityShape, resolveEffectiveLiabilityOptions } from "@/lib/adminHelpers";
import { formatBasisLabel, normalizeChargePayload } from "@/lib/commercialHelpers";

interface CommercialChargeItem {
  code: string;
  label: string;
  amount: number;
  direction: string;
  category: string;
  active: boolean;
}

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
    contract_id?: string | null;
    contract_version_no?: number | null;
    commercial_override_at?: string | null;
    commercial_override_reason?: string | null;
    commercial_snapshot?: {
      has_contract: boolean;
      contract_id: string | null;
      contract_code: string | null;
      contract_version_no: number | null;
      rental_charging_basis: string;
      vehicle_rental_amount: number;
      fixed_profit_share_amt: number;
      expense_recovery_rules?: { notes?: string };
      other_charges?: CommercialChargeItem[];
      deductions?: CommercialChargeItem[];
      is_overridden?: boolean;
      override_history?: Array<{
        override_no: number;
        overridden_by_name: string;
        overridden_at: string;
        reason: string;
      }>;
    } | null;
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
    obligation_id?: string | null;
    obligation_code?: string | null;
    obligation_direction?: string | null;
  }>;
  obligations?: Array<{
    id: string;
    obligation_code: string;
    queue_type: string;
    obligation_type: string;
    direction: string;
    party_type: string;
    amount_due: number;
    amount_settled: number;
    outstanding_amount: number;
    status: string;
    verification_status: string;
    adjusted_from_obligation_id: string | null;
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
  const [showOverrideForm, setShowOverrideForm] = useState(false);
  const [ovBasis, setOvBasis] = useState("PER_TRIP");
  const [ovRentalAmt, setOvRentalAmt] = useState("0");
  const [ovProfitAmt, setOvProfitAmt] = useState("0");
  const [ovReason, setOvReason] = useState("");
  const [ovCharges, setOvCharges] = useState<Array<{ code: string; label: string; amount: string }>>([]);
  const [ovDeductions, setOvDeductions] = useState<Array<{ code: string; label: string; amount: string }>>([]);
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
    if (res.trip.commercial_snapshot) {
      const snap = res.trip.commercial_snapshot;
      setOvBasis(snap.rental_charging_basis || "PER_TRIP");
      setOvRentalAmt(String(snap.vehicle_rental_amount ?? 0));
      setOvProfitAmt(String(snap.fixed_profit_share_amt ?? 0));
      setOvCharges(
        (snap.other_charges || []).map((c) => ({ code: c.code, label: c.label, amount: String(c.amount) })),
      );
      setOvDeductions(
        (snap.deductions || []).map((d) => ({ code: d.code, label: d.label, amount: String(d.amount) })),
      );
    }
  }

  useEffect(() => {
    load().catch((e) => setErr(e.message));
  }, [id]);

  const liabilityOptions = resolveEffectiveLiabilityOptions(masters);

  async function submitSnapshotOverride(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    try {
      await apiFetch(`/trips/${id}/commercial-snapshot/override`, {
        method: "PUT",
        body: JSON.stringify({
          rental_charging_basis: ovBasis,
          vehicle_rental_amount: Number(ovRentalAmt || 0),
          fixed_profit_share_amt: Number(ovProfitAmt || 0),
          other_charges: normalizeChargePayload(ovCharges, "VENDOR_OWES_BIN", "CHARGE"),
          deductions: normalizeChargePayload(ovDeductions, "BIN_OWES_VENDOR", "DEDUCTION"),
          reason: ovReason.trim(),
        }),
      });
      setShowOverrideForm(false);
      setOvReason("");
      setMsg("Trip commercial snapshot overridden with audit log.");
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to override commercial terms");
    }
  }

  async function materializeCommercial() {
    setErr("");
    setMsg("");
    try {
      const res = await apiFetch<{ created_count: number }>(`/trips/${id}/commercial-obligations/materialize`, {
        method: "POST",
      });
      setMsg(`Commercial obligations synced (${res.created_count} newly materialized).`);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to materialize obligations");
    }
  }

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
  const snap = trip.commercial_snapshot;
  const obligations = data.obligations || [];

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

      {/* Commercial Snapshot & Trip Financial Accounting */}
      <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
          <div>
            <h2 className="font-semibold text-slate-900 flex items-center gap-2">
              <FileSpreadsheet className="w-4 h-4 text-emerald-700" />
              Commercial Contract Snapshot & Accounting
              {snap?.is_overridden && (
                <span className="px-2 py-0.5 rounded bg-amber-100 text-amber-800 text-[11px] font-bold flex items-center gap-1">
                  <ShieldAlert className="w-3 h-3" /> OVERRIDDEN
                </span>
              )}
            </h2>
            <p className="text-xs text-slate-500">
              {snap?.has_contract
                ? `Pinned at creation: ${snap.contract_code} (v${snap.contract_version_no}) — immune to later contract edits`
                : "No active vehicle contract matched booking date; using default trip snapshot."}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              onClick={() => setShowOverrideForm((v) => !v)}
              className="px-3 py-1.5 rounded-lg border border-slate-300 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              {showOverrideForm ? "Cancel Override" : "Override Commercial Terms"}
            </button>
            <button
              onClick={materializeCommercial}
              className="px-3 py-1.5 rounded-lg bg-slate-900 text-white text-xs font-semibold hover:bg-slate-800"
            >
              Materialize Commercial Obligations
            </button>
          </div>
        </div>

        {snap && (
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
            <div className="bg-slate-50 rounded-lg p-3">
              <div className="text-slate-500">Charging Basis</div>
              <div className="font-bold text-slate-900 mt-1">{formatBasisLabel(snap.rental_charging_basis)}</div>
            </div>
            <div className="bg-slate-50 rounded-lg p-3">
              <div className="text-slate-500">Vehicle Rental (Vendor Owes BIN)</div>
              <div className="font-bold text-slate-900 mt-1">{formatINR(snap.vehicle_rental_amount || 0)}</div>
            </div>
            <div className="bg-slate-50 rounded-lg p-3">
              <div className="text-slate-500">Fixed BIN Profit Share</div>
              <div className="font-bold text-emerald-700 mt-1">{formatINR(snap.fixed_profit_share_amt || 0)}</div>
            </div>
            <div className="bg-slate-50 rounded-lg p-3">
              <div className="text-slate-500">Charges / Deductions</div>
              <div className="font-bold text-slate-900 mt-1">
                +{(snap.other_charges || []).length} charges · -{(snap.deductions || []).length} deductions
              </div>
            </div>
          </div>
        )}

        {showOverrideForm && (
          <form onSubmit={submitSnapshotOverride} className="border border-amber-300 bg-amber-50/40 rounded-xl p-4 space-y-3 text-xs">
            <div className="font-semibold text-slate-900">Trip-Level Commercial Override (Mandatory Audit Reason)</div>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <div>
                <label className="block font-semibold text-slate-600">Rental Charging Basis</label>
                <select value={ovBasis} onChange={(e) => setOvBasis(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 bg-white">
                  <option value="PER_TRIP">PER_TRIP</option>
                  <option value="DAILY">DAILY</option>
                  <option value="MONTHLY_PRORATED">MONTHLY_PRORATED</option>
                  <option value="NONE">NONE</option>
                </select>
              </div>
              <div>
                <label className="block font-semibold text-slate-600">Vehicle Rental (₹)</label>
                <input type="number" step="0.01" min={0} value={ovRentalAmt} onChange={(e) => setOvRentalAmt(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 bg-white" />
              </div>
              <div>
                <label className="block font-semibold text-slate-600">Fixed Profit Share (₹)</label>
                <input type="number" step="0.01" min={0} value={ovProfitAmt} onChange={(e) => setOvProfitAmt(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 bg-white" />
              </div>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div className="bg-white border border-slate-200 rounded-lg p-2.5 space-y-1.5">
                <div className="flex justify-between items-center font-semibold">
                  <span>Other Charges (Vendor Owes BIN)</span>
                  <button type="button" onClick={() => setOvCharges((p) => [...p, { code: `CHG_${p.length + 1}`, label: "", amount: "" }])} className="px-2 py-0.5 rounded bg-slate-900 text-white text-[10px]">+ Add</button>
                </div>
                {ovCharges.map((c, idx) => (
                  <div key={idx} className="grid grid-cols-3 gap-1">
                    <input value={c.code} placeholder="Code" onChange={(e) => setOvCharges((p) => p.map((x, i) => (i === idx ? { ...x, code: e.target.value } : x)))} className="rounded border px-2 py-1" />
                    <input value={c.label} placeholder="Label" onChange={(e) => setOvCharges((p) => p.map((x, i) => (i === idx ? { ...x, label: e.target.value } : x)))} className="rounded border px-2 py-1" />
                    <input type="number" step="0.01" value={c.amount} placeholder="₹" onChange={(e) => setOvCharges((p) => p.map((x, i) => (i === idx ? { ...x, amount: e.target.value } : x)))} className="rounded border px-2 py-1" />
                  </div>
                ))}
              </div>
              <div className="bg-white border border-slate-200 rounded-lg p-2.5 space-y-1.5">
                <div className="flex justify-between items-center font-semibold">
                  <span>Deductions (BIN Owes Vendor)</span>
                  <button type="button" onClick={() => setOvDeductions((p) => [...p, { code: `DED_${p.length + 1}`, label: "", amount: "" }])} className="px-2 py-0.5 rounded bg-slate-900 text-white text-[10px]">+ Add</button>
                </div>
                {ovDeductions.map((d, idx) => (
                  <div key={idx} className="grid grid-cols-3 gap-1">
                    <input value={d.code} placeholder="Code" onChange={(e) => setOvDeductions((p) => p.map((x, i) => (i === idx ? { ...x, code: e.target.value } : x)))} className="rounded border px-2 py-1" />
                    <input value={d.label} placeholder="Label" onChange={(e) => setOvDeductions((p) => p.map((x, i) => (i === idx ? { ...x, label: e.target.value } : x)))} className="rounded border px-2 py-1" />
                    <input type="number" step="0.01" value={d.amount} placeholder="₹" onChange={(e) => setOvDeductions((p) => p.map((x, i) => (i === idx ? { ...x, amount: e.target.value } : x)))} className="rounded border px-2 py-1" />
                  </div>
                ))}
              </div>
            </div>
            <div>
              <label className="block font-semibold text-slate-600">Override Reason *</label>
              <input required value={ovReason} onChange={(e) => setOvReason(e.target.value)} placeholder="Special lane rate approved by Operations Head" className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 bg-white" />
            </div>
            <div className="flex justify-end">
              <button type="submit" className="px-4 py-1.5 rounded-lg bg-amber-700 text-white font-semibold">Save Audited Override</button>
            </div>
          </form>
        )}

        {snap?.override_history && snap.override_history.length > 0 && (
          <div className="text-xs border-t border-slate-100 pt-2 space-y-1">
            <div className="font-semibold text-slate-700">Override Audit History:</div>
            {snap.override_history.map((h) => (
              <div key={h.override_no} className="text-slate-600">
                #{h.override_no} · {h.overridden_by_name} ({new Date(h.overridden_at).toLocaleString()}): <strong>{h.reason}</strong>
              </div>
            ))}
          </div>
        )}

        {obligations.length > 0 && (
          <div className="border-t border-slate-100 pt-3 overflow-x-auto">
            <div className="text-xs font-semibold text-slate-800 mb-2">Trip Financial Obligations (Gross Receivables & Payables Kept Separate)</div>
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-slate-500 uppercase">
                <tr>
                  <th className="px-3 py-2">Code</th>
                  <th className="px-3 py-2">Direction</th>
                  <th className="px-3 py-2">Type</th>
                  <th className="px-3 py-2">Due</th>
                  <th className="px-3 py-2">Settled</th>
                  <th className="px-3 py-2">Outstanding</th>
                  <th className="px-3 py-2">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {obligations.map((o) => (
                  <tr key={o.id}>
                    <td className="px-3 py-2 font-mono font-semibold">{o.obligation_code}</td>
                    <td className="px-3 py-2">
                      <span className={`px-2 py-0.5 rounded font-semibold ${o.direction === "RECEIVABLE" ? "bg-sky-100 text-sky-800" : "bg-amber-100 text-amber-800"}`}>
                        {o.direction === "RECEIVABLE" ? "VENDOR/CUST -> BIN" : "BIN -> PARTY"} ({o.direction})
                      </span>
                    </td>
                    <td className="px-3 py-2">{o.obligation_type}</td>
                    <td className="px-3 py-2">{formatINR(o.amount_due)}</td>
                    <td className="px-3 py-2 text-emerald-700">{formatINR(o.amount_settled)}</td>
                    <td className="px-3 py-2 font-bold text-rose-700">{formatINR(o.outstanding_amount)}</td>
                    <td className="px-3 py-2 font-semibold">{o.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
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
                      <div className="flex justify-between text-xs font-semibold text-slate-800">
                        <span>{ex.expense_code} · {formatINR(ex.amount)} — {ex.description}</span>
                        {ex.obligation_code && (
                          <span className="font-mono text-[10px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-700">{ex.obligation_code}</span>
                        )}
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
