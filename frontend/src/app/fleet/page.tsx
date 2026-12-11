"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { CreateVendorForm, CreatedVendorResult } from "@/components/CreateVendorForm";
import { apiFetch, formatINR } from "@/lib/api";

interface TruckRow {
  id: string;
  vehicle_number: string;
  vehicle_type: string;
  tonnage_capacity: number;
  vendor_id: string;
  vendor_name: string;
  team_id: string | null;
  team_name: string;
  joining_date: string;
  current_odometer_km: number;
  status: string;
  active_contract: {
    contract_code: string;
    version_no: number;
    monthly_rent: number;
    included_km: number;
    extra_km_rate: number;
    idle_treatment: string;
    absent_treatment: string;
  } | null;
}

interface CalendarResponse {
  view: string;
  start_date: string;
  end_date: string;
  days: string[];
  vehicles: Array<{
    truck_id: string;
    vehicle_number: string;
    vehicle_type: string;
    vendor_name: string;
    team_name: string;
    cells: Record<
      string,
      {
        attendance_id: string;
        status: string;
        daily_km: number | null;
        consecutive_idle_days: number;
        reason: string | null;
        net_vendor_payable: number | null;
      } | null
    >;
  }>;
}

interface DailyRentalRow {
  id: string;
  attendance_date: string;
  vehicle_number: string;
  vendor_name: string;
  attendance_status: string;
  contract_version_no: number | null;
  contractual_daily_rental: number;
  actual_working_rental: number;
  idle_rental: number;
  absent_deduction: number;
  maintenance_deduction: number;
  breakdown_deduction: number;
  net_vendor_payable: number;
  operational_loss: number;
}

interface DebitNoteRow {
  id: string;
  debit_note_code: string;
  vehicle_number: string;
  attendance_date: string;
  reason_type: string;
  amount: number;
  description: string;
  status: string;
}

interface Bootstrap {
  teams: Array<{ id: string; name: string }>;
  configurable_options: {
    attendance_statuses: Array<{ code: string; label: string; requires_reason: boolean }>;
    idle_reasons: Array<{ code: string; label: string; requires_description: boolean }>;
    vehicle_types: Array<{ code: string; label: string; default_tonnage: number }>;
  };
}

interface VendorOption {
  id: string;
  vendor_code?: string;
  business_name: string;
}

const STATUS_BADGE: Record<string, string> = {
  PRESENT_WORKING: "bg-emerald-100 text-emerald-800",
  UNDER_LOADING: "bg-sky-100 text-sky-800",
  IN_TRANSIT: "bg-indigo-100 text-indigo-800",
  UNDER_UNLOADING: "bg-cyan-100 text-cyan-800",
  PRESENT_IDLE: "bg-amber-100 text-amber-900",
  ABSENT: "bg-rose-100 text-rose-800",
  MAINTENANCE: "bg-orange-100 text-orange-800",
  BREAKDOWN: "bg-red-200 text-red-900",
  STANDBY: "bg-slate-200 text-slate-800",
};

export default function FleetPage() {
  const [trucks, setTrucks] = useState<TruckRow[]>([]);
  const [calendar, setCalendar] = useState<CalendarResponse | null>(null);
  const [rentals, setRentals] = useState<DailyRentalRow[]>([]);
  const [debitNotes, setDebitNotes] = useState<DebitNoteRow[]>([]);
  const [vendors, setVendors] = useState<VendorOption[]>([]);
  const [masters, setMasters] = useState<Bootstrap | null>(null);
  const [tab, setTab] = useState<"calendar" | "trucks" | "rentals">("calendar");

  // Filters
  const [calView, setCalView] = useState<"daily" | "weekly" | "monthly">("weekly");
  const [filterVendor, setFilterVendor] = useState("");
  const [filterTeam, setFilterTeam] = useState("");
  const [filterTruck, setFilterTruck] = useState("");

  // Attendance form
  const [attTruckId, setAttTruckId] = useState("");
  const [attDate, setAttDate] = useState(new Date().toISOString().slice(0, 10));
  const [attStatus, setAttStatus] = useState("PRESENT_WORKING");
  const [openKm, setOpenKm] = useState("");
  const [closeKm, setCloseKm] = useState("");
  const [reason, setReason] = useState("");

  // New truck & inline vendor forms
  const [showNewTruck, setShowNewTruck] = useState(false);
  const [showInlineVendor, setShowInlineVendor] = useState(false);
  const [vehNo, setVehNo] = useState("");
  const [vehType, setVehType] = useState("22FT");
  const [tonnage, setTonnage] = useState("9.5");
  const [vendorId, setVendorId] = useState("");
  const [teamId, setTeamId] = useState("");
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  async function loadBase() {
    const [t, rn, dn, v, ms] = await Promise.all([
      apiFetch<TruckRow[]>("/trucks"),
      apiFetch<DailyRentalRow[]>("/attendance/daily-rentals"),
      apiFetch<DebitNoteRow[]>("/attendance/debit-notes"),
      apiFetch<VendorOption[]>("/vendors"),
      apiFetch<Bootstrap>("/masters/bootstrap"),
    ]);
    setTrucks(t);
    setRentals(rn);
    setDebitNotes(dn);
    setVendors(v);
    setMasters(ms);
    if (t.length && !attTruckId) setAttTruckId(t[0].id);
    if (v.length && !vendorId) setVendorId(v[0].id);
    if (ms.teams.length && !teamId) setTeamId(ms.teams[0].id);
  }

  async function loadCalendar() {
    const q = new URLSearchParams({ view: calView, target_date: attDate });
    if (filterVendor) q.set("vendor_id", filterVendor);
    if (filterTeam) q.set("team_id", filterTeam);
    if (filterTruck) q.set("truck_id", filterTruck);
    const cal = await apiFetch<CalendarResponse>(`/attendance/calendar?${q.toString()}`);
    setCalendar(cal);
  }

  useEffect(() => {
    loadBase().catch((e) => setErr(e.message));
  }, []);

  useEffect(() => {
    loadCalendar().catch((e) => setErr(e.message));
  }, [calView, filterVendor, filterTeam, filterTruck, attDate]);

  async function submitAttendance(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    try {
      await apiFetch("/attendance", {
        method: "POST",
        body: JSON.stringify({
          attendance_date: attDate,
          truck_id: attTruckId,
          status: attStatus,
          opening_odometer_km: openKm ? Number(openKm) : null,
          closing_odometer_km: closeKm ? Number(closeKm) : null,
          idle_or_absent_reason: reason || null,
        }),
      });
      setMsg("Attendance recorded & daily rental/deductions recalculated.");
      setReason("");
      await Promise.all([loadBase(), loadCalendar()]);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to save attendance");
    }
  }

  async function handleInlineVendorCreated(created: CreatedVendorResult) {
    setShowInlineVendor(false);
    setErr("");
    const refreshedVendors = await apiFetch<VendorOption[]>("/vendors");
    setVendors(refreshedVendors);
    setVendorId(created.id);
    setMsg(`Vendor ${created.vendor_code} (${created.business_name}) created and selected.`);
  }

  async function createTruck(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    if (!vendorId) {
      setErr("Please select or create a vendor before onboarding a vehicle.");
      return;
    }
    try {
      await apiFetch("/trucks", {
        method: "POST",
        body: JSON.stringify({
          vehicle_number: vehNo,
          vehicle_type: vehType,
          tonnage_capacity: Number(tonnage),
          vendor_id: vendorId,
          team_id: teamId || null,
          joining_date: new Date().toISOString().slice(0, 10),
        }),
      });
      setShowNewTruck(false);
      setVehNo("");
      setMsg("Vehicle onboarded.");
      await Promise.all([loadBase(), loadCalendar()]);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to onboard vehicle");
    }
  }

  const statusOptions = masters?.configurable_options.attendance_statuses || [];

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Calendar Attendance & Fleet Control</h1>
          <p className="text-sm text-slate-500">Daily / Weekly / Monthly fleet monitoring, idle accountability, and contractual rental deductions</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {[
            ["calendar", "Attendance Calendar"],
            ["trucks", `Fleet Master (${trucks.length})`],
            ["rentals", `Daily Rentals & Debit Notes (${rentals.length})`],
          ].map(([k, lbl]) => (
            <button
              key={k}
              onClick={() => setTab(k as typeof tab)}
              className={`px-3 py-2 rounded-lg text-xs font-semibold ${
                tab === k ? "bg-[#111111] text-white" : "bg-white border border-slate-300 text-slate-700"
              }`}
            >
              {lbl}
            </button>
          ))}
        </div>
      </div>

      {msg && <div className="bg-emerald-50 border border-emerald-200 text-emerald-800 px-4 py-2.5 rounded-lg text-sm">{msg}</div>}
      {err && <div className="bg-rose-50 border border-rose-200 text-rose-700 px-4 py-2.5 rounded-lg text-sm">{err}</div>}

      {tab === "calendar" && (
        <div className="space-y-5">
          {/* Quick Attendance Form */}
          <form onSubmit={submitAttendance} className="bg-white border border-slate-200 rounded-xl p-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-3 items-end">
            <div>
              <label className="block text-xs font-semibold text-slate-600">Vehicle</label>
              <select value={attTruckId} onChange={(e) => setAttTruckId(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm">
                {trucks.map((t) => <option key={t.id} value={t.id}>{t.vehicle_number}</option>)}
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600">Date</label>
              <input type="date" value={attDate} onChange={(e) => setAttDate(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600">Attendance Status</label>
              <select value={attStatus} onChange={(e) => setAttStatus(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm">
                {statusOptions.map((s) => (
                  <option key={s.code} value={s.code}>{s.label}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600">Opening / Closing KM</label>
              <div className="flex gap-1.5 mt-1">
                <input type="number" placeholder="Open" value={openKm} onChange={(e) => setOpenKm(e.target.value)} className="w-1/2 rounded-lg border border-slate-300 px-2 py-2 text-sm" />
                <input type="number" placeholder="Close" value={closeKm} onChange={(e) => setCloseKm(e.target.value)} className="w-1/2 rounded-lg border border-slate-300 px-2 py-2 text-sm" />
              </div>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600">Reason / Remarks</label>
              <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Required if idle/absent/maint." className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
            </div>
            <button type="submit" className="px-4 py-2.5 rounded-lg bg-[#FF5728] text-white text-xs font-semibold hover:opacity-90">
              Save Attendance
            </button>
          </form>

          {/* View Switcher & Filters */}
          <div className="bg-white border border-slate-200 rounded-xl p-4 flex flex-wrap gap-3 items-center justify-between">
            <div className="flex gap-1.5">
              {(["daily", "weekly", "monthly"] as const).map((v) => (
                <button
                  key={v}
                  onClick={() => setCalView(v)}
                  className={`px-3 py-1.5 rounded-lg text-xs font-semibold capitalize ${
                    calView === v ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700"
                  }`}
                >
                  {v}
                </button>
              ))}
            </div>
            <div className="flex flex-wrap gap-2">
              <select value={filterTruck} onChange={(e) => setFilterTruck(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
                <option value="">All Vehicles</option>
                {trucks.map((t) => <option key={t.id} value={t.id}>{t.vehicle_number}</option>)}
              </select>
              <select value={filterVendor} onChange={(e) => setFilterVendor(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
                <option value="">All Vendors</option>
                {vendors.map((v) => <option key={v.id} value={v.id}>{v.business_name}</option>)}
              </select>
              <select value={filterTeam} onChange={(e) => setFilterTeam(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
                <option value="">All Teams</option>
                {masters?.teams.map((tm) => <option key={tm.id} value={tm.id}>{tm.name}</option>)}
              </select>
            </div>
          </div>

          {/* Desktop Calendar Grid */}
          {!calendar ? (
            <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-2 animate-pulse">
              <div className="h-5 w-48 bg-slate-200 rounded" />
              <div className="h-24 bg-slate-100 rounded" />
            </div>
          ) : (
            <>
              <div className="hidden md:block bg-white border border-slate-200 rounded-xl overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 border-b text-slate-500 uppercase">
                    <tr>
                      <th className="px-3 py-2.5 sticky left-0 bg-slate-50">Vehicle / Vendor</th>
                      {calendar.days.map((d) => (
                        <th key={d} className="px-2 py-2.5 text-center whitespace-nowrap">{d.slice(5)}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {calendar.vehicles.map((veh) => (
                      <tr key={veh.truck_id} className="hover:bg-slate-50">
                        <td className="px-3 py-2.5 sticky left-0 bg-white">
                          <Link href={`/fleet/${veh.truck_id}`} className="font-bold text-slate-900 hover:text-[#FF5728]">
                            {veh.vehicle_number}
                          </Link>
                          <div className="text-[11px] text-slate-500">{veh.vendor_name} · {veh.team_name || "No Team"}</div>
                        </td>
                        {calendar.days.map((d) => {
                          const cell = veh.cells[d];
                          if (!cell) return <td key={d} className="px-2 py-2.5 text-center text-slate-300">—</td>;
                          return (
                            <td key={d} className="px-1.5 py-2 text-center">
                              <div className={`px-1.5 py-1 rounded text-[10px] font-bold ${STATUS_BADGE[cell.status] || "bg-slate-100"}`}>
                                {cell.status.replace("_", " ")}
                              </div>
                              {cell.daily_km !== null && <div className="text-[10px] text-slate-500 mt-0.5">{cell.daily_km} km</div>}
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Dedicated Mobile Vehicle Cards */}
              <div className="md:hidden space-y-3">
                {calendar.vehicles.map((veh) => {
                  const todayCell = veh.cells[attDate];
                  return (
                    <div key={veh.truck_id} className="bg-white border border-slate-200 rounded-xl p-4 space-y-2">
                      <div className="flex items-center justify-between">
                        <Link href={`/fleet/${veh.truck_id}`} className="font-bold text-slate-900">{veh.vehicle_number}</Link>
                        <span className={`px-2 py-0.5 rounded-full text-[11px] font-bold ${todayCell ? (STATUS_BADGE[todayCell.status] || "bg-slate-100") : "bg-slate-100 text-slate-500"}`}>
                          {todayCell ? todayCell.status : "MISSING"}
                        </span>
                      </div>
                      <div className="text-xs text-slate-500">{veh.vendor_name} · {veh.team_name || "Unassigned"}</div>
                      <div className="flex flex-wrap gap-1 pt-1">
                        {calendar.days.slice(-7).map((d) => {
                          const c = veh.cells[d];
                          return (
                            <span key={d} className={`px-1.5 py-0.5 rounded text-[10px] font-semibold ${c ? (STATUS_BADGE[c.status] || "bg-slate-100") : "bg-slate-100 text-slate-400"}`}>
                              {d.slice(8)}: {c ? c.status.slice(0, 4) : "—"}
                            </span>
                          );
                        })}
                      </div>
                    </div>
                  );
                })}
              </div>
            </>
          )}
        </div>
      )}

      {tab === "trucks" && (
        <div className="space-y-4">
          <div className="flex justify-end">
            <button onClick={() => setShowNewTruck(!showNewTruck)} className="px-3.5 py-2 rounded-lg bg-[#111111] text-white text-xs font-semibold">
              + Onboard Vehicle
            </button>
          </div>
          {showNewTruck && (
            <div className="space-y-3">
              <form onSubmit={createTruck} className="bg-white border border-slate-200 rounded-xl p-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 items-end">
                <div>
                  <label className="block text-xs font-semibold text-slate-600">Vehicle Number *</label>
                  <input required placeholder="KA01XY9900" value={vehNo} onChange={(e) => setVehNo(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm uppercase" />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-600">Vehicle Type</label>
                  <select value={vehType} onChange={(e) => setVehType(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm">
                    {(masters?.configurable_options.vehicle_types || [{ code: "22FT", label: "22FT" }]).map((vt) => (
                      <option key={vt.code} value={vt.code}>{vt.label}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-600">Tonnage Capacity</label>
                  <input type="number" step="0.1" value={tonnage} onChange={(e) => setTonnage(e.target.value)} placeholder="Tonnage" className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
                </div>
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <label className="block text-xs font-semibold text-slate-600">Vendor *</label>
                    <button
                      type="button"
                      onClick={() => setShowInlineVendor(!showInlineVendor)}
                      className="text-[11px] font-semibold text-[#FF5728] hover:underline"
                    >
                      {showInlineVendor ? "Hide Vendor Form" : "+ Create Vendor"}
                    </button>
                  </div>
                  <select required value={vendorId} onChange={(e) => setVendorId(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm">
                    <option value="">-- Select Vendor --</option>
                    {vendors.map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.vendor_code ? `${v.vendor_code} · ${v.business_name}` : v.business_name}
                      </option>
                    ))}
                  </select>
                </div>
                <button type="submit" className="px-4 py-2 rounded-lg bg-[#FF5728] text-white text-xs font-semibold">
                  Save Vehicle
                </button>
              </form>

              {showInlineVendor && (
                <CreateVendorForm
                  submitLabel="Create & Select Vendor"
                  onSuccess={handleInlineVendorCreated}
                  onCancel={() => setShowInlineVendor(false)}
                />
              )}
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {trucks.map((t) => (
              <Link key={t.id} href={`/fleet/${t.id}`} className="bg-white border border-slate-200 rounded-xl p-4 hover:border-[#FF5728] transition block space-y-2">
                <div className="flex items-center justify-between">
                  <span className="font-bold text-slate-900">{t.vehicle_number}</span>
                  <span className="px-2 py-0.5 rounded bg-emerald-100 text-emerald-800 text-[11px] font-semibold">{t.status}</span>
                </div>
                <div className="text-xs text-slate-500">{t.vehicle_type} · {t.tonnage_capacity}T · {t.vendor_name}</div>
                <div className="text-xs text-slate-600">Team: {t.team_name || "Unassigned"} · Odo: {t.current_odometer_km} km</div>
                {t.active_contract && (
                  <div className="text-[11px] bg-slate-50 p-2 rounded-lg text-slate-700">
                    {t.active_contract.contract_code} (v{t.active_contract.version_no}) · {formatINR(t.active_contract.monthly_rent)}/mo
                  </div>
                )}
              </Link>
            ))}
          </div>
        </div>
      )}

      {tab === "rentals" && (
        <div className="space-y-6">
          <div className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
            <div className="px-4 py-3 border-b font-semibold text-sm text-slate-900">Daily Rental & Deduction Ledger</div>
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 border-b text-slate-500 uppercase">
                <tr>
                  <th className="px-3 py-2.5">Date / Vehicle</th>
                  <th className="px-3 py-2.5">Status</th>
                  <th className="px-3 py-2.5">Contract Daily</th>
                  <th className="px-3 py-2.5">Working / Idle</th>
                  <th className="px-3 py-2.5">Deductions (Abs/Maint/Brk)</th>
                  <th className="px-3 py-2.5">Net Payable</th>
                  <th className="px-3 py-2.5">Ops Loss</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {rentals.map((r) => (
                  <tr key={r.id}>
                    <td className="px-3 py-2.5">
                      <div className="font-semibold">{r.vehicle_number}</div>
                      <div className="text-slate-500">{r.attendance_date} · v{r.contract_version_no ?? 1}</div>
                    </td>
                    <td className="px-3 py-2.5 font-semibold">{r.attendance_status}</td>
                    <td className="px-3 py-2.5">{formatINR(r.contractual_daily_rental)}</td>
                    <td className="px-3 py-2.5">{formatINR(r.actual_working_rental)} / {formatINR(r.idle_rental)}</td>
                    <td className="px-3 py-2.5 text-rose-700">
                      {formatINR(r.absent_deduction + r.maintenance_deduction + r.breakdown_deduction)}
                    </td>
                    <td className="px-3 py-2.5 font-bold text-emerald-700">{formatINR(r.net_vendor_payable)}</td>
                    <td className="px-3 py-2.5 text-amber-700">{formatINR(r.operational_loss)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
            <div className="px-4 py-3 border-b font-semibold text-sm text-slate-900">Vendor Debit Notes ({debitNotes.length})</div>
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 border-b text-slate-500 uppercase">
                <tr>
                  <th className="px-3 py-2.5">Debit Note</th>
                  <th className="px-3 py-2.5">Vehicle / Date</th>
                  <th className="px-3 py-2.5">Reason</th>
                  <th className="px-3 py-2.5">Amount</th>
                  <th className="px-3 py-2.5">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {debitNotes.map((d) => (
                  <tr key={d.id}>
                    <td className="px-3 py-2.5 font-mono font-bold">{d.debit_note_code}</td>
                    <td className="px-3 py-2.5">{d.vehicle_number} · {d.attendance_date}</td>
                    <td className="px-3 py-2.5">{d.reason_type} — {d.description}</td>
                    <td className="px-3 py-2.5 font-bold text-rose-700">{formatINR(d.amount)}</td>
                    <td className="px-3 py-2.5">{d.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
