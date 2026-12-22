import { NextRequest, NextResponse } from "next/server";
import { getConfigServiceBaseUrl } from "@/app/api/_utils/upstream";

export async function POST(req: NextRequest) {
  try {
    const { token } = await req.json();
    if (!token) {
      return NextResponse.json({ error: "Missing token" }, { status: 400 });
    }

    const baseUrl = getConfigServiceBaseUrl();
    const verifyRes = await fetch(new URL("/api/v1/auth/me", baseUrl), {
      method: "GET",
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
    });

    if (!verifyRes.ok) {
      return NextResponse.json(
        { error: "Invalid token" },
        { status: verifyRes.status }
      );
    }

    const identity = await verifyRes.json();
    const res = NextResponse.json({ ok: true, identity });

    res.cookies.set("sla_session_token", token, {
      httpOnly: true,
      secure: process.env.NODE_ENV === "production",
      sameSite: "lax",
      path: "/",
      maxAge: 60 * 60 * 24 * 30,
    });

    return res;
  } catch (err: unknown) {
    return NextResponse.json(
      { error: err instanceof Error ? err.message : String(err) },
      { status: 500 }
    );
  }
}
