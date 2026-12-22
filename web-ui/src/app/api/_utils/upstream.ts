import { NextRequest } from "next/server";

export const runtime = "nodejs";

export function getConfigServiceBaseUrl() {
  return process.env.CONFIG_SERVICE_URL || "http://localhost:8001";
}

export function getAgentServiceBaseUrl() {
  return process.env.AGENT_SERVICE_URL || "http://localhost:8003";
}

export function getLearningEngineBaseUrl() {
  return process.env.LEARNING_ENGINE_URL || "http://localhost:8002";
}

export function getUpstreamAuthHeaders(
  req: NextRequest
): Record<string, string> {
  const headers: Record<string, string> = {};

  const auth = req.headers.get("authorization");
  if (auth && auth.toLowerCase().startsWith("bearer ")) {
    headers.Authorization = auth;
  }

  if (!headers.Authorization) {
    const cookieToken = req.cookies.get("sla_session_token")?.value;
    if (cookieToken) {
      headers.Authorization = `Bearer ${cookieToken}`;
    }
  }

  return headers;
}
