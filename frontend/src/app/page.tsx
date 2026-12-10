"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AlertTriangle, ArrowRight, CheckCircle2, Clock, Truck } from "lucide-react";
import { apiFetch, formatINR } from "@/lib/api";

interface DashboardSummary {
  date: string;
  fleet_status: Record<string, number>;
  queue_totals: Record<string, number>;
  pending_central_ops_trips: number;
  financially_open_trips: number;
  open_exceptions: Array<{
    id: string;
    exception_code: string;
    exception_type: string;
    severity: string;
    ageing_days: number;
    status: string;
    details: Record<string, unknown>;
  }>;
}

interface TaskItem {
  type: string;
  title: string;
  subtitle: string;
  link: string;
  priority: string;
}

function DashboardSkeleton() {
  return (
    <div className="space-y-6 animate-pulse" aria-busy="true" aria-label="Loading Fleet Control Tower">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
        <div className="space-y-2">
          <div className="h-7 w-56 bg-slate-200 rounded" />
          <div className="h-4 w-80 bg-slate-200 rounded" />
        </div>
        <div className="flex gap-2">
          <div className="h-9 w-28 bg-slate-200 rounded-lg" />
          <div className="h-9 w-32 bg-slate-200 rounded-lg" />
        </div>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3">
        {Array.from({ length: 7 }).map((_, i) => (
          <div key={i} className="bg-white border border-slate-200 rounded-xl p-3.5 h-20 space-y-2">
            <div className="h-3 w-16 bg-slate-200 rounded" />
            <div className="h-7 w-10 bg-slate-200 rounded" />
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {Array.from({ length: 4 }).map((_, i) => (
          <div key={i} className="bg-white border border-slate-200 rounded-xl p-4 h-24 space-y-2">
            <div className="h-3 w-32 bg-slate-200 rounded" />
            <div className="h-6 w-24 bg-slate-200 rounded" />
            <div className="h-3 w-40 bg-slate-100 rounded" />
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white border border-slate-200 rounded-xl p-5 h-44" />
        <div className="bg-white border border-slate-200 rounded-xl p-5 h-44" />
      </div>
    </div>
  );
}

export default function DashboardPage() {
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [tasks, setTasks] = useState<TaskItem[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    apiFetch<DashboardSummary>("/dashboard/summary")
      .then((s) => {
        if (!cancelled) setSummary(s);
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : "Failed to load dashboard");
      });

    apiFetch<{ tasks: TaskItem[] }>("/me/tasks")
      .then((t) => {
        if (!cancelled) setTasks(t.tasks);
      })
      .catch(() => {
        if (!cancelled) setTasks([]);
      });

    return () => {
      cancelled = true;
    };
  }, []);

  if (error) {
    return <div className="bg-rose-50 border border-rose-200 text-rose-700 p-4 rounded-xl text-sm">{error}</div>;
  }

  if (!summary) {
    return <DashboardSkeleton />;
  }

  const fs = summary.fleet_status;
  const qt = summary.queue_totals;

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Fleet Control Tower</h1>
          <p className="text-sm text-slate-500">Live operational status, task accountability, and financial exposure ({summary.date})</p>
        </div>
        <div className="flex gap-2">
          <Link href="/trips" className="px-3 py-2 rounded-lg bg-slate-900 text-white text-xs font-semibold hover:bg-slate-800">
            + Trip Register
          </Link>
          <Link href="/expenses" className="px-3 py-2 rounded-lg bg-emerald-600 text-white text-xs font-semibold hover:bg-emerald-700">
            + Record Expense
          </Link>
        </div>
      </div>

      {/* Live Fleet Status Strip */}
      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3">
        {[
          { label: "Total Fleet", val: fs.total_trucks, tone: "bg-white border-slate-200 text-slate-900" },
          { label: "Working", val: fs.PRESENT_WORKING, tone: "bg-emerald-50 border-emerald-200 text-emerald-800" },
          { label: "Present – Idle", val: fs.PRESENT_IDLE, tone: "bg-amber-50 border-amber-200 text-amber-800" },
          { label: "Absent", val: fs.ABSENT, tone: "bg-rose-50 border-rose-200 text-rose-800" },
          { label: "Maintenance", val: fs.MAINTENANCE + fs.BREAKDOWN, tone: "bg-orange-50 border-orange-200 text-orange-800" },
          { label: "Standby", val: fs.STANDBY, tone: "bg-sky-50 border-sky-200 text-sky-800" },
          { label: "Missing Att.", val: fs.MISSING_ATTENDANCE, tone: "bg-slate-100 border-slate-300 text-slate-700" },
        ].map((card) => (
          <div key={card.label} className={`border rounded-xl p-3.5 ${card.tone}`}>
            <div className="text-xs font-medium opacity-80">{card.label}</div>
            <div className="text-2xl font-bold mt-1">{card.val}</div>
          </div>
        ))}
      </div>

      {/* Financial Control Snapshot */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <Link href="/accounts" className="bg-white border border-slate-200 rounded-xl p-4 hover:border-slate-300 transition">
          <div className="text-xs font-semibold text-slate-500 uppercase">Vendor Payables Open</div>
          <div className="text-xl font-bold text-slate-900 mt-1">{formatINR(qt.VENDOR_PAYABLE)}</div>
          <div className="text-xs text-slate-500 mt-1">Rent, extra KM & vendor-paid expenses</div>
        </Link>
        <Link href="/accounts" className="bg-white border border-slate-200 rounded-xl p-4 hover:border-slate-300 transition">
          <div className="text-xs font-semibold text-slate-500 uppercase">Driver / Emp Reimbursements</div>
          <div className="text-xl font-bold text-amber-700 mt-1">{formatINR(qt.REIMBURSEMENT)}</div>
          <div className="text-xs text-slate-500 mt-1">Verified out-of-pocket claims</div>
        </Link>
        <Link href="/accounts" className="bg-white border border-slate-200 rounded-xl p-4 hover:border-slate-300 transition">
          <div className="text-xs font-semibold text-slate-500 uppercase">Customer Receivables</div>
          <div className="text-xl font-bold text-emerald-700 mt-1">{formatINR(qt.CUSTOMER_RECEIVABLE)}</div>
          <div className="text-xs text-slate-500 mt-1">Pending trip collections</div>
        </Link>
        <Link href="/central-ops" className="bg-white border border-slate-200 rounded-xl p-4 hover:border-slate-300 transition">
          <div className="text-xs font-semibold text-slate-500 uppercase">Verification & Closure</div>
          <div className="text-xl font-bold text-indigo-700 mt-1">
            {summary.pending_central_ops_trips} Ops / {summary.financially_open_trips} Open
          </div>
          <div className="text-xs text-slate-500 mt-1">Central Ops queue vs Financially open trips</div>
        </Link>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Personalized Task Queue */}
        <div className="bg-white border border-slate-200 rounded-xl p-5">
          <div className="flex items-center justify-between mb-4">
            <h2 className="font-semibold text-slate-900 flex items-center gap-2">
              <Clock className="w-4 h-4 text-emerald-600" />
              My Action Queue ({tasks ? tasks.length : "…"})
            </h2>
          </div>
          {tasks === null ? (
            <div className="space-y-2 animate-pulse py-2">
              <div className="h-12 bg-slate-100 rounded-lg" />
              <div className="h-12 bg-slate-100 rounded-lg" />
            </div>
          ) : tasks.length === 0 ? (
            <div className="text-sm text-slate-500 flex items-center gap-2 py-6">
              <CheckCircle2 className="w-4 h-4 text-emerald-600" /> No pending tasks assigned to your account.
            </div>
          ) : (
            <div className="space-y-2.5">
              {tasks.map((t, idx) => (
                <Link
                  key={idx}
                  href={t.link}
                  className="flex items-center justify-between p-3 rounded-lg border border-slate-200 hover:border-emerald-500 hover:bg-emerald-50/30 transition"
                >
                  <div>
                    <div className="text-sm font-semibold text-slate-800">{t.title}</div>
                    <div className="text-xs text-slate-500">{t.subtitle}</div>
                  </div>
                  <ArrowRight className="w-4 h-4 text-slate-400" />
                </Link>
              ))}
            </div>
          )}
        </div>

        {/* Operational Exceptions & Idle Ageing */}
        <div className="bg-white border border-slate-200 rounded-xl p-5">
          <div className="flex items-center justify-between mb-4">
            <h2 className="font-semibold text-slate-900 flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 text-amber-600" />
              Live Exceptions & Idle Ageing ({summary.open_exceptions.length})
            </h2>
            <Link href="/fleet" className="text-xs font-semibold text-emerald-700 hover:underline">
              Open Fleet Register
            </Link>
          </div>
          {summary.open_exceptions.length === 0 ? (
            <div className="text-sm text-slate-500 py-6">No open operational exceptions.</div>
          ) : (
            <div className="space-y-2.5">
              {summary.open_exceptions.map((ex) => (
                <div key={ex.id} className="p-3 rounded-lg border border-amber-200 bg-amber-50/50 flex items-start justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-mono font-semibold text-slate-700">{ex.exception_code}</span>
                      <span className="px-2 py-0.5 text-[10px] font-bold rounded bg-amber-200 text-amber-900">
                        {ex.severity} · {ex.ageing_days}d
                      </span>
                    </div>
                    <div className="text-sm font-medium text-slate-800 mt-1">
                      <Truck className="w-3.5 h-3.5 inline mr-1" />
                      {String(ex.details?.vehicle_number || ex.exception_type)} — {String(ex.details?.reason || ex.exception_type)}
                    </div>
                  </div>
                  <span className="text-[11px] font-semibold text-amber-800">{ex.status}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
