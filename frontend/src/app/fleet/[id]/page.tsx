"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { apiFetch, formatINR } from "@/lib/api";
import { formatBasisLabel, normalizeChargePayload } from "@/lib/commercialHelpers";

interface ContractChargeRow {
  code: string;
  label: string;
  amount: number;
  direction: string;
  category: string;
  active: boolean;
}

interface TruckOverview {
  truck: {
    id: string;
    vehicle_number: string;
    vehicle_type: string;
    tonnage_capacity: number;
    ownership: string;
    joining_date: string;
    current_odometer_km: number;
    status: string;
  };
  vendor: { id: string; vendor_code: string; business_name: string } | null;
  contracts: Array<{
    id: string;
    contract_code: string;
    version_no: number;
    effective_from: string;
    effective_to: string | null;
    rental_model: string;
    rental_charging_basis?: string;
    monthly_rent: number;
    daily_rent?: number;
    fixed_trip_rental_amt?: number;
    fixed_profit_share_amt?: number;
    included_km: number;
    extra_km_rate: number;
    idle_treatment: string;
    absent_treatment: string;
    expense_recovery_rules?: Record<string, string>;
    other_charges?: ContractChargeRow[];
    deductions?: ContractChargeRow[];
    status: string;
    amendment_reason?: string | null;
  }>;
  attendance: Array<{
    id: string;
    attendance_date: string;
    status: string;
    daily_km: number | null;
    idle_or_absent_reason: string | null;
  }>;
  trips: Array<{
    id: string;
    trip_code: string;
    booking_date: string;
    origin_location: string;
    destination_location: string;
    total_km: number | null;
    operational_status: string;
    verification_status: string;
    financial_status: string;
  }>;
  expenses: Array<{
    id: string;
    expense_code: string;
    expense_date: string;
    description: string;
    amount: number;
    paid_by_type: string;
    responsible_party: string;
    verification_status: string;
  }>;
  monthly_payout_preview: {
    year: number;
    month: number;
    total_estimated_payable: number;
    sub_periods: Array<{
      contract_code: string;
      version_no: number;
      period_start: string;
      period_end: string;
      present_working_days: number;
      present_idle_days: number;
      absent_days: number;
      billable_days: number;
      base_rental_amt: number;
      actual_km: number;
      included_km: number;
      extra_km: number;
      extra_km_amt: number;
      absent_penalty_amt: number;
    }>;
  };
}

export default function TruckDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [data, setData] = useState<TruckOverview | null>(null);
  const [tab, setTab] = useState<"payout" | "contracts" | "attendance" | "trips" | "expenses">("payout");
  const [showContractForm, setShowContractForm] = useState(false);

  const todayStr = new Date().toISOString().slice(0, 10);
  const [contractCode, setContractCode] = useState("");
  const [effectiveFrom, setEffectiveFrom] = useState(todayStr);
  const [effectiveTo, setEffectiveTo] = useState("");
  const [contractStatus, setContractStatus] = useState("ACTIVE");
  const [rentalBasis, setRentalBasis] = useState("PER_TRIP");
  const [rentalModel, setRentalModel] = useState("FIXED_TRIP");
  const [fixedTripRental, setFixedTripRental] = useState("0");
  const [monthlyRent, setMonthlyRent] = useState("0");
  const [dailyRent, setDailyRent] = useState("0");
  const [fixedProfitShare, setFixedProfitShare] = useState("0");
  const [includedKm, setIncludedKm] = useState("0");
  const [extraKmRate, setExtraKmRate] = useState("0");
  const [idleTreatment, setIdleTreatment] = useState("BILLABLE_FULL");
  const [absentTreatment, setAbsentTreatment] = useState("PRO_RATA_DEDUCTION");
  const [recoveryNotes, setRecoveryNotes] = useState("Actual payer and liable party evaluated per approved expense rule.");
  const [amendmentReason, setAmendmentReason] = useState("");
  const [otherCharges, setOtherCharges] = useState<Array<{ code: string; label: string; amount: string }>>([]);
  const [deductions, setDeductions] = useState<Array<{ code: string; label: string; amount: string }>>([]);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  async function loadOverview() {
    const res = await apiFetch<TruckOverview>(`/trucks/${id}/overview`);
    setData(res);
    if (res.contracts.length > 0 && !contractCode) {
      const latest = res.contracts[0];
      setContractCode(`${latest.contract_code.split("-V")[0]}-V${latest.version_no + 1}`);
    } else if (!contractCode) {
      setContractCode(`CNT-${res.truck.vehicle_number}`);
    }
  }

  useEffect(() => {
    loadOverview().catch((e) => setErr(e.message));
  }, [id]);

  async function createContract(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    setSaving(true);
    try {
      const res = await apiFetch<{ contract_code: string; version_no: number }>(`/trucks/${id}/contracts`, {
        method: "POST",
        body: JSON.stringify({
          contract_code: contractCode.trim(),
          effective_from: effectiveFrom,
          effective_to: effectiveTo || null,
          status: contractStatus,
          rental_model: rentalModel,
          rental_charging_basis: rentalBasis,
          fixed_trip_rental_amt: Number(fixedTripRental || 0),
          monthly_rent: Number(monthlyRent || 0),
          daily_rent: Number(dailyRent || 0),
          fixed_profit_share_amt: Number(fixedProfitShare || 0),
          included_km: Number(includedKm || 0),
          extra_km_rate: Number(extraKmRate || 0),
          idle_treatment: idleTreatment,
          absent_treatment: absentTreatment,
          expense_recovery_rules: { notes: recoveryNotes.trim() },
          other_charges: normalizeChargePayload(otherCharges, "VENDOR_OWES_BIN", "CHARGE"),
          deductions: normalizeChargePayload(deductions, "BIN_OWES_VENDOR", "DEDUCTION"),
          amendment_reason: amendmentReason.trim() || "Commercial terms configured",
        }),
      });
      setMsg(`Saved contract ${res.contract_code} v${res.version_no}. Historical trips keep their original snapshots.`);
      setShowContractForm(false);
      setOtherCharges([]);
      setDeductions([]);
      setAmendmentReason("");
      await loadOverview();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to save contract");
    } finally {
      setSaving(false);
    }
  }

  async function changeContractStatus(contractId: string, nextStatus: string) {
    setErr("");
    setMsg("");
    try {
      await apiFetch(`/contracts/${contractId}/status`, {
        method: "PATCH",
        body: JSON.stringify({ status: nextStatus, reason: `Updated via vehicle dossier to ${nextStatus}` }),
      });
      setMsg(`Contract status updated to ${nextStatus}.`);
      await loadOverview();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to update contract status");
    }
  }

  if (err && !data) return <div className="bg-rose-50 border border-rose-200 text-rose-700 p-4 rounded-xl text-sm">{err}</div>;
  if (!data) return <div className="text-sm text-slate-500">Loading truck dossier...</div>;

  const { truck, vendor, monthly_payout_preview: payout } = data;

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
        <div>
          <Link href="/fleet" className="text-xs font-semibold text-slate-500 hover:text-slate-800">← Back to Fleet Register</Link>
          <h1 className="text-2xl font-bold text-slate-900 mt-1">{truck.vehicle_number}</h1>
          <p className="text-sm text-slate-500">
            {truck.vehicle_type} · {truck.tonnage_capacity} MT · Vendor:{" "}
            {vendor ? <Link href={`/vendors/${vendor.id}`} className="text-emerald-700 font-semibold hover:underline">{vendor.business_name}</Link> : "—"}
          </p>
        </div>
        <div className="bg-white border border-slate-200 rounded-xl px-4 py-3 text-right">
          <div className="text-xs text-slate-500 uppercase font-semibold">Est. Payable ({payout.year}-{String(payout.month).padStart(2, "0")})</div>
          <div className="text-xl font-bold text-emerald-700">{formatINR(payout.total_estimated_payable)}</div>
        </div>
      </div>

      {msg && <div className="bg-emerald-50 border border-emerald-200 text-emerald-800 px-4 py-2.5 rounded-lg text-sm">{msg}</div>}
      {err && <div className="bg-rose-50 border border-rose-200 text-rose-700 px-4 py-2.5 rounded-lg text-sm">{err}</div>}

      <div className="flex flex-wrap gap-2">
        {[
          { id: "payout", label: "Monthly Rental Engine" },
          { id: "contracts", label: `Commercial Contracts (${data.contracts.length})` },
          { id: "attendance", label: `Attendance (${data.attendance.length})` },
          { id: "trips", label: `Trips (${data.trips.length})` },
          { id: "expenses", label: `Expenses (${data.expenses.length})` },
        ].map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id as typeof tab)}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${
              tab === t.id ? "bg-slate-900 text-white" : "bg-white border border-slate-300 text-slate-700"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === "payout" && (
        <div className="space-y-4">
          {payout.sub_periods.map((sp, i) => (
            <div key={i} className="bg-white border border-slate-200 rounded-xl p-5">
              <div className="flex items-center justify-between mb-3">
                <div className="font-semibold text-slate-900">
                  {sp.contract_code} (v{sp.version_no}) · {sp.period_start} to {sp.period_end}
                </div>
                <span className="text-sm font-bold text-emerald-700">
                  {formatINR(sp.base_rental_amt + sp.extra_km_amt - sp.absent_penalty_amt)}
                </span>
              </div>
              <div className="grid grid-cols-2 md:grid-cols-5 gap-3 text-xs">
                <div className="bg-slate-50 p-3 rounded-lg">
                  <div className="text-slate-500">Working / Idle / Absent</div>
                  <div className="font-bold text-slate-800 mt-1">{sp.present_working_days} / {sp.present_idle_days} / {sp.absent_days}</div>
                </div>
                <div className="bg-slate-50 p-3 rounded-lg">
                  <div className="text-slate-500">Billable Days</div>
                  <div className="font-bold text-slate-800 mt-1">{sp.billable_days} days</div>
                </div>
                <div className="bg-slate-50 p-3 rounded-lg">
                  <div className="text-slate-500">Base Rent</div>
                  <div className="font-bold text-slate-800 mt-1">{formatINR(sp.base_rental_amt)}</div>
                </div>
                <div className="bg-slate-50 p-3 rounded-lg">
                  <div className="text-slate-500">Actual / Included / Extra KM</div>
                  <div className="font-bold text-slate-800 mt-1">{sp.actual_km} / {sp.included_km} / {sp.extra_km}</div>
                </div>
                <div className="bg-slate-50 p-3 rounded-lg">
                  <div className="text-slate-500">Extra KM / Penalties</div>
                  <div className="font-bold text-slate-800 mt-1">{formatINR(sp.extra_km_amt)} / -{formatINR(sp.absent_penalty_amt)}</div>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {tab === "contracts" && (
        <div className="space-y-4">
          <div className="flex items-center justify-between">
            <p className="text-xs text-slate-600">
              Each new version cleanly supersedes overlapping active contracts without recalculating past trips.
            </p>
            <button
              onClick={() => setShowContractForm((v) => !v)}
              className="px-3.5 py-2 rounded-lg bg-[#FF5728] text-white text-xs font-semibold hover:bg-[#e54d22]"
            >
              {showContractForm ? "Close Form" : "+ Configure / Amend Commercial Contract"}
            </button>
          </div>

          {showContractForm && (
            <form onSubmit={createContract} className="bg-white border border-slate-200 rounded-xl p-5 space-y-4">
              <h3 className="font-semibold text-slate-900 text-sm">Commercial Contract Configuration</h3>
              <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-4 gap-3 text-xs">
                <div>
                  <label className="block font-semibold text-slate-600">Contract Code *</label>
                  <input required value={contractCode} onChange={(e) => setContractCode(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5" />
                </div>
                <div>
                  <label className="block font-semibold text-slate-600">Effective From *</label>
                  <input type="date" required value={effectiveFrom} onChange={(e) => setEffectiveFrom(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5" />
                </div>
                <div>
                  <label className="block font-semibold text-slate-600">Expiry Date</label>
                  <input type="date" value={effectiveTo} onChange={(e) => setEffectiveTo(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5" />
                </div>
                <div>
                  <label className="block font-semibold text-slate-600">Status</label>
                  <select value={contractStatus} onChange={(e) => setContractStatus(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5">
                    <option value="ACTIVE">ACTIVE</option>
                    <option value="DRAFT">DRAFT</option>
                    <option value="INACTIVE">INACTIVE</option>
                  </select>
                </div>

                <div>
                  <label className="block font-semibold text-slate-600">Rental Charging Basis</label>
                  <select value={rentalBasis} onChange={(e) => setRentalBasis(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5">
                    <option value="PER_TRIP">PER_TRIP</option>
                    <option value="DAILY">DAILY</option>
                    <option value="MONTHLY_PRORATED">MONTHLY_PRORATED</option>
                    <option value="NONE">NONE</option>
                  </select>
                </div>
                <div>
                  <label className="block font-semibold text-slate-600">Fixed Vehicle Rental / Trip (₹)</label>
                  <input type="number" step="0.01" min={0} value={fixedTripRental} onChange={(e) => setFixedTripRental(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5" />
                </div>
                <div>
                  <label className="block font-semibold text-emerald-700">Fixed BIN Profit Share / Trip (₹) *</label>
                  <input type="number" step="0.01" min={0} value={fixedProfitShare} onChange={(e) => setFixedProfitShare(e.target.value)} className="mt-1 w-full rounded-lg border border-emerald-400 px-3 py-1.5 font-semibold" />
                </div>
                <div>
                  <label className="block font-semibold text-slate-600">Monthly / Daily Rent (₹)</label>
                  <div className="mt-1 grid grid-cols-2 gap-1.5">
                    <input type="number" step="0.01" min={0} placeholder="Monthly" value={monthlyRent} onChange={(e) => setMonthlyRent(e.target.value)} className="rounded-lg border border-slate-300 px-2 py-1.5" />
                    <input type="number" step="0.01" min={0} placeholder="Daily" value={dailyRent} onChange={(e) => setDailyRent(e.target.value)} className="rounded-lg border border-slate-300 px-2 py-1.5" />
                  </div>
                </div>

                <div>
                  <label className="block font-semibold text-slate-600">Rental Engine Model</label>
                  <select value={rentalModel} onChange={(e) => setRentalModel(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5">
                    <option value="FIXED_TRIP">FIXED_TRIP</option>
                    <option value="PRORATED_MONTHLY">PRORATED_MONTHLY</option>
                    <option value="DAILY_RATE">DAILY_RATE</option>
                    <option value="ZERO_RENTAL">ZERO_RENTAL</option>
                  </select>
                </div>
                <div>
                  <label className="block font-semibold text-slate-600">Included KM / Extra KM Rate</label>
                  <div className="mt-1 grid grid-cols-2 gap-1.5">
                    <input type="number" min={0} placeholder="KM" value={includedKm} onChange={(e) => setIncludedKm(e.target.value)} className="rounded-lg border border-slate-300 px-2 py-1.5" />
                    <input type="number" step="0.01" min={0} placeholder="₹/km" value={extraKmRate} onChange={(e) => setExtraKmRate(e.target.value)} className="rounded-lg border border-slate-300 px-2 py-1.5" />
                  </div>
                </div>
                <div>
                  <label className="block font-semibold text-slate-600">Idle / Absent Treatment</label>
                  <div className="mt-1 grid grid-cols-2 gap-1.5">
                    <select value={idleTreatment} onChange={(e) => setIdleTreatment(e.target.value)} className="rounded-lg border border-slate-300 px-2 py-1.5">
                      <option value="BILLABLE_FULL">Idle Full</option>
                      <option value="PARTIAL_BILLABLE">Idle Partial</option>
                      <option value="NON_BILLABLE">Idle Non-Bill</option>
                    </select>
                    <select value={absentTreatment} onChange={(e) => setAbsentTreatment(e.target.value)} className="rounded-lg border border-slate-300 px-2 py-1.5">
                      <option value="PRO_RATA_DEDUCTION">Pro-Rata</option>
                      <option value="PENALTY_AND_DEDUCTION">Penalty</option>
                      <option value="NO_DEDUCTION">No Deduct</option>
                    </select>
                  </div>
                </div>
                <div>
                  <label className="block font-semibold text-slate-600">Amendment Reason</label>
                  <input value={amendmentReason} onChange={(e) => setAmendmentReason(e.target.value)} placeholder="Initial commercial terms / rate revision" className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5" />
                </div>
              </div>

              <div className="text-xs">
                <label className="block font-semibold text-slate-600">Expense Recovery Rules</label>
                <input value={recoveryNotes} onChange={(e) => setRecoveryNotes(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5" />
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
                <div className="border border-slate-200 rounded-lg p-3 space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-slate-800">Other Charges (Vendor Owes BIN)</span>
                    <button type="button" onClick={() => setOtherCharges((p) => [...p, { code: `CHG_${p.length + 1}`, label: "", amount: "" }])} className="px-2 py-1 rounded bg-slate-900 text-white text-[11px]">
                      + Add Charge
                    </button>
                  </div>
                  {otherCharges.map((c, idx) => (
                    <div key={idx} className="grid grid-cols-3 gap-1.5">
                      <input placeholder="Code" value={c.code} onChange={(e) => setOtherCharges((p) => p.map((x, i) => (i === idx ? { ...x, code: e.target.value } : x)))} className="rounded border border-slate-300 px-2 py-1" />
                      <input placeholder="Label (e.g. GPS Fee)" value={c.label} onChange={(e) => setOtherCharges((p) => p.map((x, i) => (i === idx ? { ...x, label: e.target.value } : x)))} className="rounded border border-slate-300 px-2 py-1" />
                      <input type="number" step="0.01" placeholder="Amount ₹" value={c.amount} onChange={(e) => setOtherCharges((p) => p.map((x, i) => (i === idx ? { ...x, amount: e.target.value } : x)))} className="rounded border border-slate-300 px-2 py-1" />
                    </div>
                  ))}
                </div>

                <div className="border border-slate-200 rounded-lg p-3 space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-slate-800">Deductions / Contractual Credits (BIN Owes Vendor)</span>
                    <button type="button" onClick={() => setDeductions((p) => [...p, { code: `DED_${p.length + 1}`, label: "", amount: "" }])} className="px-2 py-1 rounded bg-slate-900 text-white text-[11px]">
                      + Add Deduction
                    </button>
                  </div>
                  {deductions.map((d, idx) => (
                    <div key={idx} className="grid grid-cols-3 gap-1.5">
                      <input placeholder="Code" value={d.code} onChange={(e) => setDeductions((p) => p.map((x, i) => (i === idx ? { ...x, code: e.target.value } : x)))} className="rounded border border-slate-300 px-2 py-1" />
                      <input placeholder="Label (e.g. Detention)" value={d.label} onChange={(e) => setDeductions((p) => p.map((x, i) => (i === idx ? { ...x, label: e.target.value } : x)))} className="rounded border border-slate-300 px-2 py-1" />
                      <input type="number" step="0.01" placeholder="Amount ₹" value={d.amount} onChange={(e) => setDeductions((p) => p.map((x, i) => (i === idx ? { ...x, amount: e.target.value } : x)))} className="rounded border border-slate-300 px-2 py-1" />
                    </div>
                  ))}
                </div>
              </div>

              <div className="flex justify-end gap-2">
                <button type="button" onClick={() => setShowContractForm(false)} className="px-3 py-2 rounded-lg border border-slate-300 text-xs font-semibold">Cancel</button>
                <button type="submit" disabled={saving} className="px-4 py-2 rounded-lg bg-emerald-600 text-white text-xs font-semibold disabled:opacity-50">
                  {saving ? "Saving..." : "Save Commercial Contract"}
                </button>
              </div>
            </form>
          )}

          <div className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-50 border-b text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3">Contract</th>
                  <th className="px-4 py-3">Effective Window</th>
                  <th className="px-4 py-3">Rental Basis & Rates</th>
                  <th className="px-4 py-3">BIN Profit Share</th>
                  <th className="px-4 py-3">Extra Charges / Deductions</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.contracts.map((c) => (
                  <tr key={c.id}>
                    <td className="px-4 py-3 font-semibold">
                      {c.contract_code} v{c.version_no}
                      {c.amendment_reason && <div className="text-[11px] font-normal text-slate-500">{c.amendment_reason}</div>}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs">{c.effective_from} → {c.effective_to || "Open"}</td>
                    <td className="px-4 py-3 text-xs">
                      <div className="font-semibold text-slate-800">{formatBasisLabel(c.rental_charging_basis || c.rental_model)}</div>
                      <div className="text-slate-600">
                        {Number(c.fixed_trip_rental_amt || 0) > 0 && `Trip: ${formatINR(c.fixed_trip_rental_amt || 0)} · `}
                        {Number(c.daily_rent || 0) > 0 && `Daily: ${formatINR(c.daily_rent || 0)} · `}
                        {Number(c.monthly_rent || 0) > 0 && `Monthly: ${formatINR(c.monthly_rent)}`}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-xs font-bold text-emerald-700">{formatINR(c.fixed_profit_share_amt || 0)} / trip</td>
                    <td className="px-4 py-3 text-xs">
                      {(c.other_charges?.length || 0) > 0 && (
                        <div className="text-rose-700">+Charges: {c.other_charges!.map((x) => `${x.label} (${formatINR(x.amount)})`).join(", ")}</div>
                      )}
                      {(c.deductions?.length || 0) > 0 && (
                        <div className="text-emerald-700">-Payables: {c.deductions!.map((x) => `${x.label} (${formatINR(x.amount)})`).join(", ")}</div>
                      )}
                      {!(c.other_charges?.length || c.deductions?.length) && <span className="text-slate-400">None</span>}
                    </td>
                    <td className="px-4 py-3 text-xs font-semibold">{c.status}</td>
                    <td className="px-4 py-3 text-right space-x-1">
                      {c.status !== "ACTIVE" && (
                        <button onClick={() => changeContractStatus(c.id, "ACTIVE")} className="px-2 py-1 rounded bg-emerald-100 text-emerald-800 text-[11px] font-semibold">
                          Activate
                        </button>
                      )}
                      {c.status === "ACTIVE" && (
                        <button onClick={() => changeContractStatus(c.id, "INACTIVE")} className="px-2 py-1 rounded bg-slate-100 text-slate-700 text-[11px] font-semibold">
                          Deactivate
                        </button>
                      )}
                      {c.status !== "EXPIRED" && (
                        <button onClick={() => changeContractStatus(c.id, "EXPIRED")} className="px-2 py-1 rounded bg-amber-100 text-amber-800 text-[11px] font-semibold">
                          Expire
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "attendance" && (
        <div className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50 border-b text-xs uppercase text-slate-500">
              <tr>
                <th className="px-4 py-3">Date</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Daily KM</th>
                <th className="px-4 py-3">Reason</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {data.attendance.map((a) => (
                <tr key={a.id}>
                  <td className="px-4 py-3 font-mono text-xs">{a.attendance_date}</td>
                  <td className="px-4 py-3 text-xs font-semibold">{a.status}</td>
                  <td className="px-4 py-3 text-xs">{a.daily_km ?? "—"}</td>
                  <td className="px-4 py-3 text-xs text-slate-600">{a.idle_or_absent_reason || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === "trips" && (
        <div className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50 border-b text-xs uppercase text-slate-500">
              <tr>
                <th className="px-4 py-3">Trip ID</th>
                <th className="px-4 py-3">Route</th>
                <th className="px-4 py-3">KM</th>
                <th className="px-4 py-3">Ops / Verif / Financial</th>
                <th className="px-4 py-3"></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {data.trips.map((tr) => (
                <tr key={tr.id}>
                  <td className="px-4 py-3 font-mono font-semibold text-xs">{tr.trip_code}</td>
                  <td className="px-4 py-3 text-xs">{tr.origin_location} → {tr.destination_location}</td>
                  <td className="px-4 py-3 text-xs">{tr.total_km ?? "—"}</td>
                  <td className="px-4 py-3 text-xs">{tr.operational_status} · {tr.verification_status} · {tr.financial_status}</td>
                  <td className="px-4 py-3 text-right">
                    <Link href={`/trips/${tr.id}`} className="text-xs font-semibold text-emerald-700 hover:underline">View →</Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === "expenses" && (
        <div className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50 border-b text-xs uppercase text-slate-500">
              <tr>
                <th className="px-4 py-3">Code</th>
                <th className="px-4 py-3">Description</th>
                <th className="px-4 py-3">Amount</th>
                <th className="px-4 py-3">Paid By → Liable</th>
                <th className="px-4 py-3">Verification</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {data.expenses.map((ex) => (
                <tr key={ex.id}>
                  <td className="px-4 py-3 font-mono text-xs">{ex.expense_code}</td>
                  <td className="px-4 py-3 text-xs">{ex.description}</td>
                  <td className="px-4 py-3 font-semibold">{formatINR(ex.amount)}</td>
                  <td className="px-4 py-3 text-xs">{ex.paid_by_type} → {ex.responsible_party}</td>
                  <td className="px-4 py-3 text-xs font-semibold">{ex.verification_status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
