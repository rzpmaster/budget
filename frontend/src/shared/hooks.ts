"use client";
import { useEffect, useState } from "react";
import { api } from "./api";

export function useLoad<T>(path: string | null, revision = 0) {
  const key = `${path}:${revision}`;
  const [result, setResult] = useState<{key: string; data?: T; error?: string}>({key: ""});
  useEffect(() => {
    if (path === null) return;
    const controller = new AbortController();
    api<T>(path, { signal: controller.signal }).then(data => setResult({ key, data })).catch(error => {
      if (!controller.signal.aborted) setResult({ key, error: error instanceof Error ? error.message : "connectionFailed" });
    });
    return () => controller.abort();
  }, [path, key]);
  if (path === null) return {data: undefined, error: undefined, loading: false};
  return { data: result.key === key ? result.data : undefined, error: result.key === key ? result.error : undefined, loading: result.key !== key };
}

export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true); setError("");
    try { await action(); } catch (error) { setError(error instanceof Error ? error.message : "operationFailed"); }
    finally { setBusy(false); }
  }
  return { busy, error, run, clear: () => setError("") };
}
