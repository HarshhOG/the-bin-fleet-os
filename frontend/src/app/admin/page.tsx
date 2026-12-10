"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

interface ConfigRow {
  id: string;
  config_group: string;
  config_key: string;
  version_no: number;
  effective_from: string;
  effective_to: string | null;
  value: Record<string, unknown>;
  previous_value: Record<string, unknown> | null;
  change_reason: string | null;
  status: string;
}

interface TeamRow {
  id: string;
  team_code: string;
  name: string;
  department: string;
  team_lead_name: string | null;
  member_count: number;
  is_active: boolean;
}

interface UserRow {
  id: string;
  email: string;
  full_name: string;
  roles: string[];
  team_name: string | null;
  status: string;
}

interface ExpenseCatRow {
  id: string;
  category_code: string;
  category_name: string;
  default_liability: string;
  requires_receipt: boolean;
  is_active: boolean;
}

export default function AdminPage() {
  const [tab, setTab] = useState<"sla" | "policies" | "categories" | "users" | "history">("sla");
  const [configs, setConfigs] = useState<ConfigRow[]>([]);
  const [history, setHistory] = useState<ConfigRow[]>([]);
  const [teams, setTeams] = useState<TeamRow[]>([]);
  const [users, setUsers] = useState<UserRow[]>([]);
  const [categories, setCategories] = useState<ExpenseCatRow[]>([]);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  // SLA editable fields
  const [loadingCutoff, setLoadingCutoff] = useState("16");
  const [unloadingCutoff, setUnloadingCutoff] = useState("16");
  const [afterCutoffHours, setAfterCutoffHours] = useState("24");
  const [nextLoadHours, setNextLoadHours] = useState("24");
  const [transitKmPerDay, setTransitKmPerDay] = useState("400");
  const [effectiveFrom, setEffectiveFrom] = useState(new Date().toISOString().slice(0, 16));
  const [changeReason, setChangeReason] = useState("Operational SLA policy revision");

  // Idle threshold editable
  const [idleThresholdHours, setIdleThresholdHours] = useState("24");

  // New Team & User forms
  const [teamCode, setTeamCode] = useState("");
  const [teamName, setTeamName] = useState("");
  const [newEmail, setNewEmail] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [newName, setNewName] = useState("");
  const [newRole, setNewRole] = useState("LOGISTICS_EXEC");
  const [newTeamId, setNewTeamId] = useState("");

  // New Category
  const [catCode, setCatCode] = useState("");
  const [catName, setCatName] = useState("");
  const [catLiab, setCatLiab] = useState("COMPANY");

  async function loadAll() {
    const [cfgs, hist, tms, usrs, cats] = await Promise.all([
      apiFetch<ConfigRow[]>("/admin/configs"),
      apiFetch<ConfigRow[]>("/admin/configs/history"),
      apiFetch<TeamRow[]>("/admin/teams"),
      apiFetch<UserRow[]>("/admin/users"),
      apiFetch<ExpenseCatRow[]>("/admin/expense-categories"),
    ]);
    setConfigs(cfgs);
    setHistory(hist);
    setTeams(tms);
    setUsers(usrs);
    setCategories(cats);
    if (tms.length && !newTeamId) setNewTeamId(tms[0].id);

    const sla = cfgs.find((c) => c.config_group === "SLA_RULES" && c.config_key === "sla_defaults");
    if (sla) {
      setLoadingCutoff(String(sla.value.loading_cutoff_hour ?? 16));
      setUnloadingCutoff(String(sla.value.unloading_cutoff_hour ?? 16));
      setAfterCutoffHours(String(sla.value.loading_after_cutoff_hours ?? 24));
      setNextLoadHours(String(sla.value.next_load_sla_hours ?? 24));
      setTransitKmPerDay(String(sla.value.transit_daily_benchmark_km ?? 400));
    }
    const idle = cfgs.find((c) => c.config_group === "IDLE_POLICY" && c.config_key === "idle_defaults");
    if (idle) {
      setIdleThresholdHours(String(idle.value.idle_alert_threshold_hours ?? 24));
    }
  }

  useEffect(() => {
    loadAll().catch((e) => setErr(e.message));
  }, []);

  async function saveSlaConfig(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    try {
      await apiFetch("/admin/configs/SLA_RULES/sla_defaults", {
        method: "PUT",
        body: JSON.stringify({
          value: {
            loading_cutoff_hour: Number(loadingCutoff),
            loading_cutoff_minute: 0,
            loading_after_cutoff_hours: Number(afterCutoffHours),
            unloading_cutoff_hour: Number(unloadingCutoff),
            unloading_cutoff_minute: 0,
            unloading_after_cutoff_hours: Number(afterCutoffHours),
            next_load_sla_hours: Number(nextLoadHours),
            transit_daily_benchmark_km: Number(transitKmPerDay),
            transit_buffer_hours: 0,
            timezone: "Asia/Kolkata",
          },
          effective_from: new Date(effectiveFrom).toISOString(),
          change_reason: changeReason,
        }),
      });
      setMsg("New effective-dated SLA configuration version saved.");
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to save SLA rules");
    }
  }

  async function saveIdleConfig(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    try {
      await apiFetch("/admin/configs/IDLE_POLICY/idle_defaults", {
        method: "PUT",
        body: JSON.stringify({
          value: {
            idle_alert_threshold_hours: Number(idleThresholdHours),
            require_reason_for_idle: true,
            keep_alert_open_until_reason: true,
          },
          effective_from: new Date().toISOString(),
          change_reason: "Admin updated idle alert threshold",
        }),
      });
      setMsg("Idle policy configuration updated.");
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to save idle policy");
    }
  }

  async function createTeam(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    try {
      await apiFetch("/admin/teams", {
        method: "POST",
        body: JSON.stringify({ team_code: teamCode, name: teamName }),
      });
      setTeamCode("");
      setTeamName("");
      setMsg("Team created.");
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to create team");
    }
  }

  async function createUser(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    try {
      await apiFetch("/admin/users", {
        method: "POST",
        body: JSON.stringify({
          email: newEmail,
          password: newPassword,
          full_name: newName,
          role_codes: [newRole],
          team_id: newTeamId || null,
        }),
      });
      setNewEmail("");
      setNewPassword("");
      setNewName("");
      setMsg("User created with assigned role & team.");
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to create user");
    }
  }

  async function toggleUserStatus(u: UserRow) {
    setErr("");
    await apiFetch(`/admin/users/${u.id}`, {
      method: "PATCH",
      body: JSON.stringify({ is_active: u.status !== "ACTIVE" }),
    });
    await loadAll();
  }

  async function createCategory(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    try {
      await apiFetch("/admin/expense-categories", {
        method: "POST",
        body: JSON.stringify({
          category_code: catCode,
          category_name: catName,
          default_liability: catLiab,
        }),
      });
      setCatCode("");
      setCatName("");
      setMsg("Expense category added.");
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to add category");
    }
  }

  async function toggleCategory(c: ExpenseCatRow) {
    await apiFetch(`/admin/expense-categories/${c.id}`, {
      method: "PATCH",
      body: JSON.stringify({ is_active: !c.is_active }),
    });
    await loadAll();
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Admin Configuration Centre</h1>
        <p className="text-sm text-slate-500">
          Every business rule, SLA threshold, attendance policy, expense category, team & role permission is versioned and database-driven.
        </p>
      </div>

      {msg && <div className="bg-emerald-50 border border-emerald-200 text-emerald-800 px-4 py-2.5 rounded-lg text-sm">{msg}</div>}
      {err && <div className="bg-rose-50 border border-rose-200 text-rose-700 px-4 py-2.5 rounded-lg text-sm">{err}</div>}

      <div className="flex flex-wrap gap-2">
        {[
          ["sla", "SLA & Transit Rules"],
          ["policies", "Idle & System Policies"],
          ["categories", "Expense Categories"],
          ["users", "Users, Roles & Teams"],
          ["history", "Config Version History"],
        ].map(([k, label]) => (
          <button
            key={k}
            onClick={() => setTab(k as typeof tab)}
            className={`px-3.5 py-2 rounded-lg text-xs font-semibold ${
              tab === k ? "bg-[#111111] text-white" : "bg-white border border-slate-300 text-slate-700"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === "sla" && (
        <form onSubmit={saveSlaConfig} className="bg-white border border-slate-200 rounded-xl p-5 space-y-4">
          <h2 className="font-semibold text-slate-900">Effective-Dated SLA & Transit Benchmark Configuration</h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            <div>
              <label className="block text-xs font-semibold text-slate-600">Loading Cut-off Hour (24h)</label>
              <input type="number" min={0} max={23} value={loadingCutoff} onChange={(e) => setLoadingCutoff(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600">Unloading Cut-off Hour (24h)</label>
              <input type="number" min={0} max={23} value={unloadingCutoff} onChange={(e) => setUnloadingCutoff(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600">Post-Cutoff SLA Hours</label>
              <input type="number" min={1} value={afterCutoffHours} onChange={(e) => setAfterCutoffHours(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600">Next Load Arrangement SLA (Hours)</label>
              <input type="number" min={1} value={nextLoadHours} onChange={(e) => setNextLoadHours(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600">Transit Daily Benchmark (KM/day)</label>
              <input type="number" min={50} value={transitKmPerDay} onChange={(e) => setTransitKmPerDay(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600">Effective From</label>
              <input type="datetime-local" value={effectiveFrom} onChange={(e) => setEffectiveFrom(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
            </div>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Change Reason (Audit Trail)</label>
            <input value={changeReason} onChange={(e) => setChangeReason(e.target.value)} required className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
          </div>
          <button type="submit" className="px-4 py-2 rounded-lg bg-[#FF5728] text-white text-xs font-semibold hover:opacity-90">
            Publish New Effective SLA Version
          </button>
        </form>
      )}

      {tab === "policies" && (
        <div className="space-y-4">
          <form onSubmit={saveIdleConfig} className="bg-white border border-slate-200 rounded-xl p-5 flex flex-wrap gap-4 items-end">
            <div>
              <label className="block text-xs font-semibold text-slate-600">Idle Alert Threshold (Hours)</label>
              <input type="number" min={1} value={idleThresholdHours} onChange={(e) => setIdleThresholdHours(e.target.value)} className="mt-1 w-48 rounded-lg border border-slate-300 px-3 py-2 text-sm" />
            </div>
            <button type="submit" className="px-4 py-2 rounded-lg bg-slate-900 text-white text-xs font-semibold">
              Update Idle Threshold
            </button>
          </form>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {configs.map((c) => (
              <div key={c.id} className="bg-white border border-slate-200 rounded-xl p-4 space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold uppercase text-[#FF5728]">{c.config_group}</span>
                  <span className="text-[11px] font-mono bg-slate-100 px-2 py-0.5 rounded">v{c.version_no}</span>
                </div>
                <div className="font-semibold text-sm text-slate-900">{c.config_key}</div>
                <pre className="text-[11px] bg-slate-50 p-2.5 rounded-lg overflow-x-auto text-slate-700 max-h-40">
                  {JSON.stringify(c.value, null, 2)}
                </pre>
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === "categories" && (
        <div className="space-y-4">
          <form onSubmit={createCategory} className="bg-white border border-slate-200 rounded-xl p-4 grid grid-cols-1 sm:grid-cols-4 gap-3 items-end">
            <div>
              <label className="block text-xs font-semibold text-slate-600">Code</label>
              <input required value={catCode} onChange={(e) => setCatCode(e.target.value)} placeholder="PERMIT" className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600">Category Name</label>
              <input required value={catName} onChange={(e) => setCatName(e.target.value)} placeholder="State Permit" className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600">Default Liability</label>
              <select value={catLiab} onChange={(e) => setCatLiab(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm">
                <option value="COMPANY">COMPANY</option>
                <option value="VENDOR">VENDOR</option>
                <option value="DRIVER">DRIVER</option>
              </select>
            </div>
            <button type="submit" className="px-4 py-2 rounded-lg bg-slate-900 text-white text-xs font-semibold">
              + Add Category
            </button>
          </form>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {categories.map((c) => (
              <div key={c.id} className="bg-white border border-slate-200 rounded-xl p-4 flex items-center justify-between">
                <div>
                  <div className="font-semibold text-sm text-slate-900">{c.category_name}</div>
                  <div className="text-xs text-slate-500">{c.category_code} · Default: {c.default_liability}</div>
                </div>
                <button
                  onClick={() => toggleCategory(c)}
                  className={`px-2.5 py-1 rounded text-xs font-semibold ${
                    c.is_active ? "bg-emerald-100 text-emerald-800" : "bg-slate-200 text-slate-600"
                  }`}
                >
                  {c.is_active ? "Active" : "Inactive"}
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === "users" && (
        <div className="space-y-6">
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <form onSubmit={createTeam} className="bg-white border border-slate-200 rounded-xl p-4 space-y-3">
              <h3 className="font-semibold text-sm text-slate-900">Create Operations Team</h3>
              <div className="grid grid-cols-2 gap-2">
                <input required value={teamCode} onChange={(e) => setTeamCode(e.target.value)} placeholder="TEAM-WEST" className="rounded-lg border border-slate-300 px-3 py-2 text-sm" />
                <input required value={teamName} onChange={(e) => setTeamName(e.target.value)} placeholder="West Corridor Team" className="rounded-lg border border-slate-300 px-3 py-2 text-sm" />
              </div>
              <button type="submit" className="px-3 py-2 rounded-lg bg-slate-900 text-white text-xs font-semibold">+ Create Team</button>
              <div className="pt-2 space-y-1.5">
                {teams.map((t) => (
                  <div key={t.id} className="text-xs flex justify-between p-2 bg-slate-50 rounded-lg">
                    <span className="font-semibold">{t.team_code} · {t.name}</span>
                    <span className="text-slate-500">{t.member_count} members</span>
                  </div>
                ))}
              </div>
            </form>

            <form onSubmit={createUser} className="bg-white border border-slate-200 rounded-xl p-4 space-y-3">
              <h3 className="font-semibold text-sm text-slate-900">Add Employee / User</h3>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                <input required value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="Full Name" className="rounded-lg border border-slate-300 px-3 py-2 text-sm" />
                <input required type="email" value={newEmail} onChange={(e) => setNewEmail(e.target.value)} placeholder="user@company.com" className="rounded-lg border border-slate-300 px-3 py-2 text-sm" />
                <input required type="password" minLength={12} value={newPassword} onChange={(e) => setNewPassword(e.target.value)} placeholder="Initial password (min 12 chars)" className="rounded-lg border border-slate-300 px-3 py-2 text-sm sm:col-span-2" />
                <select value={newRole} onChange={(e) => setNewRole(e.target.value)} className="rounded-lg border border-slate-300 px-3 py-2 text-sm">
                  {["SUPER_ADMIN", "ADMIN", "LOGISTICS_MANAGER", "TEAM_LEAD", "LOGISTICS_EXEC", "GROUND_OPS", "CENTRAL_OPS", "ACCOUNTS", "VENDOR"].map((r) => (
                    <option key={r} value={r}>{r}</option>
                  ))}
                </select>
                <select value={newTeamId} onChange={(e) => setNewTeamId(e.target.value)} className="rounded-lg border border-slate-300 px-3 py-2 text-sm">
                  <option value="">No Team</option>
                  {teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
                </select>
              </div>
              <button type="submit" className="px-3 py-2 rounded-lg bg-[#FF5728] text-white text-xs font-semibold">+ Create User</button>
            </form>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
            {users.map((u) => (
              <div key={u.id} className="bg-white border border-slate-200 rounded-xl p-4 flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="font-semibold text-sm text-slate-900 truncate">{u.full_name}</div>
                  <div className="text-xs text-slate-500 truncate">{u.email}</div>
                  <div className="text-[11px] font-mono text-indigo-700 mt-1">{u.roles.join(", ")}</div>
                  {u.team_name && <div className="text-[11px] text-slate-500">Team: {u.team_name}</div>}
                </div>
                <button
                  onClick={() => toggleUserStatus(u)}
                  className={`px-2 py-1 rounded text-[11px] font-semibold shrink-0 ${
                    u.status === "ACTIVE" ? "bg-emerald-100 text-emerald-800" : "bg-rose-100 text-rose-800"
                  }`}
                >
                  {u.status}
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === "history" && (
        <div className="space-y-3">
          {history.map((h) => (
            <div key={h.id} className="bg-white border border-slate-200 rounded-xl p-4 space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-sm font-bold text-slate-900">
                  {h.config_group} / {h.config_key} · <span className="font-mono">v{h.version_no}</span>
                </div>
                <span className={`px-2 py-0.5 rounded text-[11px] font-semibold ${h.status === "ACTIVE" ? "bg-emerald-100 text-emerald-800" : "bg-slate-100 text-slate-600"}`}>
                  {h.status}
                </span>
              </div>
              <div className="text-xs text-slate-500">
                Effective: {new Date(h.effective_from).toLocaleString()} → {h.effective_to ? new Date(h.effective_to).toLocaleString() : "Present"} · Reason: {h.change_reason || "—"}
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2 text-[11px]">
                <div className="bg-slate-50 p-2 rounded">
                  <div className="font-semibold text-slate-500 mb-1">Previous Value</div>
                  <pre className="overflow-x-auto">{JSON.stringify(h.previous_value, null, 2)}</pre>
                </div>
                <div className="bg-emerald-50/50 p-2 rounded">
                  <div className="font-semibold text-emerald-700 mb-1">New Value</div>
                  <pre className="overflow-x-auto">{JSON.stringify(h.value, null, 2)}</pre>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
