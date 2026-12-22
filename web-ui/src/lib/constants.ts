/**
 * Single-tenant MVP defaults.
 * When multi-tenant is implemented, these will come from session/auth.
 */
export const DEFAULT_TEAM_ID =
  process.env.NEXT_PUBLIC_TEAM_ID || "00000000-0000-0000-0000-000000000002";

export const DEFAULT_ORG_ID =
  process.env.NEXT_PUBLIC_ORG_ID || "00000000-0000-0000-0000-000000000001";
