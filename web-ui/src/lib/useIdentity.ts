"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "./apiClient";

export type Identity = {
  role: "admin" | "team";
  auth_kind: "admin_token" | "team_token";
  org_id?: string | null;
  team_id?: string | null;
  can_write: boolean;
};

export function useIdentity() {
  const [identity, setIdentity] = useState<Identity | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const refresh = async () => {
    setLoading(true);
    setError(null);

    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 15000);

    try {
      const res = await apiFetch("/api/identity", {
        cache: "no-store",
        signal: controller.signal,
      });
      clearTimeout(timeoutId);

      if (res.ok) {
        const json = (await res.json()) as Identity;
        setIdentity(json);
        setLoading(false);
        return;
      }
      if (res.status === 401 || res.status === 403) {
        setIdentity(null);
        setError(null);
        setLoading(false);
        return;
      }
      setIdentity(null);
      setError(`Unable to determine identity (${res.status}).`);
    } catch (e: unknown) {
      clearTimeout(timeoutId);
      setIdentity(null);
      if (e instanceof Error && e.name === "AbortError") {
        setError("Request timed out. Check your network connection.");
      } else {
        setError(e instanceof Error ? e.message : String(e));
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return { identity, error, loading, refresh };
}
