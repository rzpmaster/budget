import { icons } from "./icons";
import { OrganizationMenu } from './organization-menu';
import { useI18n } from '@/i18n';

const nav = [{id:"budget",key:"plan",icon:icons.budget},{id:"consumption",key:"consumption",icon:icons.consumption},{id:"execution",key:"dashboard",icon:icons.execution}];

export function Sidebar({ active, onChange }: { active: string; onChange: (id: string) => void }) {
  const {t}=useI18n();
  return (
    <aside className="sidebar">
      <div className="brand">
        <span className="brand-mark">予</span>
        <div>
          <strong>{t("brand.name")}</strong><small>{t("brand.tagline")}</small>
        </div>
      </div>

      <nav aria-label={t("nav.label")}>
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
                <b>{t(`nav.${item.key}`)}</b><small>{t(`nav.${item.key}Note`)}</small>
              </span>
            </button>
          );
        })}
      </nav>

      <div className="sidebar-bottom">
        <button className="plain-nav" onClick={()=>onChange('settings')} type="button"><icons.settings size={18} />{t("common.settings")}</button>
        <OrganizationMenu />
      </div>
    </aside>
  );
}
