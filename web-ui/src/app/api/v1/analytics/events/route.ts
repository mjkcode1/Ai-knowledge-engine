import { NextResponse } from "next/server";

export async function GET() {
  // MVP: return empty events list — real implementation would query usage_events table
  return NextResponse.json({
    result: [],
    total: 0,
  });
}
