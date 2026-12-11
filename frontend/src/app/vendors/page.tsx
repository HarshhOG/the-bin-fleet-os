"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { CreateVendorForm, CreatedVendorResult } from "@/components/CreateVendorForm";
import { apiFetch, formatINR, getValidatedSession } from "@/lib/api";

interface VendorExposure {
  vendor_id: string;
  vendor_code: string;
  business_name: string;
  opening_balance: number;
  current_net_payable: number;
  status: string;
}

interface VendorDetail {
  id: string;
  vendor_code: string;
  business_name: string;
  owner_name: string | null;
  contact_phone: string;
  gstin: string | null;
  credit_period_days: number;
  tds_rate_pct: number;
}

export default function VendorsPage() {
  const [vendors, setVendors] = useState<VendorExposure[]>([]);
  const [detailsById, setDetailsById] = useState<Record<string, VendorDetail>>({});
  const [showCreate, setShowCreate] = useState(false);
  const [canManageVendors, setCanManageVendors] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  async function loadVendors() {
    const [exp, list] = await Promise.all([
      apiFetch<VendorExposure[]>("/reports/vendor-exposure"),
      apiFetch<VendorDetail[]>("/vendors"),
    ]);
    setVendors(exp);
    const map: Record<string, VendorDetail> = {};
    for (const v of list) {
      map[v.id] = v;
    }
    setDetailsById(map);
  }

  useEffect(() => {
    const session = getValidatedSession();
    if (session) {
      const roles = session.user.roles;
      const perms = session.user.permissions;
      const isAdmin = roles.some((r) => ["SUPER_ADMIN", "ADMIN", "TENANT_ADMIN"].includes(r));
      setCanManageVendors(isAdmin || perms.includes("fleet.truck.manage"));
    }
    loadVendors().catch((e) => setErr(e instanceof Error ? e.message : "Failed to load vendors"));
  }, []);

  async function handleVendorCreated(created: CreatedVendorResult) {
    setShowCreate(false);
    setErr("");
    setMsg(`Vendor ${created.vendor_code} (${created.business_name}) created and ready for vehicle onboarding.`);
    await loadVendors();
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Vendor Ledger & Monthly Settlements</h1>
          <p className="text-sm text-slate-500">Consolidated vendor accounts, advances, monthly truck rentals, extra KM, and locked settlements</p>
        </div>
        {canManageVendors && (
          <button
            type="button"
            onClick={() => setShowCreate(!showCreate)}
            className="px-4 py-2 rounded-lg bg-[#111111] text-white text-xs font-semibold hover:bg-slate-800 self-start sm:self-auto"
          >
            {showCreate ? "Close Form" : "+ Create Vendor"}
          </button>
        )}
      </div>

      {msg && <div className="bg-emerald-50 border border-emerald-200 text-emerald-800 px-4 py-2.5 rounded-lg text-sm">{msg}</div>}
      {err && <div className="bg-rose-50 border border-rose-200 text-rose-700 px-4 py-2.5 rounded-lg text-sm">{err}</div>}

      {showCreate && (
        <CreateVendorForm
          onSuccess={handleVendorCreated}
          onCancel={() => setShowCreate(false)}
        />
      )}

      <div className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
            <tr>
              <th className="px-4 py-3">Vendor Code</th>
              <th className="px-4 py-3">Business Name</th>
              <th className="px-4 py-3">Contact / Terms</th>
              <th className="px-4 py-3">Opening Balance</th>
              <th className="px-4 py-3">Current Net Payable</th>
              <th className="px-4 py-3">Status</th>
              <th className="px-4 py-3"></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {vendors.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-sm text-slate-500">
                  No vendors registered yet.{canManageVendors ? " Click + Create Vendor to add your first fleet vendor." : ""}
                </td>
              </tr>
            ) : (
              vendors.map((v) => {
                const detail = detailsById[v.vendor_id];
                return (
                  <tr key={v.vendor_id} className="hover:bg-slate-50">
                    <td className="px-4 py-3 font-mono text-xs font-semibold">{v.vendor_code}</td>
                    <td className="px-4 py-3">
                      <div className="font-semibold text-slate-900">{v.business_name}</div>
                      {detail?.gstin && <div className="text-[11px] text-slate-500 font-mono">GSTIN: {detail.gstin}</div>}
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-600">
                      <div>{detail?.contact_phone || "—"}</div>
                      {detail && (
                        <div className="text-[11px] text-slate-400">
                          {detail.credit_period_days}d credit · TDS {detail.tds_rate_pct}%
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3">{formatINR(v.opening_balance)}</td>
                    <td className="px-4 py-3 font-bold text-emerald-700">{formatINR(v.current_net_payable)}</td>
                    <td className="px-4 py-3">
                      <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-emerald-100 text-emerald-800">{v.status}</span>
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Link href={`/vendors/${v.vendor_id}`} className="text-xs font-semibold text-emerald-700 hover:underline">
                        Ledger & Settlement →
                      </Link>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
