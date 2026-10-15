"use client";
import { createContext, useContext, useEffect, useMemo, useState } from "react";

type Language = "zh-CN" | "ja-JP";
type Theme = "light" | "dark" | "system";
const messages = {
  "zh-CN": { analysis: "执行分析", consumption: "消费记录", budget: "预算编制", distribution: "消费分发", identity: "组织与权限", settings: "偏好设置", language: "显示语言", theme: "界面主题", light: "浅色", dark: "深色", system: "跟随系统", local: "仅保存在此设备，不影响组织业务数据", logout: "退出登录" },
  "ja-JP": { analysis: "予算分析", consumption: "支出記録", budget: "予算作成", distribution: "支出の振り分け", identity: "組織と権限", settings: "表示設定", language: "表示言語", theme: "テーマ", light: "ライト", dark: "ダーク", system: "システム", local: "この端末にのみ保存され、組織のデータには影響しません", logout: "ログアウト" },
};
type Key = keyof typeof messages["zh-CN"];
const Context = createContext<{language: Language; theme: Theme; setLanguage: (value: Language) => void; setTheme: (value: Theme) => void; t: (key: Key) => string} | null>(null);
export function Preferences({ children }: {children: React.ReactNode}) {
  const [language, setLanguage] = useState<Language>("zh-CN");
  const [theme, setTheme] = useState<Theme>("system");
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      const savedLanguage = localStorage.getItem("budget-language");
      const savedTheme = localStorage.getItem("budget-theme");
      if (savedLanguage === "zh-CN" || savedLanguage === "ja-JP") setLanguage(savedLanguage);
      if (savedTheme === "light" || savedTheme === "dark" || savedTheme === "system") setTheme(savedTheme);
      setReady(true);
    });
    return () => cancelAnimationFrame(frame);
  }, []);
  useEffect(() => {
    if (!ready) return;
    document.documentElement.lang = language;
    localStorage.setItem("budget-language", language);
    localStorage.setItem("budget-theme", theme);
    const query = matchMedia("(prefers-color-scheme: dark)");
    const apply = () => { document.documentElement.dataset.theme = theme === "system" ? query.matches ? "dark" : "light" : theme; };
    apply(); query.addEventListener("change", apply);
    return () => query.removeEventListener("change", apply);
  }, [language, theme, ready]);
  const value = useMemo(() => ({ language, theme, setLanguage, setTheme, t: (key: Key) => messages[language][key] }), [language, theme]);
  return <Context.Provider value={value}>{children}</Context.Provider>;
}
export function usePreferences() { const context = useContext(Context); if (!context) throw new Error("Missing Preferences"); return context; }
