import { icons } from "./icons";
import { OrganizationMenu } from './organization-menu';

const nav = [
  { id: "budget", label: "预算", caption: "计划怎么花", icon: icons.budget },
  { id: "consumption", label: "消费", caption: "钱花去了哪", icon: icons.consumption },
  { id: "execution", label: "预算执行", caption: "计划与实际", icon: icons.execution },
];

export function Sidebar({ active, onChange }: { active: string; onChange: (id: string) => void }) {
  return (
    <aside className="sidebar">
      <div className="brand">
        <span className="brand-mark">予</span>
        <div>
          <strong>予算</strong>
          <small>把日子过得明白</small>
        </div>
      </div>

      <nav aria-label="主导航">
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
                <b>{item.label}</b>
                <small>{item.caption}</small>
              </span>
            </button>
          );
        })}
      </nav>

      <div className="sidebar-bottom">
        <button className="plain-nav" onClick={()=>onChange('settings')} type="button"><icons.settings size={18} />设置</button>
        <OrganizationMenu />
      </div>
    </aside>
  );
}
