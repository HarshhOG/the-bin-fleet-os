"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { apiFetch, saveSession, SessionUser } from "@/lib/api";

const DEMO_USERS = [
  { label: "Super Admin", email: "superadmin@thebin.in", desc: "System Config, Permissions & Full Control" },
  { label: "Admin", email: "admin@thebin.in", desc: "Admin Settings, Users, Teams, SLA & Contracts" },
  { label: "Logistics Manager", email: "logistics.mgr@thebin.in", desc: "Fleet, SLA Monitoring & Operations" },
  { label: "Team Lead", email: "teamlead@thebin.in", desc: "Team Attendance, Trips & Escalations" },
  { label: "Logistics Executive", email: "fleet@thebin.in", desc: "Attendance, Trips, Milestones & Expenses" },
  { label: "Ground Operations", email: "groundops@thebin.in", desc: "Gate Reporting, Loading/Unloading & Expenses" },
  { label: "Central Ops Verifier", email: "ops@thebin.in", desc: "11-Point Checklist & Expense Verification" },
  { label: "Accounts Executive", email: "accounts@thebin.in", desc: "Ledgers, Payments, Settlements & Statements" },
  { label: "Vendor Portal", email: "vendor@thebin.in", desc: "Own Vehicles, Trips & Vendor Statements" },
];

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("admin@thebin.in");
  const [password, setPassword] = useState("demo1234");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const res = await apiFetch<{ access_token: string; user: SessionUser }>("/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      saveSession(res.access_token, res.user);
      router.push("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-[#111111] p-4">
      <div className="w-full max-w-lg bg-white rounded-2xl shadow-xl p-6 md:p-8 space-y-6">
        <div>
          <div className="flex items-center justify-between">
            <span className="inline-flex items-center gap-1.5 px-2.5 py-1 text-xs font-bold rounded-full bg-[#FF5728]/15 text-[#FF5728]">
              THE BIN FLEET OS
            </span>
            <span className="text-[10px] font-bold tracking-[0.16em] text-slate-400 uppercase">
              Question. Simplify. Build.
            </span>
          </div>
          <h1 className="text-2xl font-bold text-slate-900 mt-3">Sign in to Operations & Financial Control</h1>
          <p className="text-sm text-slate-500 mt-1">
            Admin-configurable SLA, vehicle attendance, trip lifecycle, reconciliation & vendor ledgers.
          </p>
        </div>

        <form onSubmit={handleLogin} className="space-y-4">
          <div>
            <label className="block text-xs font-semibold text-slate-700 uppercase">Email</label>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-[#FF5728] focus:outline-none"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 uppercase">Password</label>
            <input
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-[#FF5728] focus:outline-none"
            />
          </div>
          {error && <div className="text-sm text-rose-600 bg-rose-50 border border-rose-200 rounded-lg p-2.5">{error}</div>}
          <button
            type="submit"
            disabled={loading}
            className="w-full rounded-lg bg-[#111111] hover:bg-slate-800 text-white py-2.5 text-sm font-semibold disabled:opacity-60"
          >
            {loading ? "Signing in..." : "Sign In"}
          </button>
        </form>

        <div className="border-t border-slate-200 pt-4">
          <div className="text-xs font-semibold text-slate-500 uppercase mb-2">
            9-Role Pilot Accounts (password: demo1234)
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5 max-h-60 overflow-y-auto pr-1">
            {DEMO_USERS.map((u) => (
              <button
                key={u.email}
                type="button"
                onClick={() => {
                  setEmail(u.email);
                  setPassword("demo1234");
                }}
                className="text-left px-3 py-2 rounded-lg border border-slate-200 hover:border-[#FF5728] hover:bg-orange-50/40 transition"
              >
                <div className="text-xs font-semibold text-slate-800">{u.label}</div>
                <div className="text-[11px] font-mono text-slate-500 truncate">{u.email}</div>
                <div className="text-[10px] text-slate-400 truncate">{u.desc}</div>
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
