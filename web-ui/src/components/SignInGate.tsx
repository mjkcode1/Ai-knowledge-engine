"use client";

import { useEffect, useState } from "react";
import { useIdentity } from "@/lib/useIdentity";
import { applyTheme, getTheme, setTheme, type ThemeMode } from "@/lib/theme";
import { X, KeyRound, Brain } from "lucide-react";

export function SignInGate({ children }: { children: React.ReactNode }) {
  const { identity, loading, error, refresh } = useIdentity();
  const [token, setToken] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const [theme, setThemeState] = useState<ThemeMode>("dark");

  useEffect(() => {
    const t = getTheme();
    setThemeState(t);
    applyTheme(t);
  }, []);

  // MVP: always show app (single-tenant, no auth required)
  const canShowApp = !loading && (!!identity || !error);

  const helpText = submitError || error;

  const login = async () => {
    setSubmitting(true);
    setSubmitError(null);

    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 15000);

    try {
      const res = await fetch("/api/session/login", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ token: token.trim() }),
        signal: controller.signal,
      });
      clearTimeout(timeoutId);
      if (!res.ok)
        throw new Error(
          `${res.status} ${res.statusText}: ${await res.text()}`
        );
      await refresh();
    } catch (e: unknown) {
      clearTimeout(timeoutId);
      if (e instanceof Error && e.name === "AbortError") {
        setSubmitError("Login request timed out.");
      } else {
        setSubmitError(e instanceof Error ? e.message : String(e));
      }
    } finally {
      setSubmitting(false);
    }
  };

  if (canShowApp) return <>{children}</>;

  return (
    <div className="min-h-screen flex items-center justify-center bg-gray-50 dark:bg-black p-6">
      <div className="w-full max-w-lg bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-2xl shadow-xl overflow-hidden">
        <div className="p-6 border-b border-gray-200 dark:border-gray-800 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-blue-600 to-indigo-600 text-white flex items-center justify-center">
              <Brain className="w-5 h-5" />
            </div>
            <div>
              <div className="text-base font-semibold text-gray-900 dark:text-white">
                Self-Learning Agents
              </div>
              <div className="text-xs text-gray-500">
                Paste an admin or team token to continue.
              </div>
            </div>
          </div>

          <button
            className="p-2 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-800"
            onClick={() => {
              setToken("");
              setSubmitError(null);
            }}
            title="Clear"
          >
            <X className="w-4 h-4 text-gray-400" />
          </button>
        </div>

        <div className="p-6 space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1">
              Token
            </label>
            <textarea
              value={token}
              onChange={(e) => setToken(e.target.value)}
              rows={3}
              placeholder="team_token_xxxxx"
              className="w-full p-3 font-mono text-xs rounded-lg border border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-950 focus:outline-none focus:ring-2 focus:ring-blue-500"
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey && token.trim()) {
                  e.preventDefault();
                  login();
                }
              }}
            />
          </div>

          {helpText && (
            <div className="text-sm text-red-600 bg-red-50 dark:bg-red-900/20 border border-red-100 dark:border-red-900/40 rounded-lg p-3">
              {helpText}
            </div>
          )}

          <div className="flex items-center justify-between gap-3 pt-2">
            <button
              onClick={() => {
                const next: ThemeMode = theme === "dark" ? "light" : "dark";
                setThemeState(next);
                setTheme(next);
              }}
              className="px-3 py-2 text-sm font-medium bg-gray-100 dark:bg-gray-800 rounded-lg hover:bg-gray-200 dark:hover:bg-gray-700"
            >
              Theme: {theme === "dark" ? "Dark" : "Light"}
            </button>

            <button
              onClick={login}
              disabled={submitting || !token.trim()}
              className="px-4 py-2 text-sm font-semibold bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-70"
            >
              {submitting ? "Signing in..." : "Continue"}
            </button>
          </div>
        </div>

        <div className="p-4 bg-gray-50 dark:bg-gray-950/30 border-t border-gray-200 dark:border-gray-800 text-xs text-gray-500 flex items-center gap-2">
          <KeyRound className="w-3 h-3" />
          Token is stored in a session cookie.
        </div>
      </div>
    </div>
  );
}
