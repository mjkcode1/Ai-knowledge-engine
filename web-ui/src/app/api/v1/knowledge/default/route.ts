import { NextRequest, NextResponse } from "next/server";

export const dynamic = "force-dynamic";
export const fetchCache = "force-no-store";

const LEARNING_ENGINE_URL =
  process.env.LEARNING_ENGINE_URL || "http://localhost:8002";
const DEFAULT_TEAM_ID =
  process.env.TEAM_ID || "00000000-0000-0000-0000-000000000002";

export async function GET(req: NextRequest) {
  const { searchParams } = new URL(req.url);
  const action = searchParams.get("action") || "";
  const search = searchParams.get("search") || searchParams.get("q") || "";
  const limit = searchParams.get("limit") || "50";

  try {
    if (action === "stats") {
      const res = await fetch(
        `${LEARNING_ENGINE_URL}/api/v1/knowledge/stats?team_id=${DEFAULT_TEAM_ID}`,
        { cache: "no-store" }
      );
      const data = await res.json();
      const s = data.result || {};
      return NextResponse.json({
        result: {
          total_nodes: s.total_nodes || 0,
          avg_importance: s.avg_importance || 0,
        },
      });
    }

    if (action === "tree") {
      const res = await fetch(
        `${LEARNING_ENGINE_URL}/api/v1/tree/structure?team_id=${DEFAULT_TEAM_ID}`,
        { cache: "no-store" }
      );
      const data = await res.json();
      return NextResponse.json(data);
    }

    if (action === "search" && search) {
      const res = await fetch(
        `${LEARNING_ENGINE_URL}/api/v1/knowledge/search?team_id=${DEFAULT_TEAM_ID}&q=${encodeURIComponent(search)}&limit=${limit}&_t=${Date.now()}`,
        { cache: "no-store" }
      );
      const data = await res.json();
      return NextResponse.json(data);
    }

    // Default: list knowledge nodes
    const ts = Date.now();
    const searchUrl = `${LEARNING_ENGINE_URL}/api/v1/knowledge/search?team_id=${DEFAULT_TEAM_ID}&q=knowledge&limit=${limit}&_t=${ts}`;
    const res = await fetch(searchUrl, { cache: "no-store" });
    const rawText = await res.text();
    let data;
    try {
      data = JSON.parse(rawText);
    } catch {
      data = { result: [] };
    }
    const items = data.result || [];

    const statsRes = await fetch(
      `${LEARNING_ENGINE_URL}/api/v1/knowledge/stats?team_id=${DEFAULT_TEAM_ID}`,
      { cache: "no-store" }
    );
    const statsData = await statsRes.json();
    const stats = statsData.result || {};

    return NextResponse.json({
      result: {
        nodes: items.map((item: Record<string, unknown>) => ({
          id: item.node_id || item.id || "",
          team_id: DEFAULT_TEAM_ID,
          knowledge_type:
            (item.metadata as Record<string, unknown>)?.knowledge_type ||
            "factual",
          title: ((item.text as string) || "").slice(0, 80),
          content: item.text || "",
          confidence: item.score || item.combined_score || 0.5,
          source_type:
            (item.metadata as Record<string, unknown>)?.source_type || "slack",
          tags:
            (item.metadata as Record<string, unknown>)?.topics || [],
          layer: 0,
          created_at:
            (item.metadata as Record<string, unknown>)?.created_at || "",
          updated_at:
            (item.metadata as Record<string, unknown>)?.updated_at || "",
        })),
        total: stats.total_nodes || items.length,
      },
    });
  } catch (err) {
    return NextResponse.json(
      { error: "Failed to fetch knowledge", details: String(err) },
      { status: 502 }
    );
  }
}

export async function POST(req: NextRequest) {
  try {
    const body = await req.json();
    const action = body.action || "";

    if (action === "ingest-file") {
      const res = await fetch(`${LEARNING_ENGINE_URL}/api/v1/ingest/file`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          team_id: body.team_id || DEFAULT_TEAM_ID,
          content: body.content,
          filename: body.filename,
        }),
      });
      const data = await res.json();
      return NextResponse.json(data);
    }

    if (action === "ingest-url") {
      const res = await fetch(`${LEARNING_ENGINE_URL}/api/v1/ingest/url`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          team_id: body.team_id || DEFAULT_TEAM_ID,
          url: body.url,
        }),
      });
      const data = await res.json();
      return NextResponse.json(data);
    }

    if (action === "build-tree") {
      const res = await fetch(
        `${LEARNING_ENGINE_URL}/api/v1/tree/build?team_id=${DEFAULT_TEAM_ID}`,
        { method: "POST" }
      );
      const data = await res.json();
      return NextResponse.json(data);
    }

    return NextResponse.json({ error: "Unknown action" }, { status: 400 });
  } catch (err) {
    return NextResponse.json(
      { error: "Failed to process request", details: String(err) },
      { status: 502 }
    );
  }
}
