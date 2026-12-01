import type { Schemas } from "./api/client";

// Finding codes in the precedence the API declares, highest first. The browser tests read this module too.
export const FINDING_CODES: Schemas["FindingCode"][] = [
  "claim_mismatch", "expired_but_flowing", "undeclared_flow", "out_of_scope_attributes", "drift", "version_lag",
  "dormant_agreement", "unverified_agreement", "governed_flow",
];
