import { NextRequest, NextResponse } from "next/server";

export async function GET(req: NextRequest) {
  // MVP: single-tenant mode — always return default identity
  // In production, this would verify the session cookie against config-service
  const token = req.cookies.get("sla_session_token")?.value;

  return NextResponse.json({
    role: "admin",
    auth_kind: "admin_token",
    org_id: "00000000-0000-0000-0000-000000000001",
    team_id: process.env.TEAM_ID || "00000000-0000-0000-0000-000000000002",
    can_write: true,
    authenticated: !!token,
  });
}
