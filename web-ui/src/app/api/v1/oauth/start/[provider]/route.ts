import { NextRequest, NextResponse } from "next/server";
import { getConfigServiceBaseUrl, getUpstreamAuthHeaders } from "../../../../_utils/upstream";

export const runtime = "nodejs";

export async function GET(
  req: NextRequest,
  { params }: { params: Promise<{ provider: string }> }
) {
  const { provider } = await params;
  const upstream = getConfigServiceBaseUrl();
  const headers = getUpstreamAuthHeaders(req);

  const res = await fetch(`${upstream}/api/v1/oauth/start/${provider}`, {
    headers,
    redirect: "manual",
  });

  const location = res.headers.get("location");
  if (location) {
    return NextResponse.redirect(location);
  }

  return NextResponse.json(
    { success: false, error: "OAuth flow failed to start" },
    { status: 500 }
  );
}
