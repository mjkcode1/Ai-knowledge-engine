import { NextRequest, NextResponse } from "next/server";
import {
  getConfigServiceBaseUrl,
  getLearningEngineBaseUrl,
  getUpstreamAuthHeaders,
} from "../../_utils/upstream";

export const runtime = "nodejs";

const DEFAULT_TEAM_ID =
  process.env.TEAM_ID || "00000000-0000-0000-0000-000000000002";

function getHeaders(req: NextRequest): Record<string, string> {
  const headers = getUpstreamAuthHeaders(req);
  if (!headers.Authorization) {
    headers["X-Team-ID"] = DEFAULT_TEAM_ID;
  }
  return headers;
}

export async function GET(req: NextRequest) {
  const upstream = getConfigServiceBaseUrl();
  const headers = getHeaders(req);

  const res = await fetch(`${upstream}/api/v1/integrations/`, {
    headers: { ...headers, Accept: "application/json" },
  });
  const data = await res.json();
  return NextResponse.json(data, { status: res.status });
}

export async function POST(req: NextRequest) {
  const body = await req.json();

  if (body._action === "validate") {
    const upstream = getLearningEngineBaseUrl();
    const res = await fetch(`${upstream}/api/v1/integrations/validate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ type: body.type, config: body.config }),
    });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  }

  if (body._action === "sync") {
    const upstream = getLearningEngineBaseUrl();
    const res = await fetch(`${upstream}/api/v1/sync/${body.type}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
    });
    const data = await res.json();
    return NextResponse.json(data, { status: res.status });
  }

  const upstream = getConfigServiceBaseUrl();
  const headers = getHeaders(req);
  const res = await fetch(`${upstream}/api/v1/integrations/`, {
    method: "POST",
    headers: { ...headers, "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  return NextResponse.json(data, { status: res.status });
}

export async function DELETE(req: NextRequest) {
  const { searchParams } = new URL(req.url);
  const id = searchParams.get("id");
  if (!id) {
    return NextResponse.json({ success: false, error: "Missing id" }, { status: 400 });
  }

  const upstream = getConfigServiceBaseUrl();
  const headers = getHeaders(req);
  const res = await fetch(`${upstream}/api/v1/integrations/${id}`, {
    method: "DELETE",
    headers,
  });
  const data = await res.json();
  return NextResponse.json(data, { status: res.status });
}
