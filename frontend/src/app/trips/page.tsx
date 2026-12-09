"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { apiFetch, formatINR } from "@/lib/api";

interface TripRow {
  id: string;
  trip_code: string;
  trip_type: string;
  booking_date: string;
  vehicle_number: string;
  vendor_name: string;
  customer_name: string | null;
  team_name: string;
  load_arranger_name: string;
  origin_location: string;
  destination_location: string;
  expected_distance_km: number | null;
  total_km: number | null;
  expected_revenue_amt: number;
  payment_terms: string;
  collection_owner_party: string;
  expected_arrival_at: string | null;
  current_lifecycle_step: number;
  operational_status: string;
  verification_status: string;
  financial_status: string;
}

interface Bootstrap {
  employees: Array<{ id: string; full_name: string }>;
  customers: Array<{ id: string; name: string }>;
  drivers: Array<{ id: string; full_name: string }>;
  teams: Array<{ id: string; name: string }>;
  configurable_options: {
    payment_terms: Array<{ code: string; label: string }>;
    collection_owners: Array<{ code: string; label: string }>;
  };
}

interface TruckOption {
  id: string;
  vehicle_number: string;
}

export default function TripsPage() {
  const [trips, setTrips] = useState<TripRow[]>([]);
  const [trucks, setTrucks] = useState<TruckOption[]>([]);
  const [masters, setMasters] = useState<Bootstrap | null>(null);
  const [showCreate, setShowCreate] = useState(false);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  // Form fields
  const [tripType, setTripType] = useState("CUSTOMER_DELIVERY");
  const [truckId, setTruckId] = useState("");
  const [customerId, setCustomerId] = useState("");
  const [driverId, setDriverId] = useState("");
  const [arrangerId, setArrangerId] = useState("");
  const [teamId, setTeamId] = useState("");
  const [origin, setOrigin] = useState("Bengaluru Central Hub");
  const [dest, setDest] = useState("Hyderabad Distribution Hub");
  const [cargo, setCargo] = useState("Fresh Produce Crates");
  const [tonnage, setTonnage] = useState("8.5");
  const [expectedDist, setExpectedDist] = useState("570");
  const [startKm, setStartKm] = useState("45820");
  const [revenue, setRevenue] = useState("32000");
  const [payTerms, setPayTerms] = useState("BILL_TO_PAY");
  const [colParty, setColParty] = useState("COMPANY");

  async function loadAll() {
    const [tr, tk, ms] = await Promise.all([
      apiFetch<TripRow[]>("/trips"),
      apiFetch<TruckOption[]>("/trucks"),
      apiFetch<Bootstrap>("/masters/bootstrap"),
    ]);
    setTrips(tr);
    setTrucks(tk);
    setMasters(ms);
    if (tk.length && !truckId) setTruckId(tk[0].id);
    if (ms.customers.length && !customerId) setCustomerId(ms.customers[0].id);
    if (ms.drivers.length && !driverId) setDriverId(ms.drivers[0].id);
    if (ms.employees.length && !arrangerId) setArrangerId(ms.employees[0].id);
    if (ms.teams.length && !teamId) setTeamId(ms.teams[0].id);
  }

  useEffect(() => {
    loadAll().catch((e) => setErr(e.message));
  }, []);

  async function createTrip(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    try {
      const res = await apiFetch<{ trip_code: string; expected_arrival_at: string | null }>("/trips", {
        method: "POST",
        body: JSON.stringify({
          trip_type: tripType,
          booking_date: new Date().toISOString().slice(0, 10),
          truck_id: truckId,
          customer_id: customerId || null,
          primary_driver_id: driverId || null,
          load_arranger_emp_id: arrangerId || null,
          responsible_emp_id: arrangerId || null,
          team_id: teamId || null,
          origin_location: origin,
          destination_location: dest,
          cargo_product: cargo,
          load_description: cargo,
          tonnage: tonnage ? Number(tonnage) : null,
          expected_distance_km: expectedDist ? Number(expectedDist) : null,
          starting_km: startKm ? Number(startKm) : null,
          expected_revenue_amt: Number(revenue || 0),
          payment_terms: payTerms,
          collection_owner_party: colParty,
        }),
      });
      setShowCreate(false);
      setMsg(`Trip ${res.trip_code} created with pinned SLA version.`);
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to create trip");
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Trip Transaction Recorder</h1>
          <p className="text-sm text-slate-500">13-step operational lifecycle, SLA pinning, payment terms & collection ownership</p>
        </div>
        <button
          onClick={() => setShowCreate(!showCreate)}
          className="px-4 py-2 rounded-lg bg-[#111111] text-white text-xs font-semibold hover:bg-slate-800"
        >
          + Create Trip
        </button>
      </div>

      {msg && <div className="bg-emerald-50 border border-emerald-200 text-emerald-800 px-4 py-2.5 rounded-lg text-sm">{msg}</div>}
      {err && <div className="bg-rose-50 border border-rose-200 text-rose-700 px-4 py-2.5 rounded-lg text-sm">{err}</div>}

      {showCreate && (
        <form onSubmit={createTrip} className="bg-white border border-slate-200 rounded-xl p-5 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 items-end">
          <div>
            <label className="block text-xs font-semibold text-slate-600">Vehicle</label>
            <select value={truckId} onChange={(e) => setTruckId(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm">
              {trucks.map((t) => <option key={t.id} value={t.id}>{t.vehicle_number}</option>)}
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Driver</label>
            <select value={driverId} onChange={(e) => setDriverId(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm">
              {masters?.drivers.map((d) => <option key={d.id} value={d.id}>{d.full_name}</option>)}
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Load Arranger (Employee)</label>
            <select value={arrangerId} onChange={(e) => setArrangerId(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm">
              {masters?.employees.map((em) => <option key={em.id} value={em.id}>{em.full_name}</option>)}
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Responsible Team</label>
            <select value={teamId} onChange={(e) => setTeamId(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm">
              {masters?.teams.map((tm) => <option key={tm.id} value={tm.id}>{tm.name}</option>)}
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Origin / Loading Point</label>
            <input required value={origin} onChange={(e) => setOrigin(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Destination / Unloading Point</label>
            <input required value={dest} onChange={(e) => setDest(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Expected Distance (KM)</label>
            <input type="number" required value={expectedDist} onChange={(e) => setExpectedDist(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Starting Odometer (KM)</label>
            <input type="number" value={startKm} onChange={(e) => setStartKm(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Load Description & Tonnage</label>
            <div className="flex gap-1.5 mt-1">
              <input value={cargo} onChange={(e) => setCargo(e.target.value)} className="w-2/3 rounded-lg border border-slate-300 px-2.5 py-2 text-sm" />
              <input type="number" step="0.1" value={tonnage} onChange={(e) => setTonnage(e.target.value)} placeholder="T" className="w-1/3 rounded-lg border border-slate-300 px-2 py-2 text-sm" />
            </div>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Freight Amount (₹)</label>
            <input type="number" value={revenue} onChange={(e) => setRevenue(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Payment Terms</label>
            <select value={payTerms} onChange={(e) => setPayTerms(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm">
              {(masters?.configurable_options.payment_terms || [{ code: "BILL_TO_PAY", label: "Bill To Pay" }]).map((pt) => (
                <option key={pt.code} value={pt.code}>{pt.label}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Collection Owner</label>
            <select value={colParty} onChange={(e) => setColParty(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm">
              {(masters?.configurable_options.collection_owners || [{ code: "COMPANY", label: "Company" }]).map((co) => (
                <option key={co.code} value={co.code}>{co.label}</option>
              ))}
            </select>
          </div>
          <div className="sm:col-span-2 lg:col-span-4 flex justify-end">
            <button type="submit" className="px-5 py-2.5 rounded-lg bg-[#FF5728] text-white text-xs font-semibold hover:opacity-90">
              Create Trip & Pin SLA Config
            </button>
          </div>
        </form>
      )}

      {/* Desktop Table */}
      <div className="hidden md:block bg-white border border-slate-200 rounded-xl overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-50 border-b text-xs uppercase text-slate-500">
            <tr>
              <th className="px-4 py-3">Trip / Date</th>
              <th className="px-4 py-3">Vehicle & Team</th>
              <th className="px-4 py-3">Corridor & Dist</th>
              <th className="px-4 py-3">Freight & Terms</th>
              <th className="px-4 py-3">Step / Status</th>
              <th className="px-4 py-3"></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {trips.map((tr) => (
              <tr key={tr.id} className="hover:bg-slate-50">
                <td className="px-4 py-3">
                  <div className="font-mono text-xs font-bold text-slate-900">{tr.trip_code}</div>
                  <div className="text-[11px] text-slate-500">{tr.booking_date} · {tr.load_arranger_name || "—"}</div>
                </td>
                <td className="px-4 py-3">
                  <div className="font-semibold text-slate-900">{tr.vehicle_number}</div>
                  <div className="text-xs text-slate-500">{tr.team_name || tr.vendor_name}</div>
                </td>
                <td className="px-4 py-3 text-xs">
                  <div>{tr.origin_location} → {tr.destination_location}</div>
                  <div className="text-slate-500">Exp: {tr.expected_distance_km ?? "—"} km · Act: {tr.total_km ?? "—"} km</div>
                </td>
                <td className="px-4 py-3 text-xs">
                  <div className="font-bold text-slate-900">{formatINR(tr.expected_revenue_amt)}</div>
                  <div className="text-slate-500">{tr.payment_terms} · {tr.collection_owner_party}</div>
                </td>
                <td className="px-4 py-3 text-xs">
                  <span className="px-2 py-0.5 rounded bg-sky-100 text-sky-800 font-semibold">
                    Step {tr.current_lifecycle_step}/13 · {tr.operational_status}
                  </span>
                </td>
                <td className="px-4 py-3 text-right">
                  <Link href={`/trips/${tr.id}`} className="text-xs font-semibold text-[#FF5728] hover:underline">
                    Open →
                  </Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Dedicated Mobile Cards */}
      <div className="md:hidden space-y-3">
        {trips.map((tr) => (
          <Link key={tr.id} href={`/trips/${tr.id}`} className="block bg-white border border-slate-200 rounded-xl p-4 space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-mono text-xs font-bold text-slate-900">{tr.trip_code}</span>
              <span className="px-2 py-0.5 rounded-full text-[11px] font-bold bg-sky-100 text-sky-800">
                {tr.current_lifecycle_step}/13 · {tr.operational_status}
              </span>
            </div>
            <div className="text-sm font-semibold text-slate-800">{tr.origin_location} → {tr.destination_location}</div>
            <div className="text-xs text-slate-500 flex justify-between">
              <span>{tr.vehicle_number} · {tr.payment_terms}</span>
              <span className="font-bold text-slate-900">{formatINR(tr.expected_revenue_amt)}</span>
            </div>
          </Link>
        ))}
      </div>
    </div>
  );
}
