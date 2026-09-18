"use client";

import { useEffect, useState } from "react";
import { Dashboard } from "./dashboard";
import { Sidebar } from "./sidebar";
import { ConsumptionView } from "./workspace-views";
import { PlanView } from "./plan-view";
import { SettingsView } from './settings-view';

export function Workspace() {
  const [active, setActive] = useState("execution");
  const [language, setLanguage] = useState<"zh-CN" | "ja-JP">("zh-CN");
  const [theme, setTheme] = useState<"light" | "dark" | "system">("system");
  const [preferencesReady, setPreferencesReady] = useState(false);

  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      const savedLanguage = localStorage.getItem("yusuan-language");
      const savedTheme = localStorage.getItem("yusuan-theme");
      if (savedLanguage === "zh-CN" || savedLanguage === "ja-JP") setLanguage(savedLanguage);
      if (savedTheme === "light" || savedTheme === "dark" || savedTheme === "system") setTheme(savedTheme);
      setPreferencesReady(true);
    });
    return () => cancelAnimationFrame(frame);
  }, []);

  useEffect(() => {
    if (!preferencesReady) return;
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const apply = () => {
      const resolved = theme === "system" ? (media.matches ? "dark" : "light") : theme;
      document.documentElement.dataset.theme = resolved;
      document.documentElement.style.colorScheme = resolved;
    };
    apply();
    media.addEventListener("change", apply);
    localStorage.setItem("yusuan-theme", theme);
    return () => media.removeEventListener("change", apply);
  }, [preferencesReady, theme]);

  useEffect(() => {
    if (!preferencesReady) return;
    document.documentElement.lang = language;
    localStorage.setItem("yusuan-language", language);
  }, [language, preferencesReady]);

  return (
    <div className="app-shell">
      <Sidebar active={active} onChange={setActive} language={language} />
      {active === "budget" && <PlanView onNavigate={setActive} />}
      {active === "consumption" && <ConsumptionView />}
      {active === "execution" && <Dashboard onNavigate={setActive} />}
      {active === "settings" && <SettingsView language={language} theme={theme} onLanguageChange={setLanguage} onThemeChange={setTheme} />}
    </div>
  );
}
