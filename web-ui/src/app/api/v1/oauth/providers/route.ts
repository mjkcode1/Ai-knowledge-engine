import { NextRequest, NextResponse } from "next/server";
import { getConfigServiceBaseUrl, getUpstreamAuthHeaders } from "../../../_utils/upstream";

export const runtime = "nodejs";

export async function GET(req: NextRequest) {
  const upstream = getConfigServiceBaseUrl();
  const headers = getUpstreamAuthHeaders(req);

  try {
    const res = await fetch(`${upstream}/api/v1/oauth/providers`, {
      headers: { ...headers, Accept: "application/json" },
    });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  } catch {
    return NextResponse.json({ success: true, result: {} }, { status: 200 });
  }
}
