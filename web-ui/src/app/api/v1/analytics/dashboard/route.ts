import { NextResponse } from "next/server";

const LEARNING_ENGINE_URL =
  process.env.LEARNING_ENGINE_URL || "http://localhost:8002";
const DEFAULT_TEAM_ID =
  process.env.TEAM_ID || "00000000-0000-0000-0000-000000000002";

export async function GET() {
  try {
    const [statsRes, reportRes] = await Promise.all([
      fetch(
        `${LEARNING_ENGINE_URL}/api/v1/knowledge/stats?team_id=${DEFAULT_TEAM_ID}`,
        { cache: "no-store" }
      ),
      fetch(
        `${LEARNING_ENGINE_URL}/api/v1/report/weekly?team_id=${DEFAULT_TEAM_ID}`,
        { cache: "no-store" }
      ),
    ]);

    const stats = (await statsRes.json()).result || {};
    const report = (await reportRes.json()).result || {};

    return NextResponse.json({
      total_channels: 1,
      total_knowledge_nodes: stats.total_nodes || 0,
      questions_answered_today: report.questions_answered || 0,
      teaching_items_pending: 0,
      avg_confidence: stats.avg_importance || 0,
      active_channels: 1,
    });
  } catch {
    return NextResponse.json({
      total_channels: 0,
      total_knowledge_nodes: 0,
      questions_answered_today: 0,
      teaching_items_pending: 0,
      avg_confidence: 0,
      active_channels: 0,
    });
  }
}
