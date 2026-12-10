"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  AlertTriangle,
  Building2,
  Clock3,
  LayoutDashboard,
  LogOut,
  Menu,
  Receipt,
  Route,
  Settings,
  ShieldCheck,
  Truck,
  Wallet,
  X,
} from "lucide-react";
import { apiFetch, clearSession, getValidatedSession, SessionUser } from "@/lib/api";

interface IdleAlertItem {
  id: string;
  incident_code: string;
  vehicle_number: string;
  team_name: string;
  responsible_employee_name: string;
  duration_hours: number;
  threshold_hours_snapshot: number;
  alert_status: string;
}

interface IdleReasonOpt {
  code: string;
  label: string;
  requires_description: boolean;
}

const NAV_ITEMS = [
  { href: "/", label: "Control Tower", icon: LayoutDashboard },
  { href: "/fleet", label: "Fleet & Calendar", icon: Truck },
  { href: "/trips", label: "Trip Lifecycle", icon: Route },
  { href: "/sla", label: "SLA Monitor", icon: Clock3 },
  { href: "/expenses", label: "Expenses & Recon", icon: Receipt },
  { href: "/central-ops", label: "Central Ops", icon: ShieldCheck },
  { href: "/vendors", label: "Ledgers & Statements", icon: Building2 },
  { href: "/accounts", label: "Accounts Control", icon: Wallet },
  { href: "/admin", label: "Admin Settings", icon: Settings, adminOnly: true },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [user, setUser] = useState<SessionUser | null>(null);
  const [sessionKey, setSessionKey] = useState("");
  const [ready, setReady] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);

  // Idle accountability popup state
  const [openAlerts, setOpenAlerts] = useState<IdleAlertItem[]>([]);
  const [idleReasons, setIdleReasons] = useState<IdleReasonOpt[]>([]);
  const [selectedReason, setSelectedReason] = useState("");
  const [reasonDesc, setReasonDesc] = useState("");
  const [popupErr, setPopupErr] = useState("");
  const [submittingReason, setSubmittingReason] = useState(false);

  useEffect(() => {
    setMobileOpen(false);
    if (pathname.startsWith("/login")) {
      setReady(true);
      return;
    }

    function syncValidatedSession() {
      const validated = getValidatedSession();
      if (!validated) {
        setUser(null);
        setSessionKey("");
        setOpenAlerts([]);
        setIdleReasons([]);
        setReady(false);
        router.replace("/login");
        return;
      }
      setUser((prev) =>
        prev && prev.id === validated.user.id && prev.tenant_id === validated.user.tenant_id
          ? prev
          : validated.user,
      );
      setSessionKey((prev) => (prev === validated.scopeKey ? prev : validated.scopeKey));
      setReady(true);
    }

    syncValidatedSession();
    window.addEventListener("focus", syncValidatedSession);
    return () => window.removeEventListener("focus", syncValidatedSession);
  }, [pathname, router]);

  useEffect(() => {
    if (!ready || !sessionKey || pathname.startsWith("/login")) return;
    if (user?.roles.includes("VENDOR")) return;

    let cancelled = false;
    Promise.all([
      apiFetch<IdleAlertItem[]>("/attendance/idle-alerts?status=OPEN").catch(() => []),
      apiFetch<{ configurable_options?: { idle_reasons?: IdleReasonOpt[] } }>("/masters/bootstrap").catch(() => null),
    ]).then(([alerts, boot]) => {
      if (cancelled) return;
      setOpenAlerts(alerts);
      const reasons = boot?.configurable_options?.idle_reasons || [];
      setIdleReasons(reasons);
      if (reasons.length) {
        setSelectedReason((prev) => prev || reasons[0].code);
      }
    });

    return () => {
      cancelled = true;
    };
  }, [ready, sessionKey]);

  async function submitPopupIdleReason(e: React.FormEvent) {
    e.preventDefault();
    if (!openAlerts.length) return;
    setPopupErr("");
    setSubmittingReason(true);
    try {
      const activeAlert = openAlerts[0];
      await apiFetch(`/attendance/idle-alerts/${activeAlert.id}/submit-reason`, {
        method: "POST",
        body: JSON.stringify({
          reason_code: selectedReason,
          description: reasonDesc || null,
        }),
      });
      setReasonDesc("");
      const remaining = openAlerts.slice(1);
      setOpenAlerts(remaining);
    } catch (err) {
      setPopupErr(err instanceof Error ? err.message : "Failed to submit idle reason");
    } finally {
      setSubmittingReason(false);
    }
  }

  if (pathname.startsWith("/login")) {
    return <>{children}</>;
  }

  if (!ready || !user || !sessionKey) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[#F8FAFC] text-sm text-slate-500">
        Verifying session...
      </div>
    );
  }

  const isAdmin = Boolean(user.roles.some((r) => ["SUPER_ADMIN", "ADMIN", "TENANT_ADMIN"].includes(r)));
  const visibleNav = NAV_ITEMS.filter((item) => !item.adminOnly || isAdmin);
  const currentReasonObj = idleReasons.find((r) => r.code === selectedReason);
  const activeIdleAlert = openAlerts[0] || null;

  return (
    <div className="min-h-screen flex flex-col md:flex-row bg-[#F8FAFC]">
      {/* Mobile Top Header */}
      <header className="md:hidden bg-[#111111] text-white px-4 py-3 flex items-center justify-between sticky top-0 z-30">
        <div>
          <div className="font-bold tracking-wider text-sm flex items-center gap-2">
            <span className="inline-block w-2 h-2 rounded-full bg-[#FF5728]" />
            THE BIN FLEET OS
          </div>
          <div className="text-[10px] tracking-widest text-slate-400">QUESTION. SIMPLIFY. BUILD.</div>
        </div>
        <div className="flex items-center gap-2">
          {openAlerts.length > 0 && (
            <span className="px-2 py-0.5 rounded-full bg-amber-500 text-slate-950 text-[11px] font-bold">
              {openAlerts.length} Idle
            </span>
          )}
          <button
            onClick={() => setMobileOpen(!mobileOpen)}
            aria-label="Toggle Menu"
            className="p-2 rounded-lg bg-slate-800 text-white"
          >
            {mobileOpen ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
          </button>
        </div>
      </header>

      {/* Sidebar (Desktop always visible, Mobile slide-down) */}
      <aside
        className={`${
          mobileOpen ? "block" : "hidden"
        } md:flex w-full md:w-64 bg-[#111111] text-slate-100 flex-col shrink-0 z-20`}
      >
        <div className="hidden md:block px-5 py-5 border-b border-slate-800">
          <div className="flex items-center gap-2">
            <span className="w-2.5 h-2.5 rounded-full bg-[#FF5728]" />
            <span className="font-bold tracking-wider text-sm">THE BIN FLEET OS</span>
          </div>
          <p className="text-[10px] tracking-[0.16em] text-slate-400 mt-1 uppercase">Question. Simplify. Build.</p>
          <p className="text-xs text-slate-400 mt-2 truncate">{user.tenant_name}</p>
        </div>

        <nav className="flex-1 p-3 space-y-1">
          {visibleNav.map((item) => {
            const Icon = item.icon;
            const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                onClick={() => setMobileOpen(false)}
                className={`flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-sm font-medium transition ${
                  active
                    ? "bg-[#FF5728] text-white shadow-sm"
                    : "text-slate-300 hover:bg-slate-800 hover:text-white"
                }`}
              >
                <Icon className="w-4 h-4 shrink-0" />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="p-4 border-t border-slate-800 flex items-center justify-between gap-2">
          <div className="min-w-0">
            <div className="text-sm font-semibold truncate">{user.full_name}</div>
            <div className="text-[11px] text-slate-400 truncate">{user.roles.join(", ")}</div>
          </div>
          <button
            onClick={() => {
              clearSession();
              setUser(null);
              setSessionKey("");
              setOpenAlerts([]);
              setIdleReasons([]);
              setReady(false);
              router.replace("/login");
            }}
            title="Sign out"
            className="p-2 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800"
          >
            <LogOut className="w-4 h-4" />
          </button>
        </div>
      </aside>

      <main className="flex-1 min-w-0 p-4 md:p-6 lg:p-8 pb-20 md:pb-8">{children}</main>

      {/* Mobile Bottom Quick Bar */}
      <nav className="md:hidden fixed bottom-0 inset-x-0 bg-white border-t border-slate-200 flex justify-around py-2 z-20 text-[11px] font-semibold">
        <Link href="/" className="flex flex-col items-center gap-0.5 text-slate-700">
          <LayoutDashboard className="w-4 h-4" />
          <span>Home</span>
        </Link>
        <Link href="/fleet" className="flex flex-col items-center gap-0.5 text-slate-700">
          <Truck className="w-4 h-4" />
          <span>Attendance</span>
        </Link>
        <Link href="/trips" className="flex flex-col items-center gap-0.5 text-slate-700">
          <Route className="w-4 h-4" />
          <span>Trips</span>
        </Link>
        <Link href="/expenses" className="flex flex-col items-center gap-0.5 text-slate-700">
          <Receipt className="w-4 h-4" />
          <span>Expenses</span>
        </Link>
        <Link href="/vendors" className="flex flex-col items-center gap-0.5 text-slate-700">
          <Building2 className="w-4 h-4" />
          <span>Ledgers</span>
        </Link>
      </nav>

      {/* Mandatory Idle Accountability Notification Popup */}
      {activeIdleAlert && (
        <div className="fixed inset-0 z-50 bg-slate-950/60 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="w-full max-w-md bg-white rounded-2xl shadow-2xl border border-amber-300 p-5 space-y-4">
            <div className="flex items-start gap-3">
              <div className="p-2 rounded-xl bg-amber-100 text-amber-700 shrink-0">
                <AlertTriangle className="w-5 h-5" />
              </div>
              <div>
                <div className="text-xs font-bold uppercase tracking-wider text-amber-700">
                  Idle Vehicle Alert ({openAlerts.length} Pending)
                </div>
                <h3 className="text-lg font-bold text-slate-900 mt-0.5">
                  {activeIdleAlert.vehicle_number} Idle for {activeIdleAlert.duration_hours}h
                </h3>
                <p className="text-xs text-slate-600 mt-1">
                  Threshold: {activeIdleAlert.threshold_hours_snapshot}h · Team: {activeIdleAlert.team_name || "Unassigned"} · Owner: {activeIdleAlert.responsible_employee_name || "Unassigned"}
                </p>
              </div>
            </div>

            <form onSubmit={submitPopupIdleReason} className="space-y-3">
              <div>
                <label className="block text-xs font-semibold text-slate-700">Select Idle Reason (Mandatory)</label>
                <select
                  value={selectedReason}
                  onChange={(e) => setSelectedReason(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                >
                  {idleReasons.map((r) => (
                    <option key={r.code} value={r.code}>
                      {r.label}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-700">
                  Description {currentReasonObj?.requires_description ? "(Required for Other)" : "(Optional)"}
                </label>
                <textarea
                  rows={2}
                  required={Boolean(currentReasonObj?.requires_description)}
                  value={reasonDesc}
                  onChange={(e) => setReasonDesc(e.target.value)}
                  placeholder="Explain why the vehicle remained idle..."
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>

              {popupErr && <div className="text-xs text-rose-600 bg-rose-50 p-2 rounded-lg">{popupErr}</div>}

              <button
                type="submit"
                disabled={submittingReason}
                className="w-full py-2.5 rounded-lg bg-[#111111] hover:bg-slate-800 text-white text-sm font-semibold disabled:opacity-60"
              >
                {submittingReason ? "Submitting..." : "Submit Idle Accountability Reason"}
              </button>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
