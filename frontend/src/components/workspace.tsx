"use client";

import { useEffect, useState } from "react";
import { Dashboard } from "./dashboard";
import { Sidebar } from "./sidebar";
import { ConsumptionView } from "./workspace-views";
import { PlanView } from "./plan-view";
import { SettingsView } from './settings-view';
import { useI18n } from '@/i18n';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import './workspace-year.css';

export function Workspace() {
  const [active, setActive] = useState("execution");
  const { language, setLanguage, t } = useI18n();
  const [theme, setTheme] = useState<"light" | "dark" | "system">("system");
  const [preferencesReady, setPreferencesReady] = useState(false);
  const [year, setYear] = useState(new Date().getFullYear());

  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      const savedTheme = localStorage.getItem("yusuan-theme");
      const savedYear = Number(localStorage.getItem("yusuan-year"));
      if (savedTheme === "light" || savedTheme === "dark" || savedTheme === "system") setTheme(savedTheme);
      if (savedYear >= 2000 && savedYear <= 2200) setYear(savedYear);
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
  }, [language, preferencesReady]);

  useEffect(() => { if (preferencesReady) localStorage.setItem("yusuan-year", String(year)); }, [year, preferencesReady]);

  const pageTitle = active === "budget"
    ? t("pageTitles.plan", { year })
    : active === "consumption"
      ? t("pageTitles.consumption", { year })
      : active === "settings"
        ? t("settings.title")
        : t("pageTitles.dashboard", { year });

  return (
    <div className="app-shell">
      <Sidebar active={active} onChange={setActive} />
      <div className="workspace-stage"><header className="workspace-yearbar"><div><h1>{pageTitle}</h1></div>{active!=="settings"&&<div className="year-control"><button aria-label="上一年" title="上一年" onClick={()=>setYear(value=>value-1)}><ChevronLeft size={17}/></button><strong>{year}</strong><button aria-label="下一年" title="下一年" onClick={()=>setYear(value=>value+1)}><ChevronRight size={17}/></button></div>}</header>
      {active === "budget" && <PlanView year={year} onNavigate={setActive} />}
      {active === "consumption" && <ConsumptionView year={year} />}
      {active === "execution" && <Dashboard year={year} onNavigate={setActive} />}
      {active === "settings" && <SettingsView language={language} theme={theme} onLanguageChange={setLanguage} onThemeChange={setTheme} />}</div>
    </div>
  );
}
