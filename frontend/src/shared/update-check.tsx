"use client";

import { useEffect, useRef, useState } from "react";
import { RefreshCw } from "lucide-react";
import { useTranslations } from "next-intl";
import { api, ApiError, write } from "./api";
import { useWorkspace } from "./context";

const currentVersion = process.env.NEXT_PUBLIC_APP_VERSION ?? "local";
const updateEnabled = process.env.NEXT_PUBLIC_UPDATE_ENABLED === "true";

type Release = { version: string; api_version: string; web_version: string };
type Status = { api_version: string; failed_version: string | null; updating: boolean };
type Phase = "idle" | "checking" | "available" | "updating" | "current" | "failed" |
  "disabled" | "incomplete" | "changed" | "timeout" | "busy" | "denied" | "registry";

function errorPhase(error: unknown): Phase {
  if (error instanceof ApiError) {
    if (error.status === 403) return "denied";
    switch (error.message) {
      case "updates_disabled": return "disabled";
      case "release_incomplete": return "incomplete";
      case "release_changed": return "changed";
      case "update_in_progress": return "busy";
      case "already_current": return "current";
      case "registry_unavailable": return "registry";
    }
  }
  return "failed";
}

export function UpdateCheck() {
  const text = useTranslations("updates");
  const { organization, user } = useWorkspace();
  const path = `/organizations/${organization.id}/system/update`;
  const [phase, setPhase] = useState<Phase>("idle");
  const [target, setTarget] = useState("");
  const waiting = useRef(false);

  useEffect(() => {
    if (phase !== "updating") return;
    const controller = new AbortController();
    const deadline = Date.now() + 180_000;
    let timer: number;
    async function poll() {
      if (controller.signal.aborted) return;
      if (Date.now() >= deadline) {
        setPhase("timeout");
        return;
      }
      try {
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(5000)]);
        const status = await api<Status>(path + "/status", {signal});
        if (status.failed_version === target) {
          setPhase("failed");
          return;
        }
        if (status.api_version === target) {
          const response = await fetch("/build-info.json", {cache: "no-store", signal});
          if (response.ok && (await response.json()).version === target && !controller.signal.aborted) {
            window.location.reload();
            return;
          }
        }
      } catch (error) {
        if (error instanceof ApiError && error.status === 403) {
          setPhase("denied");
          return;
        }
        // Both containers can be briefly unreachable during deployment.
      }
      if (!controller.signal.aborted) timer = window.setTimeout(poll, 3000);
    }
    timer = window.setTimeout(poll, 2000);
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [phase, path, target]);

  async function handleClick() {
    if (waiting.current) return;
    waiting.current = true;
    try {
      if (phase === "available") {
        await write(path, "POST", {version: target});
        setPhase("updating");
      } else {
        setPhase("checking");
        const release = await api<Release>(path, {signal: AbortSignal.timeout(30000)});
        if (release.version === release.api_version && release.version === release.web_version) {
          if (release.version !== currentVersion) window.location.reload();
          setPhase("current");
        } else {
          setTarget(release.version);
          setPhase("available");
        }
      }
    } catch (error) {
      setPhase(errorPhase(error));
    } finally {
      waiting.current = false;
    }
  }

  const canUpdate = user.is_super_admin && updateEnabled && phase !== "denied";
  const busy = phase === "checking" || phase === "updating";
  return <section className="update-check">
    <div>
      <h3>{text("title")}</h3>
      <p title={currentVersion}>{text("currentVersion", {version: currentVersion.slice(0, 8)})}</p>
      {user.is_super_admin && <small role="status">{!updateEnabled ? text("sourceBuild") :
        phase === "available" ? text("available", {version: target.slice(0, 8)}) : text(phase)}</small>}
    </div>
    {canUpdate && <button type="button" onClick={() => void handleClick()} disabled={busy}>
      <RefreshCw size={16} className={busy ? "automatic-spinning" : undefined}/>
      {text(phase === "available" ? "install" : busy ? phase : "check")}
    </button>}
  </section>;
}
