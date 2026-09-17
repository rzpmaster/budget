import type { BudgetItem } from "@/lib/types";

const currency = new Intl.NumberFormat("zh-CN", { style: "currency", currency: "CNY", maximumFractionDigits: 0 });

export function BudgetCard({ item, project = false }: { item: BudgetItem; project?: boolean }) {
  const percentage = item.budget ? Math.round((item.actual / item.budget) * 100) : 0;
  const remaining = item.budget - item.actual;
  const statusLabel = item.status === "over" ? "已超支" : item.status === "warning" ? "请留意" : "进展稳健";

  return (
    <article className={`budget-card ${item.status}`}>
      <div className="card-head">
        <span className="category-dot" style={{ background: item.color }} />
        <div><h3>{item.name}</h3>{item.meta && <p>{item.meta}</p>}</div>
        <span className="status-pill">{statusLabel}</span>
      </div>
      <div className="amount-row">
        <div><small>已用</small><strong>{currency.format(item.actual)}</strong></div>
        <div className="align-right"><small>{project ? "项目预算" : "本月预算"}</small><span>{currency.format(item.budget)}</span></div>
      </div>
      <div className="progress" aria-label={`预算使用率 ${percentage}%`}>
        <span style={{ width: `${Math.min(percentage, 100)}%`, background: item.color }} />
      </div>
      <div className="card-foot">
        <span>{percentage}%</span>
        <span className={remaining < 0 ? "negative" : ""}>{remaining < 0 ? `超出 ${currency.format(-remaining)}` : `剩余 ${currency.format(remaining)}`}</span>
      </div>
    </article>
  );
}

