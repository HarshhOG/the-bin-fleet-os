"use client";

import { useState } from "react";
import { apiFetch } from "@/lib/api";

export interface CreatedVendorResult {
  id: string;
  vendor_code: string;
  business_name: string;
  status: string;
}

interface CreateVendorFormProps {
  onSuccess: (vendor: CreatedVendorResult) => void | Promise<void>;
  onCancel?: () => void;
  submitLabel?: string;
}

export function CreateVendorForm({
  onSuccess,
  onCancel,
  submitLabel = "Create Vendor",
}: CreateVendorFormProps) {
  const [vendorCode, setVendorCode] = useState("");
  const [businessName, setBusinessName] = useState("");
  const [contactPhone, setContactPhone] = useState("");
  const [ownerName, setOwnerName] = useState("");
  const [contactEmail, setContactEmail] = useState("");
  const [panNumber, setPanNumber] = useState("");
  const [gstin, setGstin] = useState("");
  const [bankAccountName, setBankAccountName] = useState("");
  const [bankAccountNo, setBankAccountNo] = useState("");
  const [bankIfsc, setBankIfsc] = useState("");
  const [bankName, setBankName] = useState("");
  const [registeredAddress, setRegisteredAddress] = useState("");
  const [creditPeriodDays, setCreditPeriodDays] = useState("30");
  const [tdsRatePct, setTdsRatePct] = useState("1.00");
  const [openingBalance, setOpeningBalance] = useState("0");
  const [paymentTermsDefault, setPaymentTermsDefault] = useState("");
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (submitting) return;
    setError("");
    setSubmitting(true);
    try {
      const created = await apiFetch<CreatedVendorResult>("/vendors", {
        method: "POST",
        body: JSON.stringify({
          vendor_code: vendorCode.trim().toUpperCase(),
          business_name: businessName.trim(),
          contact_phone: contactPhone.trim(),
          owner_name: ownerName.trim() || null,
          contact_email: contactEmail.trim() || null,
          pan_number: panNumber.trim().toUpperCase() || null,
          gstin: gstin.trim().toUpperCase() || null,
          bank_account_name: bankAccountName.trim() || null,
          bank_account_no: bankAccountNo.trim() || null,
          bank_ifsc: bankIfsc.trim().toUpperCase() || null,
          bank_name: bankName.trim() || null,
          registered_address: registeredAddress.trim() || null,
          credit_period_days: Number(creditPeriodDays || 30),
          tds_rate_pct: Number(tdsRatePct || 0),
          opening_balance: Number(openingBalance || 0),
          payment_terms_default: paymentTermsDefault || null,
        }),
      });
      await onSuccess(created);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create vendor");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} className="bg-white border border-slate-200 rounded-xl p-4 space-y-4">
      <div className="flex items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">Create Fleet Vendor</h3>
          <p className="text-xs text-slate-500">Vendor master record for vehicle onboarding, contracts, and ledger settlements</p>
        </div>
        {onCancel && (
          <button
            type="button"
            onClick={onCancel}
            disabled={submitting}
            className="text-xs font-semibold text-slate-500 hover:text-slate-800"
          >
            Cancel
          </button>
        )}
      </div>

      {error && (
        <div role="alert" className="bg-rose-50 border border-rose-200 text-rose-700 px-3 py-2 rounded-lg text-xs">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
        <div>
          <label className="block text-xs font-semibold text-slate-600">Vendor Code *</label>
          <input
            required
            value={vendorCode}
            onChange={(e) => setVendorCode(e.target.value)}
            placeholder="VND-001"
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm uppercase"
          />
        </div>
        <div>
          <label className="block text-xs font-semibold text-slate-600">Business Name *</label>
          <input
            required
            value={businessName}
            onChange={(e) => setBusinessName(e.target.value)}
            placeholder="Sri Balaji Logistics Pvt Ltd"
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
        </div>
        <div>
          <label className="block text-xs font-semibold text-slate-600">Contact Phone *</label>
          <input
            required
            value={contactPhone}
            onChange={(e) => setContactPhone(e.target.value)}
            placeholder="9845011122"
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
        </div>
        <div>
          <label className="block text-xs font-semibold text-slate-600">Owner / Contact Name</label>
          <input
            value={ownerName}
            onChange={(e) => setOwnerName(e.target.value)}
            placeholder="Owner full name"
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
        </div>
        <div>
          <label className="block text-xs font-semibold text-slate-600">Contact Email</label>
          <input
            type="email"
            value={contactEmail}
            onChange={(e) => setContactEmail(e.target.value)}
            placeholder="billing@vendor.com"
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
        </div>
        <div>
          <label className="block text-xs font-semibold text-slate-600">Credit Period (Days)</label>
          <input
            type="number"
            min={0}
            value={creditPeriodDays}
            onChange={(e) => setCreditPeriodDays(e.target.value)}
            className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
          />
        </div>
      </div>

      <div>
        <button
          type="button"
          onClick={() => setShowAdvanced(!showAdvanced)}
          className="text-xs font-semibold text-indigo-700 hover:underline"
        >
          {showAdvanced ? "Hide Tax, Bank & Terms" : "+ Add Tax (PAN/GSTIN), Bank & Financial Terms"}
        </button>
      </div>

      {showAdvanced && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 pt-2 border-t border-slate-100">
          <div>
            <label className="block text-xs font-semibold text-slate-600">PAN Number</label>
            <input
              value={panNumber}
              onChange={(e) => setPanNumber(e.target.value)}
              placeholder="AAACK1234A"
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm uppercase"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">GSTIN</label>
            <input
              value={gstin}
              onChange={(e) => setGstin(e.target.value)}
              placeholder="29AAACK1234A1Z5"
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm uppercase"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">TDS Rate (%)</label>
            <input
              type="number"
              min={0}
              max={100}
              step="0.01"
              value={tdsRatePct}
              onChange={(e) => setTdsRatePct(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Opening Balance (₹)</label>
            <input
              type="number"
              step="0.01"
              value={openingBalance}
              onChange={(e) => setOpeningBalance(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Bank Account Name</label>
            <input
              value={bankAccountName}
              onChange={(e) => setBankAccountName(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Bank Account No</label>
            <input
              value={bankAccountNo}
              onChange={(e) => setBankAccountNo(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Bank IFSC</label>
            <input
              value={bankIfsc}
              onChange={(e) => setBankIfsc(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm uppercase"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Bank Name</label>
            <input
              value={bankName}
              onChange={(e) => setBankName(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600">Default Payment Terms</label>
            <select
              value={paymentTermsDefault}
              onChange={(e) => setPaymentTermsDefault(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            >
              <option value="">None specified</option>
              <option value="BILL_TO_PAY">Bill To Pay</option>
              <option value="TO_PAY">To Pay</option>
              <option value="CREDIT">Credit</option>
              <option value="PAID">Paid</option>
              <option value="CUSTOM">Custom</option>
            </select>
          </div>
          <div className="sm:col-span-2 lg:col-span-3">
            <label className="block text-xs font-semibold text-slate-600">Registered Address</label>
            <input
              value={registeredAddress}
              onChange={(e) => setRegisteredAddress(e.target.value)}
              placeholder="Registered business address"
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
        </div>
      )}

      <div className="flex justify-end gap-2">
        {onCancel && (
          <button
            type="button"
            onClick={onCancel}
            disabled={submitting}
            className="px-3.5 py-2 rounded-lg border border-slate-300 text-xs font-semibold text-slate-700"
          >
            Cancel
          </button>
        )}
        <button
          type="submit"
          disabled={submitting}
          className="px-4 py-2 rounded-lg bg-[#FF5728] text-white text-xs font-semibold hover:opacity-90 disabled:opacity-50"
        >
          {submitting ? "Saving Vendor..." : submitLabel}
        </button>
      </div>
    </form>
  );
}
