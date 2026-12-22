# Web UI

Admin console and chat interface. Next.js 15 with pnpm, TailwindCSS v4, and TypeScript.

## Status: BUILT (Phase 4 MVP)

Full web UI with dashboard, chat, knowledge explorer, teaching queue, analytics, and settings.

## How to run

```bash
# With docker compose
docker compose --profile web up web-ui

# Standalone dev mode
cd web-ui && pnpm install && pnpm dev

# Environment variables (optional — defaults to localhost)
CONFIG_SERVICE_URL=http://localhost:8001
AGENT_SERVICE_URL=http://localhost:8003
LEARNING_ENGINE_URL=http://localhost:8002
```

## Architecture

Next.js API routes act as a BFF (Backend for Frontend), proxying requests to the backend services.
Auth uses httpOnly session cookies (`sla_session_token`). Tokens are verified against config-service.

```
Browser → Next.js API Routes → config-service / agent-service / learning-engine
                              ↗ SSE streaming proxy for chat
```

## Pages

| Route | Purpose |
|-------|---------|
| `/` | Dashboard: stats cards (channels, knowledge, questions, pending), activity feed, system status, quick actions |
| `/chat` | Chat with agent via SSE streaming. Use case selector, suggested questions, markdown rendering |
| `/knowledge` | Knowledge base explorer with search, type filter, detail panel. Lists all knowledge nodes |
| `/knowledge/pending` | Teaching queue: approve/reject pending knowledge items. Shows confidence, conflicts |
| `/integrations` | Connect/disconnect data sources (Notion, GitHub, Confluence, Jira, Linear). Validate credentials, trigger sync, view errors |
| `/analytics` | Usage analytics: questions answered, knowledge created, confidence, corrections, escalations, teaching stats |
| `/settings` | Channel configs, API tokens table, general settings (use case, thresholds, schedule) |

## Key Files

| File | Purpose |
|------|---------|
| `src/app/layout.tsx` | Root layout with ThemeProvider, SignInGate, Sidebar |
| `src/app/page.tsx` | Dashboard with stats, activity, system status |
| `src/app/chat/page.tsx` | Chat page with SSE streaming |
| `src/app/knowledge/page.tsx` | Knowledge base explorer |
| `src/app/knowledge/pending/page.tsx` | Teaching review queue |
| `src/app/integrations/page.tsx` | Integrations: connect/disconnect, validate, sync, error display |
| `src/app/analytics/page.tsx` | Analytics dashboard |
| `src/app/settings/page.tsx` | Settings (channels, tokens, general) |
| `src/app/api/chat/stream/route.ts` | SSE proxy to agent-service |
| `src/app/api/identity/route.ts` | Identity proxy to config-service |
| `src/app/api/session/login/route.ts` | Login (sets session cookie) |
| `src/app/api/session/logout/route.ts` | Logout (clears cookie) |
| `src/app/api/_utils/upstream.ts` | Shared upstream service utilities |
| `src/lib/useAgentStream.ts` | SSE streaming hook for chat |
| `src/lib/useIdentity.ts` | Identity/auth hook |
| `src/lib/apiClient.ts` | Fetch wrapper |
| `src/lib/theme.ts` | Theme (dark/light) utilities |
| `src/lib/authToken.ts` | Token storage helpers |
| `src/components/Sidebar.tsx` | Navigation sidebar with mobile menu |
| `src/components/SignInGate.tsx` | Auth gate (token login) |
| `src/components/ThemeProvider.tsx` | Dark mode provider |
| `src/components/ChatMessage.tsx` | Chat message bubble with markdown |
| `src/components/AccountMenu.tsx` | User menu with theme toggle, logout |

## Design System

- **Framework**: TailwindCSS v4 with PostCSS
- **Dark mode**: Class-based (`.dark`), default dark, flash prevention via inline script
- **Colors**: Blue primary (`blue-600`), standard gray scale, status colors
- **Fonts**: Geist Sans + Geist Mono (Google Fonts)
- **Icons**: lucide-react
- **Components**: Cards with `bg-white dark:bg-gray-900 border rounded-xl shadow-sm`
- **Buttons**: `bg-blue-600 text-white rounded-lg hover:bg-blue-700`

## Patterns (ported from IncidentFox)

- **SSE streaming**: `useAgentStream` hook handles SSE parsing, message state, abort control
- **BFF proxy**: Next.js API routes proxy to backend services with auth header forwarding
- **Cookie auth**: Token verified via config-service, stored in httpOnly cookie
- **Theme**: Dark mode with localStorage persistence, MutationObserver for hydration safety
- **Sidebar**: Fixed left nav, mobile hamburger with overlay
- **Responsive**: Mobile-first with `lg:` breakpoints

## Gotchas

- `next.config.ts` rewrites proxy `/api/v1/*` to config-service when `CONFIG_SERVICE_URL` is set
- The chat page uses `useAgentStream` which expects SSE events: `start`, `context`, `delta`, `complete`, `error`
- SignInGate requires config-service `/api/v1/auth/me` to return identity — won't show app without valid token
- Build uses `output: "standalone"` for Docker optimization
