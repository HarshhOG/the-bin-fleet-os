export interface LiabilityOption {
  code: string;
  label: string;
  party_type?: string;
}

export interface BootstrapLiabilityShape {
  liability_parties?: Array<{
    id: string;
    code: string;
    name: string;
    party_type: string;
  }>;
  configurable_options?: {
    responsible_parties?: Array<{ code: string; label: string; party_type?: string }>;
  };
}

export function buildExpenseCategoryCreatePayload(input: {
  categoryName: string;
  categoryCode?: string;
  requiresReceipt?: boolean;
}): {
  category_name: string;
  category_code?: string;
  requires_receipt: boolean;
} {
  const category_name = input.categoryName.trim();
  if (!category_name) {
    throw new Error("Category Name is required");
  }
  const code = input.categoryCode?.trim().toUpperCase();
  const payload: {
    category_name: string;
    category_code?: string;
    requires_receipt: boolean;
  } = {
    category_name,
    requires_receipt: input.requiresReceipt ?? true,
  };
  if (code) {
    payload.category_code = code;
  }
  return payload;
}

export function buildLiabilityPartyCreatePayload(input: {
  partyName: string;
  partyType: string;
  description?: string;
  partyCode?: string;
}): {
  party_name: string;
  party_type: string;
  description?: string;
  party_code?: string;
} {
  const party_name = input.partyName.trim();
  if (!party_name) {
    throw new Error("Liability Party Name is required");
  }
  const party_type = (input.partyType || "OTHER").trim().toUpperCase() || "OTHER";
  const payload: {
    party_name: string;
    party_type: string;
    description?: string;
    party_code?: string;
  } = {
    party_name,
    party_type,
  };
  const desc = input.description?.trim();
  if (desc) payload.description = desc;
  const code = input.partyCode?.trim().toUpperCase();
  if (code) payload.party_code = code;
  return payload;
}

export function resolveEffectiveLiabilityOptions(
  bootstrap: BootstrapLiabilityShape | null | undefined,
): LiabilityOption[] {
  if (!bootstrap) return [];
  if (bootstrap.liability_parties && bootstrap.liability_parties.length > 0) {
    return bootstrap.liability_parties.map((lp) => ({
      code: lp.code,
      label: lp.name,
      party_type: lp.party_type,
    }));
  }
  return (bootstrap.configurable_options?.responsible_parties || []).map((p) => ({
    code: p.code,
    label: p.label,
    party_type: p.party_type,
  }));
}

export function getConfigTypeLabel(configGroup: string): string {
  switch (configGroup) {
    case "SLA_RULES":
      return "SLA Rules";
    case "TRANSIT_RULES":
      return "Transit Rules";
    case "IDLE_POLICY":
      return "Idle Rules";
    default:
      return "System Policy";
  }
}

export function buildUserUpdatePayload(input: {
  fullName: string;
  email: string;
  phone?: string;
  department?: string;
  designation?: string;
  roleCodes: string[];
  teamId?: string | null;
  status: string;
}): {
  full_name: string;
  email: string;
  phone: string;
  department: string;
  designation: string;
  role_codes: string[];
  team_id: string | null;
  status: string;
} {
  const full_name = input.fullName.trim();
  if (!full_name) {
    throw new Error("Full name is required");
  }
  const email = input.email.trim().toLowerCase();
  if (!email || !email.includes("@") || email.startsWith("@") || email.endsWith("@")) {
    throw new Error("Valid email address is required");
  }
  const role_codes = Array.from(new Set(input.roleCodes.map((r) => r.trim()).filter(Boolean)));
  if (role_codes.length === 0) {
    throw new Error("Select at least one role");
  }
  return {
    full_name,
    email,
    phone: input.phone?.trim() || "",
    department: input.department?.trim() || "Operations",
    designation: input.designation?.trim() || "Logistics Executive",
    role_codes,
    team_id: input.teamId?.trim() || null,
    status: input.status.trim().toUpperCase(),
  };
}
