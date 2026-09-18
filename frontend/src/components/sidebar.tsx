import { icons } from "./icons";
import { OrganizationMenu } from './organization-menu';

const nav = [
  { id: "budget", zh: ["Plan", "安排这一年"], ja: ["プラン", "一年を組み立てる"], icon: icons.budget },
  { id: "consumption", zh: ["消费", "钱花去了哪"], ja: ["支出", "お金の行き先"], icon: icons.consumption },
  { id: "execution", zh: ["看板", "计划与实际"], ja: ["ダッシュボード", "計画と実績"], icon: icons.execution },
];

export function Sidebar({ active, onChange, language }: { active: string; onChange: (id: string) => void; language: "zh-CN" | "ja-JP" }) {
  const japanese = language === "ja-JP";
  return (
    <aside className="sidebar">
      <div className="brand">
        <span className="brand-mark">予</span>
        <div>
          <strong>予算</strong>
          <small>{japanese ? "暮らしを、見える形に" : "把日子过得明白"}</small>
        </div>
      </div>

      <nav aria-label={japanese ? "メインナビゲーション" : "主导航"}>
        {nav.map((item) => {
          const Icon = item.icon;
          return (
            <button
              className={`nav-item ${active === item.id ? "active" : ""}`}
              key={item.id}
              onClick={() => onChange(item.id)}
              type="button"
            >
              <Icon size={19} strokeWidth={1.8} />
              <span>
                <b>{(japanese ? item.ja : item.zh)[0]}</b>
                <small>{(japanese ? item.ja : item.zh)[1]}</small>
              </span>
            </button>
          );
        })}
      </nav>

      <div className="sidebar-bottom">
        <button className="plain-nav" onClick={()=>onChange('settings')} type="button"><icons.settings size={18} />{japanese ? "設定" : "设置"}</button>
        <OrganizationMenu />
      </div>
    </aside>
  );
}
