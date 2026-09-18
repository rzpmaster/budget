import type { BudgetItem } from "@/lib/types";
import { useI18n } from "@/i18n";

const currency = new Intl.NumberFormat("zh-CN", { style: "currency", currency: "CNY", maximumFractionDigits: 0 });

export function BudgetCard({ item, project = false }: { item: BudgetItem; project?: boolean }) {
  const percentage = item.budget ? Math.round((item.actual / item.budget) * 100) : 0;
  const {t}=useI18n();
  const remaining = item.budget - item.actual;
  const statusLabel = t(`budgetCard.${item.status === "over" ? "over" : item.status === "warning" ? "warning" : "normal"}`);

  return (
    <article className={`budget-card ${item.status}`}>
      <div className="card-head">
        <span className="category-dot" style={{ background: item.color }} />
        <div><h3>{item.name}</h3>{item.meta && <p>{item.meta}</p>}</div>
        <span className="status-pill">{statusLabel}</span>
      </div>
      <div className="amount-row">
        <div><small>{t("common.used")}</small><strong>{currency.format(item.actual)}</strong></div>
        <div className="align-right"><small>{t(project ? "budgetCard.projectBudget" : "budgetCard.monthBudget")}</small><span>{currency.format(item.budget)}</span></div>
      </div>
      <div className="progress" aria-label={t("budgetCard.usage",{percent:percentage})}>
        <span style={{ width: `${Math.min(percentage, 100)}%`, background: item.color }} />
      </div>
      <div className="card-foot">
        <span>{percentage}%</span>
        <span className={remaining < 0 ? "negative" : ""}>{remaining < 0 ? t("budgetCard.exceeded",{amount:currency.format(-remaining)}) : `${t("common.remaining")} ${currency.format(remaining)}`}</span>
      </div>
    </article>
  );
}
