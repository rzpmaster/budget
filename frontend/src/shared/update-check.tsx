"use client";

import { useState } from "react";
import { RefreshCw } from "lucide-react";
import { useTranslations } from "next-intl";
import { write } from "./api";
import { useWorkspace } from "./context";

const currentVersion = process.env.NEXT_PUBLIC_APP_VERSION ?? "local";
const updateEnabled = process.env.NEXT_PUBLIC_UPDATE_ENABLED === "true";

export function UpdateCheck() {
  const text = useTranslations("updates");
  const { organization } = useWorkspace();
  const [state, setState] = useState<"idle" | "updating" | "current" | "failed">("idle");

  const waitForNewBuild = async () => {
    for (let attempt = 0; attempt < 20; attempt += 1) {
      await new Promise<void>(resolve => window.setTimeout(resolve, 2_000));
      try {
        const response = await fetch("/build-info.json?check=" + Date.now(), { cache: "no-store" });
        const release: unknown = await response.json();
        if (response.ok && typeof release === "object" && release !== null && typeof (release as { version?: unknown }).version === "string" && (release as { version: string }).version !== currentVersion) {
          window.location.reload();
          return;
        }
      } catch {
        // The web container is briefly unavailable while the updater recreates it.
      }
    }
    setState("current");
  };

  const requestUpdate = async () => {
    setState("updating");
    try {
      await write("/organizations/" + organization.id + "/system/update", "POST");
      void waitForNewBuild();
    } catch {
      setState("failed");
    }
  };

  if (!updateEnabled) return <section className="update-check"><div><h3>{text("title")}</h3><p>{text("currentVersion", { version: currentVersion })}</p><small>{text("sourceBuild")}</small></div></section>;

  const isAdmin = organization.role === "admin";
  const label = state === "updating" ? text("checking") : text("checkAndUpdate");
  const status = !isAdmin ? text("adminOnly") : state === "updating" ? text("updateStarted") : state === "current" ? text("upToDate") : state === "failed" ? text("checkFailed") : text("checkHelp");

  return <section className="update-check"><div><h3>{text("title")}</h3><p>{text("currentVersion", { version: currentVersion })}</p><small>{status}</small></div><button onClick={() => void requestUpdate()} disabled={!isAdmin || state === "updating"}><RefreshCw size={16} className={state === "updating" ? "automatic-spinning" : undefined}/>{label}</button></section>;
}
