"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Download } from "lucide-react";
import { apiDownload, apiFetch, formatINR } from "@/lib/api";

interface VendorLedgerResponse {
  vendor: {
    id: string;
    vendor_code: string;
    business_name: string;
    opening_balance: number;
    tds_rate_pct: number;
    current_balance: number;
  };
  entries: Array<{
    id: string;
    entry_date: string;
    entry_type: string;
    vehicle_number: string | null;
    trip_code: string | null;
    debit_amount: number;
    credit_amount: number;
    running_balance: number;
    description: string;
  }>;
  settlements: Array<{
    id: string;
    settlement_code: string;
    version_no: number;
    billing_year: number;
    billing_month: number;
    base_rental_amt: number;
    extra_km_amt: number;
    approved_expenses_amt: number;
    advance_deduction_amt: number;
    penalty_deduction_amt: number;
    tds_deduction_amt: number;
    net_payable_amt: number;
    status: string;
    is_locked: boolean;
  }>;
}

interface StatementRow {
  id: string;
  statement_code: string;
  statement_type: string;
  period_start: string;
  period_end: string;
  net_payable: number;
  net_receivable: number;
  closing_balance: number;
  acknowledgement_status: string;
}

export default function VendorDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [data, setData] = useState<VendorLedgerResponse | null>(null);
  const [statements, setStatements] = useState<StatementRow[]>([]);
  const today = new Date();
  const [year, setYear] = useState(today.getFullYear());
  const [month, setMonth] = useState(today.getMonth() + 1);
  const [advDed, setAdvDed] = useState("0");
  const [stmtType, setStmtType] = useState("VENDOR_ACKNOWLEDGEMENT");
  const [periodStart, setPeriodStart] = useState(today.toISOString().slice(0, 8) + "01");
  const [periodEnd, setPeriodEnd] = useState(today.toISOString().slice(0, 10));
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  async function load() {
    const [res, stms] = await Promise.all([
      apiFetch<VendorLedgerResponse>(`/vendors/${id}/ledger`),
      apiFetch<StatementRow[]>(`/statements?vendor_id=${id}`),
    ]);
    setData(res);
    setStatements(stms);
  }

  useEffect(() => {
    load().catch((e) => setErr(e.message));
  }, [id]);

  async function generateSettlement(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    try {
      const res = await apiFetch<{ settlement_code: string; net_payable_amt: number }>("/settlements/generate", {
        method: "POST",
        body: JSON.stringify({
          vendor_id: id,
          billing_year: Number(year),
          billing_month: Number(month),
          advance_deduction_amt: Number(advDed || 0),
        }),
      });
      setMsg(`Generated ${res.settlement_code} (Net Payable: ${formatINR(res.net_payable_amt)})`);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to generate settlement");
    }
  }

  async function lockSettlement(settlementId: string) {
    setErr("");
    await apiFetch(`/settlements/${settlementId}/approve-lock`, { method: "POST" });
    setMsg("Settlement approved & locked.");
    await load();
  }

  async function generateStatement(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setMsg("");
    try {
      const res = await apiFetch<{ statement_code: string }>("/statements/generate", {
        method: "POST",
        body: JSON.stringify({
          vendor_id: id,
          statement_type: stmtType,
          period_start: periodStart,
          period_end: periodEnd,
        }),
      });
      setMsg(`Statement ${res.statement_code} generated.`);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Statement generation failed");
    }
  }

  async function updateAck(stmtId: string, status: string) {
    await apiFetch(`/statements/${stmtId}/acknowledge`, {
      method: "POST",
      body: JSON.stringify({ acknowledgement_status: status }),
    });
    await load();
  }

  if (!data) return <div className="text-sm text-slate-500">{err || "Loading vendor ledger..."}</div>;

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <Link href="/vendors" className="text-xs font-semibold text-slate-500 hover:text-slate-800">← Back to Vendors</Link>
          <h1 className="text-2xl font-bold text-slate-900 mt-1">{data.vendor.business_name}</h1>
          <p className="text-sm text-slate-500">{data.vendor.vendor_code} · TDS: {data.vendor.tds_rate_pct}%</p>
        </div>
        <div className="bg-white border border-slate-200 rounded-xl px-4 py-3 text-right">
          <div className="text-xs text-slate-500 uppercase font-semibold">Running Ledger Balance</div>
          <div className="text-xl font-bold text-emerald-700">{formatINR(data.vendor.current_balance)}</div>
        </div>
      </div>

      {msg && <div className="bg-emerald-50 border border-emerald-200 text-emerald-800 px-4 py-2.5 rounded-lg text-sm">{msg}</div>}
      {err && <div className="bg-rose-50 border border-rose-200 text-rose-700 px-4 py-2.5 rounded-lg text-sm">{err}</div>}

      {/* Statements & Exports */}
      <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-4">
        <h2 className="font-semibold text-slate-900">Vendor Statements & Exports (PDF / Excel)</h2>
        <form onSubmit={generateStatement} className="grid grid-cols-1 sm:grid-cols-4 gap-3 items-end">
          <div>
            <label className="block text-xs font-semibold text-slate-600">Statement Type</label>
            <select value={stmtType} onChange={(e) => setStmtType(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm">
              <option value="VENDOR_PAYABLE">1. Vendor Payable Statement</option>
              <option value="VENDOR_COLLECTION">2. Vendor Collection Statement</option>
              <option value="VEHICLE_OUTSTANDING">3. Vehicle-Wise Outstanding Report</option>
              <option value="VENDOR_ACKNOWLEDGEMENT">4. Vendor Acknowledgement Statement</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Period Start</label>
            <input type="date" value={periodStart} onChange={(e) => setPeriodStart(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Period End</label>
            <input type="date" value={periodEnd} onChange={(e) => setPeriodEnd(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
          </div>
          <button type="submit" className="px-4 py-2.5 rounded-lg bg-[#FF5728] text-white text-xs font-semibold">
            Generate Statement
          </button>
        </form>

        <div className="space-y-2">
          {statements.map((st) => (
            <div key={st.id} className="p-3 rounded-lg border border-slate-200 flex flex-wrap items-center justify-between gap-3 text-xs">
              <div>
                <div className="font-mono font-bold text-slate-900">{st.statement_code} · {st.statement_type}</div>
                <div className="text-slate-500">
                  {st.period_start} to {st.period_end} · Payable: {formatINR(st.net_payable)} · Closing: {formatINR(st.closing_balance)}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  value={st.acknowledgement_status}
                  onChange={(e) => updateAck(st.id, e.target.value)}
                  className="rounded border border-slate-300 px-2 py-1 text-xs font-semibold"
                >
                  {["DRAFT", "SENT", "ACKNOWLEDGED", "DISPUTED", "RECONCILED"].map((a) => (
                    <option key={a} value={a}>{a}</option>
                  ))}
                </select>
                <button
                  onClick={() => apiDownload(`/statements/${st.id}/export?format=pdf`, `${st.statement_code}.pdf`)}
                  className="px-2.5 py-1 rounded bg-slate-900 text-white font-semibold flex items-center gap-1"
                >
                  <Download className="w-3 h-3" /> PDF
                </button>
                <button
                  onClick={() => apiDownload(`/statements/${st.id}/export?format=xlsx`, `${st.statement_code}.xlsx`)}
                  className="px-2.5 py-1 rounded bg-emerald-700 text-white font-semibold flex items-center gap-1"
                >
                  <Download className="w-3 h-3" /> Excel
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Monthly Settlements */}
      <form onSubmit={generateSettlement} className="bg-white border border-slate-200 rounded-xl p-4 flex flex-wrap gap-3 items-end">
        <div>
          <label className="block text-xs font-semibold text-slate-600">Year</label>
          <input type="number" value={year} onChange={(e) => setYear(Number(e.target.value))} className="mt-1 w-24 rounded-lg border border-slate-300 px-3 py-1.5 text-sm" />
        </div>
        <div>
          <label className="block text-xs font-semibold text-slate-600">Month</label>
          <input type="number" min={1} max={12} value={month} onChange={(e) => setMonth(Number(e.target.value))} className="mt-1 w-20 rounded-lg border border-slate-300 px-3 py-1.5 text-sm" />
        </div>
        <div>
          <label className="block text-xs font-semibold text-slate-600">Advance Recovery (₹)</label>
          <input type="number" value={advDed} onChange={(e) => setAdvDed(e.target.value)} className="mt-1 w-36 rounded-lg border border-slate-300 px-3 py-1.5 text-sm" />
        </div>
        <button type="submit" className="px-4 py-2 rounded-lg bg-slate-900 text-white text-xs font-semibold">
          Generate Monthly Settlement
        </button>
      </form>

      <div className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
        <div className="px-4 py-3 border-b border-slate-200 font-semibold text-sm text-slate-900">Monthly Settlements</div>
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50 border-b text-slate-500 uppercase">
            <tr>
              <th className="px-4 py-3">Settlement ID</th>
              <th className="px-4 py-3">Base Rent</th>
              <th className="px-4 py-3">Extra KM</th>
              <th className="px-4 py-3">Approved Exp</th>
              <th className="px-4 py-3">Deductions</th>
              <th className="px-4 py-3">Net Payable</th>
              <th className="px-4 py-3">Status</th>
              <th className="px-4 py-3"></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {data.settlements.map((s) => (
              <tr key={s.id}>
                <td className="px-4 py-3 font-mono font-bold">{s.settlement_code}</td>
                <td className="px-4 py-3">{formatINR(s.base_rental_amt)}</td>
                <td className="px-4 py-3">{formatINR(s.extra_km_amt)}</td>
                <td className="px-4 py-3">{formatINR(s.approved_expenses_amt)}</td>
                <td className="px-4 py-3 text-rose-700">{formatINR(s.advance_deduction_amt + s.penalty_deduction_amt + s.tds_deduction_amt)}</td>
                <td className="px-4 py-3 font-bold text-emerald-700">{formatINR(s.net_payable_amt)}</td>
                <td className="px-4 py-3">{s.status}</td>
                <td className="px-4 py-3 text-right">
                  {!s.is_locked && (
                    <button onClick={() => lockSettlement(s.id)} className="px-2.5 py-1 rounded bg-emerald-600 text-white font-semibold">
                      Approve & Lock
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Immutable Ledger */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
        <div className="px-4 py-3 border-b border-slate-200 font-semibold text-sm text-slate-900">Immutable Vendor Ledger</div>
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50 border-b text-slate-500 uppercase">
            <tr>
              <th className="px-4 py-3">Date</th>
              <th className="px-4 py-3">Type</th>
              <th className="px-4 py-3">Vehicle / Trip</th>
              <th className="px-4 py-3">Description</th>
              <th className="px-4 py-3">Debit</th>
              <th className="px-4 py-3">Credit</th>
              <th className="px-4 py-3">Balance</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {data.entries.map((en) => (
              <tr key={en.id}>
                <td className="px-4 py-3">{en.entry_date}</td>
                <td className="px-4 py-3 font-semibold">{en.entry_type}</td>
                <td className="px-4 py-3">{en.vehicle_number || "—"} {en.trip_code ? `· ${en.trip_code}` : ""}</td>
                <td className="px-4 py-3">{en.description}</td>
                <td className="px-4 py-3 text-rose-700">{en.debit_amount > 0 ? formatINR(en.debit_amount) : "—"}</td>
                <td className="px-4 py-3 text-emerald-700">{en.credit_amount > 0 ? formatINR(en.credit_amount) : "—"}</td>
                <td className="px-4 py-3 font-bold">{formatINR(en.running_balance)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
