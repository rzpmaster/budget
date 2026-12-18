"use client";
import {NextIntlClientProvider, useTranslations} from "next-intl";
import {catalogs, isLocale, type Locale} from "@/i18n/catalogs";
import { createContext, useContext, useEffect, useMemo, useState } from "react";

type Language = Locale;
type Theme = "light" | "dark" | "system";
const Context = createContext<{language: Language; theme: Theme; setLanguage: (value: Language) => void; setTheme: (value: Theme) => void} | null>(null);
export function Preferences({ children }: {children: React.ReactNode}) {
  const [language, setLanguage] = useState<Language>("zh-CN");
  const [theme, setTheme] = useState<Theme>("system");
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      try {
        const savedLanguage = localStorage.getItem("budget-language");
        const savedTheme = localStorage.getItem("budget-theme");
        if (isLocale(savedLanguage)) setLanguage(savedLanguage);
        if (savedTheme === "light" || savedTheme === "dark" || savedTheme === "system") setTheme(savedTheme);
      } catch { /* Use defaults when the browser blocks storage. */ }
      setReady(true);
    });
    return () => cancelAnimationFrame(frame);
  }, []);
  useEffect(() => {
    if (!ready) return;
    document.documentElement.lang = language;
    document.title = catalogs[language].metadata.title;
    document.querySelector('meta[name="description"]')?.setAttribute("content", catalogs[language].metadata.description);
    try {
      localStorage.setItem("budget-language", language);
      localStorage.setItem("budget-theme", theme);
    } catch { /* In-memory preferences still work. */ }
    const query = matchMedia("(prefers-color-scheme: dark)");
    const apply = () => { document.documentElement.dataset.theme = theme === "system" ? query.matches ? "dark" : "light" : theme; };
    apply(); query.addEventListener("change", apply);
    return () => query.removeEventListener("change", apply);
  }, [language, theme, ready]);
  const value = useMemo(() => ({language, theme, setLanguage, setTheme}), [language, theme]);
  return <NextIntlClientProvider locale={language} messages={catalogs[language]} timeZone="Asia/Shanghai"><Context.Provider value={value}>{children}</Context.Provider></NextIntlClientProvider>;
}
export function usePreferences() { const context = useContext(Context); const t = useTranslations("navigation"); if (!context) throw new Error("Missing Preferences"); return {...context, t}; }
