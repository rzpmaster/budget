"use client";

import { useEffect, useState } from "react";
import { api, type ApiCategory } from "@/lib/api";

type Language = "zh-CN" | "ja-JP";
type Theme = "light" | "dark" | "system";

export function SettingsView({ language, theme, onLanguageChange, onThemeChange }: {
  language: Language;
  theme: Theme;
  onLanguageChange: (language: Language) => void;
  onThemeChange: (theme: Theme) => void;
}) {
  const japanese = language === "ja-JP";
  const [categories, setCategories] = useState<ApiCategory[]>([]);
  const [logs, setLogs] = useState<Awaited<ReturnType<typeof api.audit>>>([]);
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    Promise.all([api.categories(), api.audit()])
      .then(([cats, events]) => { setCategories(cats); setLogs(events); })
      .catch(() => setError(japanese ? "設定を読み込めませんでした" : "设置读取失败"));
  }, [japanese]);

  async function add(event: React.FormEvent) {
    event.preventDefault(); setSaving(true);
    try { await api.createCategory(name.trim()); setCategories(await api.categories()); setName(""); setError(""); }
    catch (e) { setError(e instanceof Error ? e.message : japanese ? "保存できませんでした" : "保存失败"); }
    finally { setSaving(false); }
  }

  const themeOptions: { id: Theme; mark: string; zh: string; ja: string; noteZh: string; noteJa: string }[] = [
    { id: "light", mark: "☀", zh: "浅色", ja: "ライト", noteZh: "纸张与暖白表面", noteJa: "紙と暖色の表面" },
    { id: "dark", mark: "◐", zh: "深色", ja: "ダーク", noteZh: "低亮度深色界面", noteJa: "低輝度の暗い画面" },
    { id: "system", mark: "◒", zh: "跟随系统", ja: "システム", noteZh: "随设备外观切换", noteJa: "端末の設定に連動" },
  ];

  return <main className="main settings-page">
    <header className="topbar"><div><p className="eyebrow">SETTINGS</p><h1>{japanese ? "自分らしい使い方へ。" : "让工作台更合你的习惯。"}</h1></div></header>
    {error && <p className="settings-error" role="alert">{error}</p>}
    <section className="settings-preferences">
      <div className="settings-section-heading"><div><p className="eyebrow">APPEARANCE & LANGUAGE</p><h2>{japanese ? "表示と言語" : "外观与语言"}</h2></div><small>{japanese ? "この端末に保存されます" : "偏好保存在当前设备"}</small></div>
      <div className="preference-row"><div><b>{japanese ? "テーマ" : "主题设置"}</b><p>{japanese ? "画面全体の色と明るさを選びます。" : "控制整个工作台的色彩与明暗。"}</p></div><div className="theme-options">{themeOptions.map(option => <button className={theme === option.id ? "active" : ""} key={option.id} onClick={() => onThemeChange(option.id)} type="button"><span>{option.mark}</span><b>{japanese ? option.ja : option.zh}</b><small>{japanese ? option.noteJa : option.noteZh}</small></button>)}</div></div>
      <div className="preference-row"><div><b>{japanese ? "言語" : "语言设置"}</b><p>{japanese ? "ナビゲーションと設定画面の言語です。" : "选择导航与设置界面的显示语言。"}</p></div><div className="language-options"><button className={language === "zh-CN" ? "active" : ""} onClick={() => onLanguageChange("zh-CN")} type="button"><b>简体中文</b><small>Chinese (Simplified)</small></button><button className={language === "ja-JP" ? "active" : ""} onClick={() => onLanguageChange("ja-JP")} type="button"><b>日本語</b><small>Japanese</small></button></div></div>
    </section>
    <section className="section-block settings-data"><div className="settings-section-heading"><div><p className="eyebrow">CATEGORIES</p><h2>{japanese ? "支出カテゴリ" : "消费分类"}</h2></div></div><p className="category-cloud">{categories.map(category => <span key={category.id} style={{ borderColor: category.color }}>{category.name}</span>)}</p><form onSubmit={add}><label>{japanese ? "新しいカテゴリ" : "新分类"}<input required maxLength={80} value={name} onChange={event => setName(event.target.value)} /></label><button className="primary-button" disabled={saving}>{japanese ? "追加" : "添加分类"}</button></form></section>
    <section className="section-block settings-data"><div className="settings-section-heading"><div><p className="eyebrow">AUDIT TRAIL</p><h2>{japanese ? "最近の変更" : "最近变更记录"}</h2></div></div>{logs.length === 0 ? <p>{japanese ? "変更履歴はありません。" : "暂无变更记录。"}</p> : logs.map(log => <details key={log.id}><summary>{new Date(log.created_at + "Z").toLocaleString(language)} · {log.action}</summary><p>{japanese ? "変更前" : "修改前"}</p><pre>{log.before_json}</pre><p>{japanese ? "変更後" : "修改后"}</p><pre>{log.after_json}</pre></details>)}</section>
  </main>;
}
