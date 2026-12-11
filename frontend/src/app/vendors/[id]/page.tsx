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
    ledger_bucket?: string;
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

interface AgeingBuckets {
  "0_30": number;
  "31_60": number;
  "61_90": number;
  "90_plus": number;
}

interface ConsolidatedAccounting {
  gross_summary: {
    gross_receivable_billed: number;
    gross_receivable_collected: number;
    gross_receivable_outstanding: number;
    unallocated_vendor_receipt_advances: number;
    gross_payable_billed: number;
    gross_payable_paid: number;
    gross_payable_outstanding: number;
    unallocated_vendor_payout_advances: number;
    net_memorandum_position: number;
    receivables_ageing: AgeingBuckets;
    payables_ageing: AgeingBuckets;
  };
  trip_statements: Array<{
    trip_id: string;
    trip_code: string;
    booking_date: string;
    vehicle_number: string;
    origin_location: string;
    destination_location: string;
    operational_status: string;
    verification_status: string;
    financial_status: string;
    contract_code: string | null;
    contract_version_no: number | null;
    is_overridden: boolean;
    snapshot_vehicle_rental?: number;
    snapshot_profit_share?: number;
    vendor_owes_bin: {
      vehicle_rental: number;
      fixed_profit_share: number;
      company_recoverable_expenses: number;
      other_charges: number;
      gross_billed: number;
      settled: number;
      outstanding: number;
    };
    bin_owes_vendor: {
      vendor_recoverable_expenses: number;
      contractual_obligations: number;
      gross_billed: number;
      settled: number;
      outstanding: number;
    };
    verified_obligation_count: number;
  }>;
  receivable_ledger: Array<{
    id: string;
    entry_date: string;
    entry_type: string;
    trip_code: string | null;
    vehicle_number: string | null;
    debit_amount: number;
    credit_amount: number;
    bucket_running_balance: number;
    description: string;
  }>;
  payable_ledger: Array<{
    id: string;
    entry_date: string;
    entry_type: string;
    trip_code: string | null;
    vehicle_number: string | null;
    debit_amount: number;
    credit_amount: number;
    bucket_running_balance: number;
    description: string;
  }>;
  vehicle_rental_summary: Array<{
    truck_id: string;
    vehicle_number: string;
    vehicle_type: string;
    trip_count: number;
    trip_rental_billed: number;
    fixed_profit_share_billed: number;
    attendance_daily_rental_accrued: number;
    gross_receivable_outstanding: number;
    gross_payable_outstanding: number;
  }>;
  profit_sharing_summary: {
    total_billed: number;
    total_collected: number;
    total_outstanding: number;
    by_contract: Array<{
      contract_code: string;
      contract_version_no: number;
      trip_count: number;
      snapshot_profit_share_total: number;
      billed_profit_share: number;
    }>;
  };
  payment_allocation_history: Array<{
    id: string;
    payment_code: string;
    direction: string;
    classification_type: string;
    payment_date: string;
    amount: number;
    allocated_amount: number;
    unallocated_amount: number;
    is_advance: boolean;
    utr_number: string | null;
    status: string;
    allocations: Array<{
      id: string;
      obligation_code: string;
      obligation_type: string;
      trip_code: string | null;
      allocated_amount: number;
      is_reversed: boolean;
    }>;
  }>;
}

interface StatementRow {
  id: string;
  statement_code: string;
  statement_type: string;
  document_category?: string;
  period_start: string;
  period_end: string;
  opening_outstanding?: number;
  new_bills?: number;
  credit_notes_amt?: number;
  payments_amt?: number;
  adjustments_amt?: number;
  gross_receivable_amt?: number;
  gross_payable_amt?: number;
  net_payable: number;
  net_receivable: number;
  closing_balance: number;
  selected_trip_ids?: string[];
  acknowledgement_status: string;
}

export default function VendorDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [data, setData] = useState<VendorLedgerResponse | null>(null);
  const [cons, setCons] = useState<ConsolidatedAccounting | null>(null);
  const [statements, setStatements] = useState<StatementRow[]>([]);
  const [tab, setTab] = useState<"overview" | "ledgers" | "payments" | "billing">("overview");

  const today = new Date();
  const [year, setYear] = useState(today.getFullYear());
  const [month, setMonth] = useState(today.getMonth() + 1);
  const [advDed, setAdvDed] = useState("0");
  const [docCategory, setDocCategory] = useState<"STATEMENT" | "INVOICE" | "SETTLEMENT">("INVOICE");
  const [stmtType, setStmtType] = useState("VENDOR_COLLECTION");
  const [periodStart, setPeriodStart] = useState(today.toISOString().slice(0, 8) + "01");
  const [periodEnd, setPeriodEnd] = useState(today.toISOString().slice(0, 10));
  const [selectedTripIds, setSelectedTripIds] = useState<string[]>([]);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  async function load() {
    const [res, stms, consolidated] = await Promise.all([
      apiFetch<VendorLedgerResponse>(`/vendors/${id}/ledger`),
      apiFetch<StatementRow[]>(`/statements?vendor_id=${id}`),
      apiFetch<ConsolidatedAccounting>(`/vendors/${id}/consolidated-accounting`),
    ]);
    setData(res);
    setStatements(stms);
    setCons(consolidated);
  }

  useEffect(() => {
    load().catch((e) => setErr(e.message));
  }, [id]);

  function toggleTrip(tripId: string) {
    setSelectedTripIds((prev) =>
      prev.includes(tripId) ? prev.filter((x) => x !== tripId) : [...prev, tripId],
    );
  }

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
      const res = await apiFetch<{ statement_code: string; document_category: string }>("/statements/generate", {
        method: "POST",
        body: JSON.stringify({
          vendor_id: id,
          statement_type: stmtType,
          document_category: docCategory,
          period_start: periodStart,
          period_end: periodEnd,
          trip_ids: selectedTripIds,
        }),
      });
      setMsg(`${res.document_category} ${res.statement_code} generated from verified obligations.`);
      setSelectedTripIds([]);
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

  if (!data || !cons) return <div className="text-sm text-slate-500">{err || "Loading vendor accounting dossier..."}</div>;
  const gs = cons.gross_summary;

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <Link href="/vendors" className="text-xs font-semibold text-slate-500 hover:text-slate-800">← Back to Vendors</Link>
          <h1 className="text-2xl font-bold text-slate-900 mt-1">{data.vendor.business_name}</h1>
          <p className="text-sm text-slate-500">{data.vendor.vendor_code} · TDS: {data.vendor.tds_rate_pct}% · Consolidated Commercial Accounting</p>
        </div>
        <div className="bg-white border border-slate-200 rounded-xl px-4 py-3 text-right">
          <div className="text-xs text-slate-500 uppercase font-semibold">Running Audit Ledger</div>
          <div className="text-xl font-bold text-slate-900">{formatINR(data.vendor.current_balance)}</div>
        </div>
      </div>

      {/* Separate Gross Receivable & Gross Payable Summary Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="bg-white border border-sky-200 rounded-xl p-4 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase text-sky-700">Vendor Receivable Statement (Vendor Owes BIN)</span>
            <span className="text-lg font-bold text-slate-900">{formatINR(gs.gross_receivable_outstanding)}</span>
          </div>
          <div className="grid grid-cols-3 gap-2 text-xs text-slate-600">
            <div>Billed: <strong>{formatINR(gs.gross_receivable_billed)}</strong></div>
            <div>Collected: <strong className="text-emerald-700">{formatINR(gs.gross_receivable_collected)}</strong></div>
            <div>Unalloc Advances: <strong>{formatINR(gs.unallocated_vendor_receipt_advances)}</strong></div>
          </div>
          <div className="text-[11px] text-slate-500 pt-1 border-t border-slate-100">
            Ageing — 0-30d: {formatINR(gs.receivables_ageing["0_30"])} · 31-60d: {formatINR(gs.receivables_ageing["31_60"])} · 61-90d: {formatINR(gs.receivables_ageing["61_90"])} · 90+d: {formatINR(gs.receivables_ageing["90_plus"])}
          </div>
        </div>

        <div className="bg-white border border-amber-200 rounded-xl p-4 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase text-amber-700">Vendor Payable Statement (BIN Owes Vendor)</span>
            <span className="text-lg font-bold text-slate-900">{formatINR(gs.gross_payable_outstanding)}</span>
          </div>
          <div className="grid grid-cols-3 gap-2 text-xs text-slate-600">
            <div>Billed: <strong>{formatINR(gs.gross_payable_billed)}</strong></div>
            <div>Paid: <strong className="text-emerald-700">{formatINR(gs.gross_payable_paid)}</strong></div>
            <div>Unalloc Advances: <strong>{formatINR(gs.unallocated_vendor_payout_advances)}</strong></div>
          </div>
          <div className="text-[11px] text-slate-500 pt-1 border-t border-slate-100">
            Ageing — 0-30d: {formatINR(gs.payables_ageing["0_30"])} · 31-60d: {formatINR(gs.payables_ageing["31_60"])} · 61-90d: {formatINR(gs.payables_ageing["61_90"])} · 90+d: {formatINR(gs.payables_ageing["90_plus"])}
          </div>
        </div>
      </div>

      {msg && <div className="bg-emerald-50 border border-emerald-200 text-emerald-800 px-4 py-2.5 rounded-lg text-sm">{msg}</div>}
      {err && <div className="bg-rose-50 border border-rose-200 text-rose-700 px-4 py-2.5 rounded-lg text-sm">{err}</div>}

      <div className="flex flex-wrap gap-2">
        {[
          { id: "overview", label: `Trip Statements & Rental/Profit (${cons.trip_statements.length})` },
          { id: "ledgers", label: `Receivable (${cons.receivable_ledger.length}) & Payable (${cons.payable_ledger.length}) Ledgers` },
          { id: "payments", label: `Payments & Allocations (${cons.payment_allocation_history.length})` },
          { id: "billing", label: `Invoices, Settlements & Exports (${statements.length})` },
        ].map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id as typeof tab)}
            className={`px-3.5 py-2 rounded-lg text-xs font-semibold ${
              tab === t.id ? "bg-slate-900 text-white" : "bg-white border border-slate-300 text-slate-700"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === "overview" && (
        <div className="space-y-6">
          {/* Trip-Wise Financial Statements */}
          <div className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
            <div className="px-4 py-3 border-b border-slate-200 font-semibold text-sm text-slate-900">
              Trip-Wise Financial Statements (Gross Vendor Owes BIN vs BIN Owes Vendor)
            </div>
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 border-b text-slate-500 uppercase">
                <tr>
                  <th className="px-4 py-3">Trip & Contract</th>
                  <th className="px-4 py-3">Rental + Profit Share</th>
                  <th className="px-4 py-3">Recovery + Charges</th>
                  <th className="px-4 py-3">Recv Open</th>
                  <th className="px-4 py-3">BIN Owes (Exp/Ded)</th>
                  <th className="px-4 py-3">Payable Open</th>
                  <th className="px-4 py-3">Ops / Fin</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {cons.trip_statements.map((st) => (
                  <tr key={st.trip_id}>
                    <td className="px-4 py-3">
                      <Link href={`/trips/${st.trip_id}`} className="font-mono font-bold text-emerald-700 hover:underline">{st.trip_code}</Link>
                      <div className="text-[11px] text-slate-500">{st.vehicle_number} · {st.contract_code || "No Contract"} {st.contract_version_no ? `v${st.contract_version_no}` : ""}</div>
                      {st.is_overridden && <span className="text-[10px] px-1 rounded bg-amber-100 text-amber-800 font-bold">OVERRIDDEN</span>}
                    </td>
                    <td className="px-4 py-3">
                      <div>Rental: {formatINR(st.vendor_owes_bin.vehicle_rental || st.snapshot_vehicle_rental)}</div>
                      <div>Profit: {formatINR(st.vendor_owes_bin.fixed_profit_share || st.snapshot_profit_share)}</div>
                    </td>
                    <td className="px-4 py-3">
                      <div>Recov: {formatINR(st.vendor_owes_bin.company_recoverable_expenses)}</div>
                      <div>Charges: {formatINR(st.vendor_owes_bin.other_charges)}</div>
                    </td>
                    <td className="px-4 py-3 font-bold text-sky-700">{formatINR(st.vendor_owes_bin.outstanding)}</td>
                    <td className="px-4 py-3">
                      <div>Exp: {formatINR(st.bin_owes_vendor.vendor_recoverable_expenses)}</div>
                      <div>Ded/Obl: {formatINR(st.bin_owes_vendor.contractual_obligations)}</div>
                    </td>
                    <td className="px-4 py-3 font-bold text-amber-700">{formatINR(st.bin_owes_vendor.outstanding)}</td>
                    <td className="px-4 py-3">{st.operational_status} / {st.financial_status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {/* Vehicle-Wise Rental Summary */}
            <div className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
              <div className="px-4 py-3 border-b border-slate-200 font-semibold text-sm text-slate-900">Vehicle-Wise Rental Summary</div>
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 border-b text-slate-500 uppercase">
                  <tr>
                    <th className="px-4 py-2.5">Vehicle</th>
                    <th className="px-4 py-2.5">Trips</th>
                    <th className="px-4 py-2.5">Trip Rental</th>
                    <th className="px-4 py-2.5">Profit Share</th>
                    <th className="px-4 py-2.5">Daily Accrual</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {cons.vehicle_rental_summary.map((vr) => (
                    <tr key={vr.truck_id}>
                      <td className="px-4 py-2.5 font-semibold">{vr.vehicle_number}</td>
                      <td className="px-4 py-2.5">{vr.trip_count}</td>
                      <td className="px-4 py-2.5">{formatINR(vr.trip_rental_billed)}</td>
                      <td className="px-4 py-2.5">{formatINR(vr.fixed_profit_share_billed)}</td>
                      <td className="px-4 py-2.5">{formatINR(vr.attendance_daily_rental_accrued)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Fixed Profit-Sharing Summary */}
            <div className="bg-white border border-slate-200 rounded-xl p-4 space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="font-semibold text-sm text-slate-900">Fixed Profit-Sharing Summary</h3>
                <div className="text-xs text-slate-600">
                  Billed: <strong>{formatINR(cons.profit_sharing_summary.total_billed)}</strong> · Open: <strong className="text-sky-700">{formatINR(cons.profit_sharing_summary.total_outstanding)}</strong>
                </div>
              </div>
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 border-b text-slate-500 uppercase">
                  <tr>
                    <th className="px-3 py-2">Contract</th>
                    <th className="px-3 py-2">Trips</th>
                    <th className="px-3 py-2">Snapshot Total</th>
                    <th className="px-3 py-2">Billed</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {cons.profit_sharing_summary.by_contract.map((pc, i) => (
                    <tr key={i}>
                      <td className="px-3 py-2 font-mono font-semibold">{pc.contract_code} v{pc.contract_version_no}</td>
                      <td className="px-3 py-2">{pc.trip_count}</td>
                      <td className="px-3 py-2">{formatINR(pc.snapshot_profit_share_total)}</td>
                      <td className="px-3 py-2 font-bold text-emerald-700">{formatINR(pc.billed_profit_share)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {tab === "ledgers" && (
        <div className="space-y-6">
          <div className="bg-white border border-sky-200 rounded-xl overflow-x-auto">
            <div className="px-4 py-3 border-b border-sky-100 font-semibold text-sm text-sky-900">
              Vendor-Wise Receivable Ledger (Vendor Owes BIN)
            </div>
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 border-b text-slate-500 uppercase">
                <tr>
                  <th className="px-4 py-2.5">Date</th>
                  <th className="px-4 py-2.5">Type</th>
                  <th className="px-4 py-2.5">Trip / Vehicle</th>
                  <th className="px-4 py-2.5">Description</th>
                  <th className="px-4 py-2.5">Debit (+Owes)</th>
                  <th className="px-4 py-2.5">Credit (-Paid)</th>
                  <th className="px-4 py-2.5">Receivable Balance</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {cons.receivable_ledger.length === 0 ? (
                  <tr><td colSpan={7} className="px-4 py-4 text-center text-slate-500">No receivable ledger entries yet.</td></tr>
                ) : cons.receivable_ledger.map((en) => (
                  <tr key={en.id}>
                    <td className="px-4 py-2.5">{en.entry_date}</td>
                    <td className="px-4 py-2.5 font-semibold">{en.entry_type}</td>
                    <td className="px-4 py-2.5">{en.trip_code || "—"} {en.vehicle_number ? `· ${en.vehicle_number}` : ""}</td>
                    <td className="px-4 py-2.5">{en.description}</td>
                    <td className="px-4 py-2.5 text-sky-700">{en.debit_amount > 0 ? formatINR(en.debit_amount) : "—"}</td>
                    <td className="px-4 py-2.5 text-emerald-700">{en.credit_amount > 0 ? formatINR(en.credit_amount) : "—"}</td>
                    <td className="px-4 py-2.5 font-bold">{formatINR(en.bucket_running_balance)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="bg-white border border-amber-200 rounded-xl overflow-x-auto">
            <div className="px-4 py-3 border-b border-amber-100 font-semibold text-sm text-amber-900">
              Vendor-Wise Payable Ledger (BIN Owes Vendor)
            </div>
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 border-b text-slate-500 uppercase">
                <tr>
                  <th className="px-4 py-2.5">Date</th>
                  <th className="px-4 py-2.5">Type</th>
                  <th className="px-4 py-2.5">Trip / Vehicle</th>
                  <th className="px-4 py-2.5">Description</th>
                  <th className="px-4 py-2.5">Debit (-Paid)</th>
                  <th className="px-4 py-2.5">Credit (+Accrued)</th>
                  <th className="px-4 py-2.5">Payable Balance</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {cons.payable_ledger.length === 0 ? (
                  <tr><td colSpan={7} className="px-4 py-4 text-center text-slate-500">No payable ledger entries yet.</td></tr>
                ) : cons.payable_ledger.map((en) => (
                  <tr key={en.id}>
                    <td className="px-4 py-2.5">{en.entry_date}</td>
                    <td className="px-4 py-2.5 font-semibold">{en.entry_type}</td>
                    <td className="px-4 py-2.5">{en.trip_code || "—"} {en.vehicle_number ? `· ${en.vehicle_number}` : ""}</td>
                    <td className="px-4 py-2.5">{en.description}</td>
                    <td className="px-4 py-2.5 text-rose-700">{en.debit_amount > 0 ? formatINR(en.debit_amount) : "—"}</td>
                    <td className="px-4 py-2.5 text-emerald-700">{en.credit_amount > 0 ? formatINR(en.credit_amount) : "—"}</td>
                    <td className="px-4 py-2.5 font-bold">{formatINR(en.bucket_running_balance)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "payments" && (
        <div className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
          <div className="px-4 py-3 border-b border-slate-200 font-semibold text-sm text-slate-900">Payment & Multi-Trip Allocation History</div>
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 border-b text-slate-500 uppercase">
              <tr>
                <th className="px-4 py-2.5">Payment</th>
                <th className="px-4 py-2.5">Direction</th>
                <th className="px-4 py-2.5">Amount</th>
                <th className="px-4 py-2.5">Allocated</th>
                <th className="px-4 py-2.5">Unallocated</th>
                <th className="px-4 py-2.5">Status</th>
                <th className="px-4 py-2.5">Trip / Obligation Breakdown</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {cons.payment_allocation_history.map((p) => (
                <tr key={p.id}>
                  <td className="px-4 py-2.5 font-mono font-semibold">
                    {p.payment_code}
                    <div className="text-[11px] font-normal text-slate-500">{p.payment_date} {p.utr_number ? `· ${p.utr_number}` : ""}</div>
                  </td>
                  <td className="px-4 py-2.5">
                    <span className={`px-1.5 py-0.5 rounded font-semibold ${p.direction === "RECEIVABLE" ? "bg-sky-100 text-sky-800" : "bg-amber-100 text-amber-800"}`}>
                      {p.direction}
                    </span>
                    {p.is_advance && <span className="ml-1 text-[10px] font-bold text-indigo-700">ADV</span>}
                  </td>
                  <td className="px-4 py-2.5 font-semibold">{formatINR(p.amount)}</td>
                  <td className="px-4 py-2.5 text-emerald-700">{formatINR(p.allocated_amount)}</td>
                  <td className="px-4 py-2.5 text-amber-700 font-semibold">{formatINR(p.unallocated_amount)}</td>
                  <td className="px-4 py-2.5">{p.status}</td>
                  <td className="px-4 py-2.5">
                    {p.allocations.length === 0 ? "Unallocated Advance" : p.allocations.map((a) => (
                      <div key={a.id} className={a.is_reversed ? "line-through text-slate-400" : ""}>
                        {a.obligation_code} ({a.trip_code || "No Trip"}): {formatINR(a.allocated_amount)}
                      </div>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === "billing" && (
        <div className="space-y-6">
          {/* Multi-Trip Invoice / Settlement Generation */}
          <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-4">
            <h2 className="font-semibold text-slate-900">Generate Invoice / Settlement / Consolidated Statement (PDF & Excel)</h2>
            <form onSubmit={generateStatement} className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-5 gap-3 items-end">
                <div>
                  <label className="block text-xs font-semibold text-slate-600">Document Category</label>
                  <select value={docCategory} onChange={(e) => setDocCategory(e.target.value as "STATEMENT" | "INVOICE" | "SETTLEMENT")} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm">
                    <option value="INVOICE">INVOICE (Vendor Owes BIN)</option>
                    <option value="SETTLEMENT">SETTLEMENT (BIN Owes Vendor)</option>
                    <option value="STATEMENT">CONSOLIDATED STATEMENT</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-600">Statement Type</label>
                  <select value={stmtType} onChange={(e) => setStmtType(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm">
                    <option value="VENDOR_COLLECTION">Vendor Collection / Invoice</option>
                    <option value="VENDOR_PAYABLE">Vendor Payable / Settlement</option>
                    <option value="VEHICLE_OUTSTANDING">Vehicle-Wise Outstanding</option>
                    <option value="VENDOR_ACKNOWLEDGEMENT">Vendor Acknowledgement</option>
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
                  Generate {docCategory}
                </button>
              </div>

              {cons.trip_statements.length > 0 && (
                <div className="border border-slate-200 rounded-lg p-3 space-y-2">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold text-slate-700">
                      Select Verified Trips for Multi-Trip Consolidated Billing (Optional — leave empty for full period):
                    </span>
                    <span className="text-slate-500">{selectedTripIds.length} trip(s) selected</span>
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2 max-h-48 overflow-y-auto text-xs">
                    {cons.trip_statements.map((st) => (
                      <label key={st.trip_id} className="flex items-start gap-2 p-2 rounded border border-slate-200 bg-slate-50 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={selectedTripIds.includes(st.trip_id)}
                          onChange={() => toggleTrip(st.trip_id)}
                          className="mt-0.5"
                        />
                        <div>
                          <div className="font-mono font-bold text-slate-900">{st.trip_code} ({st.vehicle_number})</div>
                          <div className="text-[11px] text-slate-600">
                            Recv: {formatINR(st.vendor_owes_bin.gross_billed)} · Pay: {formatINR(st.bin_owes_vendor.gross_billed)}
                          </div>
                        </div>
                      </label>
                    ))}
                  </div>
                </div>
              )}
            </form>

            <div className="space-y-2">
              {statements.map((st) => (
                <div key={st.id} className="p-3 rounded-lg border border-slate-200 flex flex-wrap items-center justify-between gap-3 text-xs">
                  <div>
                    <div className="font-mono font-bold text-slate-900">
                      {st.statement_code} · {st.document_category || "STATEMENT"} ({st.statement_type})
                      {(st.selected_trip_ids?.length || 0) > 0 && ` · ${st.selected_trip_ids!.length} Trip(s)`}
                    </div>
                    <div className="text-slate-500">
                      {st.period_start} to {st.period_end} · Open: {formatINR(st.opening_outstanding || 0)} · Charges: {formatINR(st.new_bills || 0)} · Credits: {formatINR(st.credit_notes_amt || 0)} · Payments: {formatINR(st.payments_amt || 0)} · Adj: {formatINR(st.adjustments_amt || 0)} · Closing: <strong>{formatINR(st.closing_balance)}</strong>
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
        </div>
      )}
    </div>
  );
}
