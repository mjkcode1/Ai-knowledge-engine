import { NextRequest } from "next/server";
import { getAgentServiceBaseUrl } from "@/app/api/_utils/upstream";

export const runtime = "nodejs";

export async function POST(request: NextRequest) {
  // MVP: no auth required (single-tenant)
  const token = request.cookies.get("sla_session_token")?.value || "mvp";

  try {
    const body = await request.json();
    const {
      team_id,
      channel_id,
      message,
      use_case = "helpdesk",
      conversation_history = [],
    } = body;

    if (!message) {
      return new Response(JSON.stringify({ error: "Missing message" }), {
        status: 400,
        headers: { "Content-Type": "application/json" },
      });
    }

    const agentServiceUrl = getAgentServiceBaseUrl();
    const upstreamUrl = `${agentServiceUrl}/api/v1/chat`;

    const upstreamRes = await fetch(upstreamUrl, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({
        team_id: team_id || "default",
        channel_id,
        message,
        use_case,
        conversation_history,
        stream: true,
      }),
    });

    if (!upstreamRes.ok) {
      const errorText = await upstreamRes.text();
      return new Response(
        JSON.stringify({
          error: errorText || `Upstream error: ${upstreamRes.status}`,
        }),
        {
          status: upstreamRes.status,
          headers: { "Content-Type": "application/json" },
        }
      );
    }

    const { readable, writable } = new TransformStream();
    const writer = writable.getWriter();

    (async () => {
      const reader = upstreamRes.body?.getReader();
      if (!reader) {
        await writer.close();
        return;
      }

      try {
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          await writer.write(value);
        }
      } catch {
        // connection closed
      } finally {
        await writer.close();
      }
    })();

    return new Response(readable, {
      headers: {
        "Content-Type": "text/event-stream",
        "Cache-Control": "no-cache",
        Connection: "keep-alive",
        "X-Accel-Buffering": "no",
      },
    });
  } catch (e: unknown) {
    const errorMessage =
      e instanceof Error ? e.message : "Failed to stream agent";
    return new Response(JSON.stringify({ error: errorMessage }), {
      status: 500,
      headers: { "Content-Type": "application/json" },
    });
  }
}
