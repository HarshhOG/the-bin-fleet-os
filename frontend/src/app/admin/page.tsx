"use client";

import { useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";
import {
  buildExpenseCategoryCreatePayload,
  buildLiabilityPartyCreatePayload,
  buildUserUpdatePayload,
  getConfigTypeLabel,
} from "@/lib/adminHelpers";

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
  created_by_name?: string | null;
  created_by_email?: string | null;
  created_at?: string;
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
  phone?: string | null;
  full_name: string;
  department?: string;
  designation?: string;
  roles: string[];
  team_id?: string | null;
  team_name: string | null;
  status: string;
  deleted_at?: string | null;
}

interface ExpenseCatRow {
  id: string;
  category_code: string;
  category_name: string;
  default_liability: string | null;
  requires_receipt: boolean;
  is_active: boolean;
}

interface LiabilityPartyRow {
  id: string;
  party_code: string;
  party_name: string;
  party_type: string;
  description: string | null;
  is_system: boolean;
  is_active: boolean;
}

const ALL_ROLE_CODES = [
  "SUPER_ADMIN",
  "ADMIN",
  "LOGISTICS_MANAGER",
  "TEAM_LEAD",
  "LOGISTICS_EXEC",
  "GROUND_OPS",
  "CENTRAL_OPS",
  "ACCOUNTS",
  "VENDOR",
];

const LIABILITY_PARTY_TYPES = ["VENDOR", "COMPANY", "CUSTOMER", "EMPLOYEE", "DRIVER", "OTHER"];

export default function AdminPage() {
  const [tab, setTab] = useState<"sla" | "policies" | "categories" | "liability" | "users" | "history">("sla");
  const [configs, setConfigs] = useState<ConfigRow[]>([]);
  const [history, setHistory] = useState<ConfigRow[]>([]);
  const [teams, setTeams] = useState<TeamRow[]>([]);
  const [users, setUsers] = useState<UserRow[]>([]);
  const [categories, setCategories] = useState<ExpenseCatRow[]>([]);
  const [liabilityParties, setLiabilityParties] = useState<LiabilityPartyRow[]>([]);
  const [includeDeletedUsers, setIncludeDeletedUsers] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  // SLA Rules state
  const [loadingCutoff, setLoadingCutoff] = useState("16");
  const [unloadingCutoff, setUnloadingCutoff] = useState("16");
  const [afterCutoffHours, setAfterCutoffHours] = useState("24");
  const [nextLoadHours, setNextLoadHours] = useState("24");
  const [slaEffectiveFrom, setSlaEffectiveFrom] = useState(new Date().toISOString().slice(0, 16));
  const [slaReason, setSlaReason] = useState("Operational SLA policy revision");

  // Transit Rules state
  const [transitKmPerDay, setTransitKmPerDay] = useState("400");
  const [transitBufferHours, setTransitBufferHours] = useState("0");
  const [gpsThresholdKm, setGpsThresholdKm] = useState("10");
  const [transitTimezone, setTransitTimezone] = useState("Asia/Kolkata");
  const [transitEffectiveFrom, setTransitEffectiveFrom] = useState(new Date().toISOString().slice(0, 16));
  const [transitReason, setTransitReason] = useState("Transit corridor benchmark update");

  // Idle Rules state
  const [idleThresholdHours, setIdleThresholdHours] = useState("24");
  const [requireIdleReason, setRequireIdleReason] = useState(true);
  const [keepIdleOpen, setKeepIdleOpen] = useState(true);
  const [idleReasonText, setIdleReasonText] = useState("Admin updated idle rules");

  // System Policy editor modal
  const [editingPolicy, setEditingPolicy] = useState<ConfigRow | null>(null);
  const [policyJsonText, setPolicyJsonText] = useState("");
  const [policyReason, setPolicyReason] = useState("");
  const [policyEffectiveFrom, setPolicyEffectiveFrom] = useState(new Date().toISOString().slice(0, 16));

  // Expense Categories state (Category Name ONLY required; zero liability default)
  const [catName, setCatName] = useState("");
  const [catCode, setCatCode] = useState("");
  const [catRequiresReceipt, setCatRequiresReceipt] = useState(true);
  const [editingCat, setEditingCat] = useState<ExpenseCatRow | null>(null);
  const [editCatName, setEditCatName] = useState("");
  const [editCatReceipt, setEditCatReceipt] = useState(true);

  // Liability Parties Master state
  const [lpName, setLpName] = useState("");
  const [lpType, setLpType] = useState("OTHER");
  const [lpCode, setLpCode] = useState("");
  const [lpDesc, setLpDesc] = useState("");
  const [editingLp, setEditingLp] = useState<LiabilityPartyRow | null>(null);
  const [editLpName, setEditLpName] = useState("");
  const [editLpType, setEditLpType] = useState("OTHER");
  const [editLpDesc, setEditLpDesc] = useState("");

  // Teams & Users state
  const [teamCode, setTeamCode] = useState("");
  const [teamName, setTeamName] = useState("");
  const [newEmail, setNewEmail] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [newName, setNewName] = useState("");
  const [newPhone, setNewPhone] = useState("9800000000");
  const [newDepartment, setNewDepartment] = useState("Operations");
  const [newDesignation, setNewDesignation] = useState("Logistics Executive");
  const [newRole, setNewRole] = useState("LOGISTICS_EXEC");
  const [newTeamId, setNewTeamId] = useState("");

  // Edit User modal state
  const [editingUser, setEditingUser] = useState<UserRow | null>(null);
  const [editFullName, setEditFullName] = useState("");
  const [editEmail, setEditEmail] = useState("");
  const [editPhone, setEditPhone] = useState("");
  const [editDept, setEditDept] = useState("");
  const [editDesig, setEditDesig] = useState("");
  const [editRoles, setEditRoles] = useState<string[]>([]);
  const [editTeamId, setEditTeamId] = useState("");
  const [editStatus, setEditStatus] = useState("ACTIVE");

  // Delete User confirmation state
  const [deletingUser, setDeletingUser] = useState<UserRow | null>(null);

  // Config History state
  const [historyFilterGroup, setHistoryFilterGroup] = useState("ALL");
  const [inspectedVersion, setInspectedVersion] = useState<ConfigRow | null>(null);
  const [restoringVersion, setRestoringVersion] = useState<ConfigRow | null>(null);
  const [restoreReason, setRestoreReason] = useState("");

  async function loadAll(showDeleted = includeDeletedUsers) {
    const [cfgs, hist, tms, usrs, cats, lps] = await Promise.all([
      apiFetch<ConfigRow[]>("/admin/configs"),
      apiFetch<ConfigRow[]>("/admin/configs/history"),
      apiFetch<TeamRow[]>("/admin/teams"),
      apiFetch<UserRow[]>(`/admin/users?include_deleted=${showDeleted}`),
      apiFetch<ExpenseCatRow[]>("/admin/expense-categories"),
      apiFetch<LiabilityPartyRow[]>("/admin/liability-parties"),
    ]);
    setConfigs(cfgs);
    setHistory(hist);
    setTeams(tms);
    setUsers(usrs);
    setCategories(cats);
    setLiabilityParties(lps);
    if (tms.length && !newTeamId) setNewTeamId(tms[0].id);

    const sla = cfgs.find((c) => c.config_group === "SLA_RULES" && c.config_key === "sla_defaults");
    if (sla) {
      setLoadingCutoff(String(sla.value.loading_cutoff_hour ?? 16));
      setUnloadingCutoff(String(sla.value.unloading_cutoff_hour ?? 16));
      setAfterCutoffHours(String(sla.value.loading_after_cutoff_hours ?? 24));
      setNextLoadHours(String(sla.value.next_load_sla_hours ?? 24));
    }
    const transit = cfgs.find((c) => c.config_group === "TRANSIT_RULES" && c.config_key === "transit_defaults");
    if (transit) {
      setTransitKmPerDay(String(transit.value.transit_daily_benchmark_km ?? 400));
      setTransitBufferHours(String(transit.value.transit_buffer_hours ?? 0));
      setGpsThresholdKm(String(transit.value.gps_discrepancy_km_threshold ?? 10));
      setTransitTimezone(String(transit.value.timezone ?? "Asia/Kolkata"));
    }
    const idle = cfgs.find((c) => c.config_group === "IDLE_POLICY" && c.config_key === "idle_defaults");
    if (idle) {
      setIdleThresholdHours(String(idle.value.idle_alert_threshold_hours ?? 24));
      setRequireIdleReason(Boolean(idle.value.require_reason_for_idle ?? true));
      setKeepIdleOpen(Boolean(idle.value.keep_alert_open_until_reason ?? true));
    }
  }

  useEffect(() => {
    loadAll(includeDeletedUsers).catch((e) => setErr(e.message));
  }, [includeDeletedUsers]);

  const activeSla = configs.find((c) => c.config_group === "SLA_RULES" && c.config_key === "sla_defaults");
  const activeTransit = configs.find((c) => c.config_group === "TRANSIT_RULES" && c.config_key === "transit_defaults");
  const activeIdle = configs.find((c) => c.config_group === "IDLE_POLICY" && c.config_key === "idle_defaults");
  const systemPolicyConfigs = useMemo(
    () =>
      configs.filter(
        (c) =>
          !(
            (c.config_group === "SLA_RULES" && c.config_key === "sla_defaults") ||
            (c.config_group === "TRANSIT_RULES" && c.config_key === "transit_defaults") ||
            (c.config_group === "IDLE_POLICY" && c.config_key === "idle_defaults")
          ),
      ),
    [configs],
  );

  const historyGroups = useMemo(
    () => Array.from(new Set(history.map((h) => h.config_group))).sort(),
    [history],
  );

  const filteredHistory = useMemo(
    () => (historyFilterGroup === "ALL" ? history : history.filter((h) => h.config_group === historyFilterGroup)),
    [history, historyFilterGroup],
  );

  async function saveSlaConfig(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    try {
      const saved = await apiFetch<ConfigRow>("/admin/configs/SLA_RULES/sla_defaults", {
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
            transit_buffer_hours: Number(transitBufferHours),
            timezone: transitTimezone || "Asia/Kolkata",
          },
          effective_from: new Date(slaEffectiveFrom).toISOString(),
          change_reason: slaReason,
        }),
      });
      setMsg(`Saved SLA Rules v${saved.version_no} as ACTIVE.`);
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to save SLA rules");
    }
  }

  async function saveTransitConfig(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    try {
      const saved = await apiFetch<ConfigRow>("/admin/configs/TRANSIT_RULES/transit_defaults", {
        method: "PUT",
        body: JSON.stringify({
          value: {
            transit_daily_benchmark_km: Number(transitKmPerDay),
            transit_buffer_hours: Number(transitBufferHours),
            gps_discrepancy_km_threshold: Number(gpsThresholdKm),
            timezone: transitTimezone || "Asia/Kolkata",
          },
          effective_from: new Date(transitEffectiveFrom).toISOString(),
          change_reason: transitReason,
        }),
      });
      setMsg(`Saved Transit Rules v${saved.version_no} as ACTIVE.`);
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to save transit rules");
    }
  }

  async function saveIdleConfig(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    try {
      const saved = await apiFetch<ConfigRow>("/admin/configs/IDLE_POLICY/idle_defaults", {
        method: "PUT",
        body: JSON.stringify({
          value: {
            idle_alert_threshold_hours: Number(idleThresholdHours),
            require_reason_for_idle: requireIdleReason,
            keep_alert_open_until_reason: keepIdleOpen,
          },
          effective_from: new Date().toISOString(),
          change_reason: idleReasonText || "Admin updated idle alert rules",
        }),
      });
      setMsg(`Saved Idle Rules v${saved.version_no} as ACTIVE.`);
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to save idle policy");
    }
  }

  function openPolicyEditor(c: ConfigRow) {
    setEditingPolicy(c);
    setPolicyJsonText(JSON.stringify(c.value, null, 2));
    setPolicyReason(`Updated ${c.config_key}`);
    setPolicyEffectiveFrom(new Date().toISOString().slice(0, 16));
  }

  async function saveSystemPolicy(e: React.FormEvent) {
    e.preventDefault();
    if (!editingPolicy) return;
    setErr("");
    setMsg("");
    try {
      const parsed = JSON.parse(policyJsonText) as Record<string, unknown>;
      const saved = await apiFetch<ConfigRow>(
        `/admin/configs/${editingPolicy.config_group}/${editingPolicy.config_key}`,
        {
          method: "PUT",
          body: JSON.stringify({
            value: parsed,
            effective_from: new Date(policyEffectiveFrom).toISOString(),
            change_reason: policyReason || `Updated ${editingPolicy.config_key}`,
          }),
        },
      );
      setEditingPolicy(null);
      setMsg(`Saved ${saved.config_group} / ${saved.config_key} v${saved.version_no} as ACTIVE.`);
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to save policy JSON");
    }
  }

  async function confirmRestoreVersion(e: React.FormEvent) {
    e.preventDefault();
    if (!restoringVersion) return;
    setErr("");
    setMsg("");
    try {
      const restored = await apiFetch<ConfigRow>(
        `/admin/configs/history/${restoringVersion.id}/restore`,
        {
          method: "POST",
          body: JSON.stringify({
            change_reason:
              restoreReason.trim() || `Restored from v${restoringVersion.version_no}`,
          }),
        },
      );
      setRestoringVersion(null);
      setRestoreReason("");
      setMsg(
        `Restored ${restored.config_group} / ${restored.config_key} into new ACTIVE v${restored.version_no} while preserving full history.`,
      );
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to restore version");
    }
  }

  async function createCategory(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    try {
      const payload = buildExpenseCategoryCreatePayload({
        categoryName: catName,
        categoryCode: catCode,
        requiresReceipt: catRequiresReceipt,
      });
      await apiFetch("/admin/expense-categories", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      setCatCode("");
      setCatName("");
      setCatRequiresReceipt(true);
      setMsg("Expense category created cleanly without assigning any liability mapping.");
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to add category");
    }
  }

  async function saveCategoryEdit(e: React.FormEvent) {
    e.preventDefault();
    if (!editingCat) return;
    setErr("");
    setMsg("");
    try {
      await apiFetch(`/admin/expense-categories/${editingCat.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          category_name: editCatName.trim(),
          requires_receipt: editCatReceipt,
        }),
      });
      setEditingCat(null);
      setMsg("Expense category updated.");
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to update category");
    }
  }

  async function toggleCategory(c: ExpenseCatRow) {
    setErr("");
    await apiFetch(`/admin/expense-categories/${c.id}`, {
      method: "PATCH",
      body: JSON.stringify({ is_active: !c.is_active }),
    });
    await loadAll();
  }

  async function createLiabilityParty(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    try {
      const payload = buildLiabilityPartyCreatePayload({
        partyName: lpName,
        partyType: lpType,
        description: lpDesc,
        partyCode: lpCode,
      });
      await apiFetch("/admin/liability-parties", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      setLpName("");
      setLpCode("");
      setLpDesc("");
      setLpType("OTHER");
      setMsg("Independent liability party created (unlinked from expense categories).");
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to create liability party");
    }
  }

  async function saveLiabilityPartyEdit(e: React.FormEvent) {
    e.preventDefault();
    if (!editingLp) return;
    setErr("");
    setMsg("");
    try {
      await apiFetch(`/admin/liability-parties/${editingLp.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          party_name: editLpName.trim(),
          party_type: editLpType,
          description: editLpDesc.trim() || null,
        }),
      });
      setEditingLp(null);
      setMsg("Liability party updated.");
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to update liability party");
    }
  }

  async function toggleLiabilityParty(lp: LiabilityPartyRow) {
    setErr("");
    await apiFetch(`/admin/liability-parties/${lp.id}`, {
      method: "PATCH",
      body: JSON.stringify({ is_active: !lp.is_active }),
    });
    await loadAll();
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
          phone: newPhone,
          department: newDepartment,
          designation: newDesignation,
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

  function openEditUser(u: UserRow) {
    setEditingUser(u);
    setEditFullName(u.full_name || "");
    setEditEmail(u.email || "");
    setEditPhone(u.phone || "");
    setEditDept(u.department || "Operations");
    setEditDesig(u.designation || "Logistics Executive");
    setEditRoles(u.roles.length ? [...u.roles] : ["LOGISTICS_EXEC"]);
    setEditTeamId(u.team_id || "");
    setEditStatus(u.status || "ACTIVE");
  }

  function toggleEditRole(roleCode: string) {
    setEditRoles((prev) =>
      prev.includes(roleCode) ? prev.filter((r) => r !== roleCode) : [...prev, roleCode],
    );
  }

  async function saveUserEdit(e: React.FormEvent) {
    e.preventDefault();
    if (!editingUser) return;
    setErr("");
    setMsg("");
    try {
      const payload = buildUserUpdatePayload({
        fullName: editFullName,
        email: editEmail,
        phone: editPhone,
        department: editDept,
        designation: editDesig,
        roleCodes: editRoles,
        teamId: editTeamId || null,
        status: editStatus,
      });
      const res = await apiFetch<{ session_revoked: boolean }>(`/admin/users/${editingUser.id}`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      setEditingUser(null);
      setMsg(
        res.session_revoked
          ? "User updated and active sessions revoked (user must re-authenticate)."
          : "User details updated cleanly.",
      );
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to update user");
    }
  }

  async function confirmDeleteUser() {
    if (!deletingUser) return;
    setErr("");
    setMsg("");
    try {
      const res = await apiFetch<{
        deletion_mode: "SOFT_DELETE" | "HARD_DELETE";
        historical_attribution_preserved: boolean;
      }>(`/admin/users/${deletingUser.id}`, { method: "DELETE" });
      setDeletingUser(null);
      setMsg(
        res.deletion_mode === "SOFT_DELETE"
          ? `User soft-deleted & sessions revoked while preserving historical attribution.`
          : `User removed cleanly (no historical operational or financial records existed).`,
      );
      await loadAll();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Cannot delete user");
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Admin Configuration Centre</h1>
        <p className="text-sm text-slate-500">
          Versioned SLA, Transit, Idle & System Policies, independent Expense Categories & Liability Parties, and RBAC User Management.
        </p>
      </div>

      {msg && (
        <div className="bg-emerald-50 border border-emerald-200 text-emerald-800 px-4 py-2.5 rounded-lg text-sm">
          {msg}
        </div>
      )}
      {err && (
        <div className="bg-rose-50 border border-rose-200 text-rose-700 px-4 py-2.5 rounded-lg text-sm">
          {err}
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        {[
          ["sla", "SLA & Transit Rules"],
          ["policies", "Idle & System Policies"],
          ["categories", "Expense Categories"],
          ["liability", "Liability Parties"],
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
        <div className="space-y-6">
          <form onSubmit={saveSlaConfig} className="bg-white border border-slate-200 rounded-xl p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-semibold text-slate-900">Effective-Dated SLA Rules</h2>
              {activeSla && (
                <span className="px-2.5 py-1 rounded bg-emerald-100 text-emerald-800 text-xs font-semibold font-mono">
                  ACTIVE v{activeSla.version_no}
                  {activeSla.created_by_name ? ` · ${activeSla.created_by_name}` : ""}
                </span>
              )}
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
              <div>
                <label className="block text-xs font-semibold text-slate-600">Loading Cut-off Hour (24h)</label>
                <input
                  type="number"
                  min={0}
                  max={23}
                  value={loadingCutoff}
                  onChange={(e) => setLoadingCutoff(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600">Unloading Cut-off Hour (24h)</label>
                <input
                  type="number"
                  min={0}
                  max={23}
                  value={unloadingCutoff}
                  onChange={(e) => setUnloadingCutoff(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600">Post-Cutoff SLA Hours</label>
                <input
                  type="number"
                  min={1}
                  value={afterCutoffHours}
                  onChange={(e) => setAfterCutoffHours(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600">Next Load Arrangement SLA (Hours)</label>
                <input
                  type="number"
                  min={1}
                  value={nextLoadHours}
                  onChange={(e) => setNextLoadHours(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600">Effective From</label>
                <input
                  type="datetime-local"
                  value={slaEffectiveFrom}
                  onChange={(e) => setSlaEffectiveFrom(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600">Change Reason (Audit Trail)</label>
                <input
                  value={slaReason}
                  onChange={(e) => setSlaReason(e.target.value)}
                  required
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
            </div>
            <button type="submit" className="px-4 py-2 rounded-lg bg-[#FF5728] text-white text-xs font-semibold hover:opacity-90">
              Publish New SLA Rules Version
            </button>
          </form>

          <form onSubmit={saveTransitConfig} className="bg-white border border-slate-200 rounded-xl p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-semibold text-slate-900">Effective-Dated Transit Rules</h2>
              {activeTransit && (
                <span className="px-2.5 py-1 rounded bg-emerald-100 text-emerald-800 text-xs font-semibold font-mono">
                  ACTIVE v{activeTransit.version_no}
                  {activeTransit.created_by_name ? ` · ${activeTransit.created_by_name}` : ""}
                </span>
              )}
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
              <div>
                <label className="block text-xs font-semibold text-slate-600">Transit Daily Benchmark (KM/day)</label>
                <input
                  type="number"
                  min={50}
                  value={transitKmPerDay}
                  onChange={(e) => setTransitKmPerDay(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600">Transit Buffer Hours</label>
                <input
                  type="number"
                  min={0}
                  value={transitBufferHours}
                  onChange={(e) => setTransitBufferHours(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600">GPS Discrepancy Threshold (KM)</label>
                <input
                  type="number"
                  min={1}
                  step="0.5"
                  value={gpsThresholdKm}
                  onChange={(e) => setGpsThresholdKm(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600">Timezone</label>
                <input
                  value={transitTimezone}
                  onChange={(e) => setTransitTimezone(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600">Effective From</label>
                <input
                  type="datetime-local"
                  value={transitEffectiveFrom}
                  onChange={(e) => setTransitEffectiveFrom(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600">Change Reason</label>
                <input
                  value={transitReason}
                  onChange={(e) => setTransitReason(e.target.value)}
                  required
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
            </div>
            <button type="submit" className="px-4 py-2 rounded-lg bg-slate-900 text-white text-xs font-semibold hover:opacity-90">
              Publish New Transit Rules Version
            </button>
          </form>
        </div>
      )}

      {tab === "policies" && (
        <div className="space-y-5">
          <form onSubmit={saveIdleConfig} className="bg-white border border-slate-200 rounded-xl p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-semibold text-slate-900">Idle Rules Configuration</h2>
              {activeIdle && (
                <span className="px-2.5 py-1 rounded bg-emerald-100 text-emerald-800 text-xs font-semibold font-mono">
                  ACTIVE v{activeIdle.version_no}
                </span>
              )}
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 items-end">
              <div>
                <label className="block text-xs font-semibold text-slate-600">Idle Alert Threshold (Hours)</label>
                <input
                  type="number"
                  min={1}
                  value={idleThresholdHours}
                  onChange={(e) => setIdleThresholdHours(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600">Change Reason</label>
                <input
                  value={idleReasonText}
                  onChange={(e) => setIdleReasonText(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div className="flex flex-col gap-1.5 text-xs text-slate-700">
                <label className="flex items-center gap-2 font-medium">
                  <input
                    type="checkbox"
                    checked={requireIdleReason}
                    onChange={(e) => setRequireIdleReason(e.target.checked)}
                  />
                  Require reason for idle alerts
                </label>
                <label className="flex items-center gap-2 font-medium">
                  <input
                    type="checkbox"
                    checked={keepIdleOpen}
                    onChange={(e) => setKeepIdleOpen(e.target.checked)}
                  />
                  Keep alert open until reason submitted
                </label>
              </div>
            </div>
            <button type="submit" className="px-4 py-2 rounded-lg bg-slate-900 text-white text-xs font-semibold">
              Save Idle Rules Version
            </button>
          </form>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {systemPolicyConfigs.map((c) => (
              <div key={c.id} className="bg-white border border-slate-200 rounded-xl p-4 space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-bold uppercase text-[#FF5728]">{c.config_group}</span>
                  <div className="flex items-center gap-2">
                    <span className="text-[11px] font-mono bg-emerald-100 text-emerald-800 px-2 py-0.5 rounded font-semibold">
                      ACTIVE v{c.version_no}
                    </span>
                    <button
                      type="button"
                      onClick={() => openPolicyEditor(c)}
                      className="text-[11px] font-semibold px-2.5 py-1 rounded border border-slate-300 text-slate-700 hover:bg-slate-50"
                    >
                      Edit Policy
                    </button>
                  </div>
                </div>
                <div className="font-semibold text-sm text-slate-900">{c.config_key}</div>
                <div className="text-[11px] text-slate-500">
                  Effective {new Date(c.effective_from).toLocaleString()}
                  {c.created_by_name ? ` · By ${c.created_by_name}` : ""}
                </div>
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
          <div className="bg-sky-50 border border-sky-200 text-sky-900 px-4 py-2.5 rounded-lg text-xs">
            Expense Categories only classify what an expense is for. Liability / financially responsible parties are configured separately in the Liability Parties tab and selected independently during expense recording & reconciliation.
          </div>
          <form onSubmit={createCategory} className="bg-white border border-slate-200 rounded-xl p-4 grid grid-cols-1 sm:grid-cols-4 gap-3 items-end">
            <div className="sm:col-span-2">
              <label className="block text-xs font-semibold text-slate-600">Category Name *</label>
              <input
                required
                value={catName}
                onChange={(e) => setCatName(e.target.value)}
                placeholder="State Permit / Border Pass"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600">Category Code (Optional)</label>
              <input
                value={catCode}
                onChange={(e) => setCatCode(e.target.value)}
                placeholder="Auto-generated if blank"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div className="flex items-center justify-between gap-2">
              <label className="flex items-center gap-1.5 text-xs font-semibold text-slate-700">
                <input
                  type="checkbox"
                  checked={catRequiresReceipt}
                  onChange={(e) => setCatRequiresReceipt(e.target.checked)}
                />
                Receipt
              </label>
              <button type="submit" className="px-4 py-2 rounded-lg bg-slate-900 text-white text-xs font-semibold">
                + Add Category
              </button>
            </div>
          </form>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {categories.map((c) => (
              <div key={c.id} className="bg-white border border-slate-200 rounded-xl p-4 flex items-center justify-between gap-2">
                <div>
                  <div className="font-semibold text-sm text-slate-900">{c.category_name}</div>
                  <div className="text-xs text-slate-500 font-mono">
                    {c.category_code} · {c.requires_receipt ? "Receipt expected" : "Receipt optional"}
                  </div>
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => {
                      setEditingCat(c);
                      setEditCatName(c.category_name);
                      setEditCatReceipt(c.requires_receipt);
                    }}
                    className="px-2 py-1 rounded border border-slate-300 text-xs font-semibold text-slate-700"
                  >
                    Edit
                  </button>
                  <button
                    type="button"
                    onClick={() => toggleCategory(c)}
                    className={`px-2.5 py-1 rounded text-xs font-semibold ${
                      c.is_active ? "bg-emerald-100 text-emerald-800" : "bg-slate-200 text-slate-600"
                    }`}
                  >
                    {c.is_active ? "Active" : "Inactive"}
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === "liability" && (
        <div className="space-y-4">
          <div className="bg-amber-50 border border-amber-200 text-amber-900 px-4 py-2.5 rounded-lg text-xs">
            Manage financially responsible parties (Vendor, Company, Customer, Employee, Driver, Other, or custom entities) independently. Adding a party never creates default mappings to expense categories.
          </div>

          <form onSubmit={createLiabilityParty} className="bg-white border border-slate-200 rounded-xl p-4 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 items-end">
            <div>
              <label className="block text-xs font-semibold text-slate-600">Liability Party Name *</label>
              <input
                required
                value={lpName}
                onChange={(e) => setLpName(e.target.value)}
                placeholder="e.g. Transit Insurer"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600">Entity Type</label>
              <select
                value={lpType}
                onChange={(e) => setLpType(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              >
                {LIABILITY_PARTY_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600">Code (Optional)</label>
              <input
                value={lpCode}
                onChange={(e) => setLpCode(e.target.value)}
                placeholder="Auto-generated"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600">Description</label>
              <input
                value={lpDesc}
                onChange={(e) => setLpDesc(e.target.value)}
                placeholder="When financial responsibility applies"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <button type="submit" className="px-4 py-2 rounded-lg bg-[#FF5728] text-white text-xs font-semibold">
              + Add Liability Party
            </button>
          </form>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {liabilityParties.map((lp) => (
              <div key={lp.id} className="bg-white border border-slate-200 rounded-xl p-4 space-y-2">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="font-semibold text-sm text-slate-900">{lp.party_name}</div>
                    <div className="text-[11px] font-mono text-slate-500">
                      {lp.party_code} · Type: {lp.party_type} {lp.is_system ? "· System" : "· Custom"}
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => {
                        setEditingLp(lp);
                        setEditLpName(lp.party_name);
                        setEditLpType(lp.party_type);
                        setEditLpDesc(lp.description || "");
                      }}
                      className="px-2 py-1 rounded border border-slate-300 text-xs font-semibold text-slate-700"
                    >
                      Edit
                    </button>
                    <button
                      type="button"
                      onClick={() => toggleLiabilityParty(lp)}
                      className={`px-2 py-1 rounded text-xs font-semibold ${
                        lp.is_active ? "bg-emerald-100 text-emerald-800" : "bg-slate-200 text-slate-600"
                      }`}
                    >
                      {lp.is_active ? "Active" : "Inactive"}
                    </button>
                  </div>
                </div>
                {lp.description && <div className="text-xs text-slate-600">{lp.description}</div>}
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
                <input
                  required
                  value={teamCode}
                  onChange={(e) => setTeamCode(e.target.value)}
                  placeholder="TEAM-WEST"
                  className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
                <input
                  required
                  value={teamName}
                  onChange={(e) => setTeamName(e.target.value)}
                  placeholder="West Corridor Team"
                  className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <button type="submit" className="px-3 py-2 rounded-lg bg-slate-900 text-white text-xs font-semibold">
                + Create Team
              </button>
              <div className="pt-2 space-y-1.5">
                {teams.map((t) => (
                  <div key={t.id} className="text-xs flex justify-between p-2 bg-slate-50 rounded-lg">
                    <span className="font-semibold">
                      {t.team_code} · {t.name}
                    </span>
                    <span className="text-slate-500">{t.member_count} members</span>
                  </div>
                ))}
              </div>
            </form>

            <form onSubmit={createUser} className="bg-white border border-slate-200 rounded-xl p-4 space-y-3">
              <h3 className="font-semibold text-sm text-slate-900">Add Employee / User</h3>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                <input
                  required
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder="Full Name"
                  className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
                <input
                  required
                  type="email"
                  value={newEmail}
                  onChange={(e) => setNewEmail(e.target.value)}
                  placeholder="user@company.com"
                  className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
                <input
                  required
                  type="password"
                  minLength={12}
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder="Initial password (min 12 chars)"
                  className="rounded-lg border border-slate-300 px-3 py-2 text-sm sm:col-span-2"
                />
                <input
                  value={newPhone}
                  onChange={(e) => setNewPhone(e.target.value)}
                  placeholder="Phone"
                  className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
                <input
                  value={newDepartment}
                  onChange={(e) => setNewDepartment(e.target.value)}
                  placeholder="Department"
                  className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
                <input
                  value={newDesignation}
                  onChange={(e) => setNewDesignation(e.target.value)}
                  placeholder="Designation"
                  className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
                <select
                  value={newRole}
                  onChange={(e) => setNewRole(e.target.value)}
                  className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
                >
                  {ALL_ROLE_CODES.map((r) => (
                    <option key={r} value={r}>
                      {r}
                    </option>
                  ))}
                </select>
                <select
                  value={newTeamId}
                  onChange={(e) => setNewTeamId(e.target.value)}
                  className="rounded-lg border border-slate-300 px-3 py-2 text-sm sm:col-span-2"
                >
                  <option value="">No Team</option>
                  {teams.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name}
                    </option>
                  ))}
                </select>
              </div>
              <button type="submit" className="px-3 py-2 rounded-lg bg-[#FF5728] text-white text-xs font-semibold">
                + Create User
              </button>
            </form>
          </div>

          <div className="flex items-center justify-between">
            <h3 className="font-semibold text-sm text-slate-900">Tenant Users ({users.length})</h3>
            <label className="flex items-center gap-2 text-xs text-slate-600 font-medium">
              <input
                type="checkbox"
                checked={includeDeletedUsers}
                onChange={(e) => setIncludeDeletedUsers(e.target.checked)}
              />
              Show soft-deleted users
            </label>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
            {users.map((u) => (
              <div key={u.id} className="bg-white border border-slate-200 rounded-xl p-4 space-y-3">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="font-semibold text-sm text-slate-900 truncate">{u.full_name}</div>
                    <div className="text-xs text-slate-500 truncate">{u.email}</div>
                    <div className="text-[11px] text-slate-500 truncate">
                      {u.designation || "—"} · {u.department || "—"}
                    </div>
                    <div className="text-[11px] font-mono text-indigo-700 mt-1">{u.roles.join(", ")}</div>
                    {u.team_name && <div className="text-[11px] text-slate-500">Team: {u.team_name}</div>}
                  </div>
                  <span
                    className={`px-2 py-0.5 rounded text-[11px] font-semibold shrink-0 ${
                      u.deleted_at
                        ? "bg-slate-200 text-slate-700"
                        : u.status === "ACTIVE"
                          ? "bg-emerald-100 text-emerald-800"
                          : "bg-rose-100 text-rose-800"
                    }`}
                  >
                    {u.deleted_at ? "SOFT-DELETED" : u.status}
                  </span>
                </div>
                {!u.deleted_at ? (
                  <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100">
                    <button
                      type="button"
                      onClick={() => openEditUser(u)}
                      className="px-2.5 py-1 rounded border border-slate-300 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                    >
                      Edit
                    </button>
                    <button
                      type="button"
                      onClick={() => setDeletingUser(u)}
                      className="px-2.5 py-1 rounded border border-rose-200 bg-rose-50 text-xs font-semibold text-rose-700 hover:bg-rose-100"
                    >
                      Delete
                    </button>
                  </div>
                ) : (
                  <div className="text-[11px] text-slate-500 pt-2 border-t border-slate-100">
                    Access revoked · Historical records preserved
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === "history" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 bg-white border border-slate-200 rounded-xl p-4">
            <div>
              <h2 className="font-semibold text-sm text-slate-900">Historical Configuration Logbook</h2>
              <p className="text-xs text-slate-500">
                Restoring any version creates a brand-new ACTIVE version while preserving complete audit history.
              </p>
            </div>
            <select
              value={historyFilterGroup}
              onChange={(e) => setHistoryFilterGroup(e.target.value)}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold"
            >
              <option value="ALL">All Configuration Types</option>
              {historyGroups.map((g) => (
                <option key={g} value={g}>
                  {getConfigTypeLabel(g)} ({g})
                </option>
              ))}
            </select>
          </div>

          {filteredHistory.map((h) => (
            <div key={h.id} className="bg-white border border-slate-200 rounded-xl p-4 space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="px-2 py-0.5 rounded bg-indigo-50 text-indigo-800 text-[11px] font-semibold">
                    {getConfigTypeLabel(h.config_group)}
                  </span>
                  <span className="text-sm font-bold text-slate-900">
                    {h.config_group} / {h.config_key} · <span className="font-mono">v{h.version_no}</span>
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <span
                    className={`px-2 py-0.5 rounded text-[11px] font-semibold ${
                      h.status === "ACTIVE" ? "bg-emerald-100 text-emerald-800" : "bg-slate-100 text-slate-600"
                    }`}
                  >
                    {h.status}
                  </span>
                  <button
                    type="button"
                    onClick={() => setInspectedVersion(inspectedVersion?.id === h.id ? null : h)}
                    className="px-2.5 py-1 rounded border border-slate-300 text-xs font-semibold text-slate-700"
                  >
                    {inspectedVersion?.id === h.id ? "Hide Details" : "Inspect"}
                  </button>
                  {h.status !== "ACTIVE" && (
                    <button
                      type="button"
                      onClick={() => {
                        setRestoringVersion(h);
                        setRestoreReason(`Restore ${h.config_key} to v${h.version_no}`);
                      }}
                      className="px-2.5 py-1 rounded bg-[#FF5728] text-white text-xs font-semibold"
                    >
                      Restore This Version
                    </button>
                  )}
                </div>
              </div>
              <div className="text-xs text-slate-500">
                Changed By: <strong>{h.created_by_name || h.created_by_email || "System"}</strong>
                {h.created_at ? ` · Saved: ${new Date(h.created_at).toLocaleString()}` : ""} · Effective:{" "}
                {new Date(h.effective_from).toLocaleString()} →{" "}
                {h.effective_to ? new Date(h.effective_to).toLocaleString() : "Present"} · Reason:{" "}
                {h.change_reason || "—"}
              </div>
              {inspectedVersion?.id === h.id && (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-2 text-[11px] pt-1">
                  <div className="bg-slate-50 p-2.5 rounded">
                    <div className="font-semibold text-slate-500 mb-1">Previous Value</div>
                    <pre className="overflow-x-auto">{JSON.stringify(h.previous_value, null, 2)}</pre>
                  </div>
                  <div className="bg-emerald-50/50 p-2.5 rounded">
                    <div className="font-semibold text-emerald-700 mb-1">Saved Value</div>
                    <pre className="overflow-x-auto">{JSON.stringify(h.value, null, 2)}</pre>
                  </div>
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {/* Edit Policy Modal */}
      {editingPolicy && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4">
          <form onSubmit={saveSystemPolicy} className="bg-white rounded-xl max-w-xl w-full p-5 space-y-4">
            <h3 className="font-bold text-slate-900">
              Edit System Policy: {editingPolicy.config_group} / {editingPolicy.config_key}
            </h3>
            <div>
              <label className="block text-xs font-semibold text-slate-600">Configuration JSON</label>
              <textarea
                rows={10}
                value={policyJsonText}
                onChange={(e) => setPolicyJsonText(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 p-3 font-mono text-xs"
              />
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-semibold text-slate-600">Effective From</label>
                <input
                  type="datetime-local"
                  value={policyEffectiveFrom}
                  onChange={(e) => setPolicyEffectiveFrom(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600">Change Reason</label>
                <input
                  required
                  value={policyReason}
                  onChange={(e) => setPolicyReason(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setEditingPolicy(null)} className="px-3 py-2 rounded-lg border text-xs font-semibold">
                Cancel
              </button>
              <button type="submit" className="px-4 py-2 rounded-lg bg-[#FF5728] text-white text-xs font-semibold">
                Save New Policy Version
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Restore Version Confirmation Modal */}
      {restoringVersion && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4">
          <form onSubmit={confirmRestoreVersion} className="bg-white rounded-xl max-w-md w-full p-5 space-y-4">
            <h3 className="font-bold text-slate-900">
              Restore {restoringVersion.config_group} / {restoringVersion.config_key} v{restoringVersion.version_no}
            </h3>
            <p className="text-xs text-slate-600">
              This will create a NEW ACTIVE configuration version using v{restoringVersion.version_no}&apos;s values. Existing version history will remain intact.
            </p>
            <div>
              <label className="block text-xs font-semibold text-slate-600">Restore Reason</label>
              <input
                value={restoreReason}
                onChange={(e) => setRestoreReason(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
            </div>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setRestoringVersion(null)} className="px-3 py-2 rounded-lg border text-xs font-semibold">
                Cancel
              </button>
              <button type="submit" className="px-4 py-2 rounded-lg bg-[#FF5728] text-white text-xs font-semibold">
                Confirm Restore
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Edit Expense Category Modal */}
      {editingCat && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4">
          <form onSubmit={saveCategoryEdit} className="bg-white rounded-xl max-w-md w-full p-5 space-y-4">
            <h3 className="font-bold text-slate-900">Edit Expense Category ({editingCat.category_code})</h3>
            <div>
              <label className="block text-xs font-semibold text-slate-600">Category Name *</label>
              <input
                required
                value={editCatName}
                onChange={(e) => setEditCatName(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <label className="flex items-center gap-2 text-xs font-semibold text-slate-700">
              <input
                type="checkbox"
                checked={editCatReceipt}
                onChange={(e) => setEditCatReceipt(e.target.checked)}
              />
              Requires supporting receipt
            </label>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setEditingCat(null)} className="px-3 py-2 rounded-lg border text-xs font-semibold">
                Cancel
              </button>
              <button type="submit" className="px-4 py-2 rounded-lg bg-slate-900 text-white text-xs font-semibold">
                Save Changes
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Edit Liability Party Modal */}
      {editingLp && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4">
          <form onSubmit={saveLiabilityPartyEdit} className="bg-white rounded-xl max-w-md w-full p-5 space-y-4">
            <h3 className="font-bold text-slate-900">Edit Liability Party ({editingLp.party_code})</h3>
            <div>
              <label className="block text-xs font-semibold text-slate-600">Party Name *</label>
              <input
                required
                value={editLpName}
                onChange={(e) => setEditLpName(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600">Entity Type</label>
              <select
                value={editLpType}
                onChange={(e) => setEditLpType(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              >
                {LIABILITY_PARTY_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600">Description</label>
              <input
                value={editLpDesc}
                onChange={(e) => setEditLpDesc(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setEditingLp(null)} className="px-3 py-2 rounded-lg border text-xs font-semibold">
                Cancel
              </button>
              <button type="submit" className="px-4 py-2 rounded-lg bg-slate-900 text-white text-xs font-semibold">
                Save Changes
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Edit User Modal */}
      {editingUser && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4">
          <form onSubmit={saveUserEdit} className="bg-white rounded-xl max-w-lg w-full p-5 space-y-4 max-h-[90vh] overflow-y-auto">
            <h3 className="font-bold text-slate-900">Edit User: {editingUser.email}</h3>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-semibold text-slate-600">Full Name *</label>
                <input
                  required
                  value={editFullName}
                  onChange={(e) => setEditFullName(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600">Email *</label>
                <input
                  required
                  type="email"
                  value={editEmail}
                  onChange={(e) => setEditEmail(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600">Phone</label>
                <input
                  value={editPhone}
                  onChange={(e) => setEditPhone(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600">Status</label>
                <select
                  value={editStatus}
                  onChange={(e) => setEditStatus(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                >
                  <option value="ACTIVE">ACTIVE</option>
                  <option value="INACTIVE">INACTIVE</option>
                  <option value="SUSPENDED">SUSPENDED</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600">Department</label>
                <input
                  value={editDept}
                  onChange={(e) => setEditDept(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-600">Designation</label>
                <input
                  value={editDesig}
                  onChange={(e) => setEditDesig(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div className="sm:col-span-2">
                <label className="block text-xs font-semibold text-slate-600">Team</label>
                <select
                  value={editTeamId}
                  onChange={(e) => setEditTeamId(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                >
                  <option value="">No Team</option>
                  {teams.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name}
                    </option>
                  ))}
                </select>
              </div>
              <div className="sm:col-span-2">
                <label className="block text-xs font-semibold text-slate-600 mb-1.5">Assigned Roles *</label>
                <div className="flex flex-wrap gap-2">
                  {ALL_ROLE_CODES.map((rc) => (
                    <label key={rc} className="flex items-center gap-1.5 px-2 py-1 rounded border border-slate-200 text-xs">
                      <input
                        type="checkbox"
                        checked={editRoles.includes(rc)}
                        onChange={() => toggleEditRole(rc)}
                      />
                      {rc}
                    </label>
                  ))}
                </div>
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setEditingUser(null)} className="px-3 py-2 rounded-lg border text-xs font-semibold">
                Cancel
              </button>
              <button type="submit" className="px-4 py-2 rounded-lg bg-[#FF5728] text-white text-xs font-semibold">
                Save User Changes
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Delete User Confirmation Modal */}
      {deletingUser && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4">
          <div className="bg-white rounded-xl max-w-md w-full p-5 space-y-4">
            <h3 className="font-bold text-slate-900">Delete or Deactivate User</h3>
            <p className="text-xs text-slate-600 leading-relaxed">
              Are you sure you want to delete <strong>{deletingUser.full_name}</strong> ({deletingUser.email})?
              Users with existing trips, expenses, approvals, payments, or audit logs will be softly deactivated with all active sessions immediately revoked and historical attribution preserved.
            </p>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setDeletingUser(null)} className="px-3 py-2 rounded-lg border text-xs font-semibold">
                Cancel
              </button>
              <button
                type="button"
                onClick={confirmDeleteUser}
                className="px-4 py-2 rounded-lg bg-rose-600 text-white text-xs font-semibold hover:bg-rose-700"
              >
                Confirm Delete
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
