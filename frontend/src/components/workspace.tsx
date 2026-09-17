"use client";

import { useState } from "react";
import { Dashboard } from "./dashboard";
import { Sidebar } from "./sidebar";
import { BudgetView, ConsumptionView } from "./workspace-views";
import { SettingsView } from './settings-view';

export function Workspace() {
  const [active, setActive] = useState("execution");

  return (
    <div className="app-shell">
      <Sidebar active={active} onChange={setActive} />
      {active === "budget" && <BudgetView onNavigate={setActive} />}
      {active === "consumption" && <ConsumptionView />}
      {active === "execution" && <Dashboard onNavigate={setActive} />}
      {active === "settings" && <SettingsView />}
    </div>
  );
}
