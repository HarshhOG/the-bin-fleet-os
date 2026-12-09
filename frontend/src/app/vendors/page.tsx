"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { apiFetch, formatINR } from "@/lib/api";

interface VendorExposure {
  vendor_id: string;
  vendor_code: string;
  business_name: string;
  opening_balance: number;
  current_net_payable: number;
  status: string;
}

export default function VendorsPage() {
  const [vendors, setVendors] = useState<VendorExposure[]>([]);
  const [err, setErr] = useState("");

  useEffect(() => {
    apiFetch<VendorExposure[]>("/reports/vendor-exposure")
      .then(setVendors)
      .catch((e) => setErr(e.message));
  }, []);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Vendor Ledger & Monthly Settlements</h1>
        <p className="text-sm text-slate-500">Consolidated vendor accounts, advances, monthly truck rentals, extra KM, and locked settlements</p>
      </div>

      {err && <div className="bg-rose-50 border border-rose-200 text-rose-700 px-4 py-2.5 rounded-lg text-sm">{err}</div>}

      <div className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
            <tr>
              <th className="px-4 py-3">Vendor Code</th>
              <th className="px-4 py-3">Business Name</th>
              <th className="px-4 py-3">Opening Balance</th>
              <th className="px-4 py-3">Current Net Payable</th>
              <th className="px-4 py-3">Status</th>
              <th className="px-4 py-3"></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {vendors.map((v) => (
              <tr key={v.vendor_id} className="hover:bg-slate-50">
                <td className="px-4 py-3 font-mono text-xs font-semibold">{v.vendor_code}</td>
                <td className="px-4 py-3 font-semibold text-slate-900">{v.business_name}</td>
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
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
