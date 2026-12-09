"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { apiFetch, formatINR } from "@/lib/api";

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
    monthly_rent: number;
    included_km: number;
    extra_km_rate: number;
    idle_treatment: string;
    absent_treatment: string;
    status: string;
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
  const [err, setErr] = useState("");

  useEffect(() => {
    apiFetch<TruckOverview>(`/trucks/${id}/overview`)
      .then(setData)
      .catch((e) => setErr(e.message));
  }, [id]);

  if (err) return <div className="bg-rose-50 border border-rose-200 text-rose-700 p-4 rounded-xl text-sm">{err}</div>;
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

      <div className="flex flex-wrap gap-2">
        {[
          { id: "payout", label: "Monthly Rental Engine" },
          { id: "contracts", label: `Contracts (${data.contracts.length})` },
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
        <div className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50 border-b text-xs uppercase text-slate-500">
              <tr>
                <th className="px-4 py-3">Contract</th>
                <th className="px-4 py-3">Effective Window</th>
                <th className="px-4 py-3">Model & Rent</th>
                <th className="px-4 py-3">KM Agreement</th>
                <th className="px-4 py-3">Idle / Absent</th>
                <th className="px-4 py-3">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {data.contracts.map((c) => (
                <tr key={c.id}>
                  <td className="px-4 py-3 font-semibold">{c.contract_code} v{c.version_no}</td>
                  <td className="px-4 py-3 font-mono text-xs">{c.effective_from} → {c.effective_to || "Open"}</td>
                  <td className="px-4 py-3">{c.rental_model} · {formatINR(c.monthly_rent)}</td>
                  <td className="px-4 py-3 text-xs">{c.included_km} km · ₹{c.extra_km_rate}/km</td>
                  <td className="px-4 py-3 text-xs">{c.idle_treatment} / {c.absent_treatment}</td>
                  <td className="px-4 py-3 text-xs font-semibold">{c.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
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
