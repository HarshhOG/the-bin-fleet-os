"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AlertCircle, Clock, Truck } from "lucide-react";
import { apiFetch } from "@/lib/api";

interface SLADashboard {
  summary: {
    in_transit_count: number;
    delayed_vehicles_count: number;
    loading_sla_breached: number;
    unloading_sla_breached: number;
    next_load_sla_breached: number;
    transit_sla_breached: number;
  };
  in_transit_trips: Array<{
    trip_id: string;
    trip_code: string;
    vehicle_number: string;
    origin_location: string;
    destination_location: string;
    expected_distance_km: number | null;
    expected_arrival_at: string | null;
    last_known_location: string | null;
    responsible_employee: string;
    team_name: string;
    is_delayed: boolean;
  }>;
  breaches: Array<{
    id: string;
    breach_code: string;
    trip_id: string;
    trip_code: string;
    vehicle_number: string;
    breach_type: string;
    expected_by_at: string;
    actual_at: string | null;
    hours_delayed: number;
    responsible_employee: string;
    team_name: string;
    status: string;
  }>;
}

export default function SLADashboardPage() {
  const [data, setData] = useState<SLADashboard | null>(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    apiFetch<SLADashboard>("/sla/dashboard")
      .then(setData)
      .catch((e) => setErr(e.message));
  }, []);

  if (err) return <div className="bg-rose-50 border border-rose-200 text-rose-700 p-4 rounded-xl text-sm">{err}</div>;
  if (!data) return <div className="text-sm text-slate-500">Evaluating live SLA benchmarks...</div>;

  const s = data.summary;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">SLA Monitoring Control Tower</h1>
        <p className="text-sm text-slate-500">Real-time ETA tracking, cut-off SLA evaluation, next-load alerts & historical breach audit</p>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
        {[
          { label: "In Transit", val: s.in_transit_count, cls: "bg-sky-50 border-sky-200 text-sky-900" },
          { label: "Delayed Vehicles", val: s.delayed_vehicles_count, cls: "bg-rose-50 border-rose-200 text-rose-900" },
          { label: "Loading Breaches", val: s.loading_sla_breached, cls: "bg-amber-50 border-amber-200 text-amber-900" },
          { label: "Unloading Breaches", val: s.unloading_sla_breached, cls: "bg-orange-50 border-orange-200 text-orange-900" },
          { label: "Next-Load Breaches", val: s.next_load_sla_breached, cls: "bg-purple-50 border-purple-200 text-purple-900" },
          { label: "Transit Breaches", val: s.transit_sla_breached, cls: "bg-rose-100 border-rose-300 text-rose-900" },
        ].map((k) => (
          <div key={k.label} className={`border rounded-xl p-3.5 ${k.cls}`}>
            <div className="text-xs font-medium opacity-80">{k.label}</div>
            <div className="text-2xl font-bold mt-1">{k.val}</div>
          </div>
        ))}
      </div>

      {/* Active In-Transit Vehicles */}
      <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-3">
        <h2 className="font-semibold text-slate-900 flex items-center gap-2">
          <Truck className="w-4 h-4 text-[#FF5728]" />
          Active Trips & Expected Arrival ({data.in_transit_trips.length})
        </h2>
        {data.in_transit_trips.length === 0 ? (
          <div className="text-sm text-slate-500 py-4">No active in-transit trips currently.</div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {data.in_transit_trips.map((tr) => (
              <Link
                key={tr.trip_id}
                href={`/trips/${tr.trip_id}`}
                className={`block p-4 rounded-xl border transition ${
                  tr.is_delayed ? "border-rose-300 bg-rose-50/40" : "border-slate-200 hover:border-slate-400"
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs font-bold text-slate-900">{tr.trip_code} · {tr.vehicle_number}</span>
                  <span className={`px-2 py-0.5 rounded-full text-[11px] font-bold ${tr.is_delayed ? "bg-rose-600 text-white" : "bg-emerald-100 text-emerald-800"}`}>
                    {tr.is_delayed ? "DELAYED" : "ON TIME"}
                  </span>
                </div>
                <div className="text-sm font-medium text-slate-800 mt-1">{tr.origin_location} → {tr.destination_location}</div>
                <div className="text-xs text-slate-500 mt-1">
                  ETA: {tr.expected_arrival_at ? new Date(tr.expected_arrival_at).toLocaleString() : "Pending KM/Dispatch"} · Last Loc: {tr.last_known_location || "—"}
                </div>
                <div className="text-[11px] text-slate-500 mt-1">
                  Owner: {tr.responsible_employee || "—"} · Team: {tr.team_name || "—"}
                </div>
              </Link>
            ))}
          </div>
        )}
      </div>

      {/* SLA Breaches Log */}
      <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-3">
        <h2 className="font-semibold text-slate-900 flex items-center gap-2">
          <AlertCircle className="w-4 h-4 text-rose-600" />
          SLA Breach Register ({data.breaches.length})
        </h2>
        {data.breaches.length === 0 ? (
          <div className="text-sm text-slate-500 py-4 flex items-center gap-2">
            <Clock className="w-4 h-4 text-emerald-600" /> All monitored trips are within SLA benchmarks.
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {data.breaches.map((b) => (
              <Link key={b.id} href={`/trips/${b.trip_id}`} className="p-3.5 rounded-xl border border-rose-200 bg-rose-50/30 block">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs font-bold text-slate-900">{b.breach_code} · {b.breach_type}</span>
                  <span className="px-2 py-0.5 rounded bg-rose-600 text-white text-[11px] font-bold">
                    +{b.hours_delayed}h delayed
                  </span>
                </div>
                <div className="text-xs font-semibold text-slate-800 mt-1">{b.trip_code} ({b.vehicle_number})</div>
                <div className="text-[11px] text-slate-500 mt-0.5">
                  Expected: {new Date(b.expected_by_at).toLocaleString()} · Owner: {b.responsible_employee || "—"} ({b.team_name || "—"})
                </div>
              </Link>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
