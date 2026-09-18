"use client";

import { useEffect, useState } from "react";
import { api, type ApiCategory } from "@/lib/api";
import { useI18n, type Language } from "@/i18n";

type Theme = "light" | "dark" | "system";

export function SettingsView({ language, theme, onLanguageChange, onThemeChange }: {
  language: Language;
  theme: Theme;
  onLanguageChange: (language: Language) => void;
  onThemeChange: (theme: Theme) => void;
}) {
  const {t}=useI18n();
  const [categories, setCategories] = useState<ApiCategory[]>([]);
  const [logs, setLogs] = useState<Awaited<ReturnType<typeof api.audit>>>([]);
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    Promise.all([api.categories(), api.audit()])
      .then(([cats, events]) => { setCategories(cats); setLogs(events); })
      .catch(() => setError(t("settings.loadError")));
  }, [t]);

  async function add(event: React.FormEvent) {
    event.preventDefault(); setSaving(true);
    try { await api.createCategory(name.trim()); setCategories(await api.categories()); setName(""); setError(""); }
    catch (e) { setError(e instanceof Error ? e.message : t("settings.saveError")); }
    finally { setSaving(false); }
  }

  const themeOptions = [{id:"light" as Theme,mark:"☀"},{id:"dark" as Theme,mark:"◐"},{id:"system" as Theme,mark:"◒"}];

  return <main className="main settings-page">
    <header className="topbar"><div><p className="eyebrow">SETTINGS</p><h1>{t("settings.title")}</h1></div></header>
    {error && <p className="settings-error" role="alert">{error}</p>}
    <section className="settings-preferences">
      <div className="settings-section-heading"><div><p className="eyebrow">APPEARANCE & LANGUAGE</p><h2>{t("settings.appearance")}</h2></div><small>{t("settings.local")}</small></div>
      <div className="preference-row"><div><b>{t("settings.theme")}</b><p>{t("settings.themeNote")}</p></div><div className="theme-options">{themeOptions.map(option => <button className={theme === option.id ? "active" : ""} key={option.id} onClick={() => onThemeChange(option.id)} type="button"><span>{option.mark}</span><b>{t(`settings.${option.id}`)}</b><small>{t(`settings.${option.id}Note`)}</small></button>)}</div></div>
      <div className="preference-row"><div><b>{t("settings.language")}</b><p>{t("settings.languageNote")}</p></div><div className="language-options"><button className={language === "zh-CN" ? "active" : ""} onClick={() => onLanguageChange("zh-CN")} type="button"><b>{t("settings.chinese")}</b><small>Chinese (Simplified)</small></button><button className={language === "en-US" ? "active" : ""} onClick={() => onLanguageChange("en-US")} type="button"><b>{t("settings.english")}</b><small>English (US)</small></button></div></div>
    </section>
    <section className="section-block settings-data"><div className="settings-section-heading"><div><p className="eyebrow">CATEGORIES</p><h2>{t("settings.categories")}</h2></div></div><p className="category-cloud">{categories.map(category => <span key={category.id} style={{ borderColor: category.color }}>{category.name}</span>)}</p><form onSubmit={add}><label>{t("settings.newCategory")}<input required maxLength={80} value={name} onChange={event => setName(event.target.value)} /></label><button className="primary-button" disabled={saving}>{t("settings.addCategory")}</button></form></section>
    <section className="section-block settings-data"><div className="settings-section-heading"><div><p className="eyebrow">AUDIT TRAIL</p><h2>{t("settings.audit")}</h2></div></div>{logs.length === 0 ? <p>{t("settings.noAudit")}</p> : logs.map(log => <details key={log.id}><summary>{new Date(log.created_at + "Z").toLocaleString(language)} · {log.action}</summary><p>{t("settings.before")}</p><pre>{log.before_json}</pre><p>{t("settings.after")}</p><pre>{log.after_json}</pre></details>)}</section>
  </main>;
}
