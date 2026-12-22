import { NextRequest, NextResponse } from "next/server";
import { getConfigServiceBaseUrl } from "../../../_utils/upstream";

export const runtime = "nodejs";

export async function GET(req: NextRequest) {
  const upstream = getConfigServiceBaseUrl();
  const { searchParams } = new URL(req.url);
  const code = searchParams.get("code") || "";
  const state = searchParams.get("state") || "";

  const res = await fetch(
    `${upstream}/api/v1/oauth/callback/google?code=${encodeURIComponent(code)}&state=${encodeURIComponent(state)}`,
    { redirect: "manual" }
  );

  const location = res.headers.get("location");
  if (location) {
    return NextResponse.redirect(location);
  }

  return NextResponse.redirect(new URL("/integrations?error=google_callback_failed", req.url));
}
