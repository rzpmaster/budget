"use client";
import {useState} from "react";
import {useTranslations} from "next-intl";
import {ArrowRight} from "lucide-react";
import {useMoney} from "@/i18n/money";
import {Modal, Status} from "@/shared/ui";
import type {ExecutionItem, ExpenseTagSpending} from "@/shared/types";

export function ExecutionCard({item, grouped, currency, scope, onDetail}: {
    item: ExecutionItem;
    grouped: boolean;
    currency: string;
    scope: "year" | "month";
    onDetail: (item: ExecutionItem, expenseTag?: string) => void;
}) {
    const money = useMoney();
    const text = useTranslations("analysis");
    const distributionText = useTranslations("distribution");
    const [rankingOpen, setRankingOpen] = useState(false);
    const planned = scope === "year" ? item.planned : item.monthly_planned;
    const actual = scope === "year" ? item.actual : item.monthly_actual;
    const expenseTags = (scope === "year" ? item.expense_tags : item.monthly_expense_tags) ?? [];
    const maximum = Math.max(1, ...expenseTags.map(tag => Math.abs(Number(tag.amount))));
    const width = planned && Number(planned) > 0 ? Math.max(0, Math.min(Number(actual ?? 0) / Number(planned) * 100, 100)) : 0;
    const name = item.id === "__untagged__" ? text("untagged") : item.name;
    const remaining = scope === "year" ? text("remainingValue", {v0: money(item.remaining, currency)}) : item.monthly_variance === null ? text("noMonthlyPlanActualSpendingIsStillRecorded") : text("planDifferenceValue", {v0: money(item.monthly_variance, currency)});
    const compactMoney = (value: string | null) => money(value, currency).replace(`${currency} `, "");
    const tagName = (tag: ExpenseTagSpending) => tag.id === "__untagged__" ? distributionText("untagged") : tag.name;
    function tagBar(tag: ExpenseTagSpending, full = false) {
        const label = tagName(tag);
        return <button type="button" key={tag.id} className="execution-tag-bar" title={`${label} · ${money(tag.amount, currency)}`} aria-label={text("tagSpendingAccessible", {name: label, amount: money(tag.amount, currency)})} onClick={() => {setRankingOpen(false); onDetail(item, tag.id);}}>
          <span className="execution-tag-bar-label"><span className="execution-spending-tag" style={{border: `1px solid ${tag.color}`, background: "var(--surface-soft)"}}>{label}</span></span>
          <span className="execution-tag-bar-track" aria-hidden="true"><i style={{width: `${Math.abs(Number(tag.amount)) / maximum * 100}%`, background: Number(tag.amount) < 0 ? "var(--accent)" : tag.color}}/></span>
          <span className="execution-tag-bar-amount">{compactMoney(tag.amount)}</span>
          {full && <small>{text("tagTransactionCount", {count: tag.count})}</small>}
        </button>;
    }
    return <><article className="execution-card execution-card-compact">
      <header className="execution-card-header"><div className="card-heading"><h4 title={name}>{name}</h4><Status signal={scope === "year" ? item.signal : item.monthly_signal}/></div>
        <div className="budget-tag-list execution-card-budget-tags" title={item.tags.map(tag => tag.name).join(" · ")}>
          {grouped && "item_count" in item && <small className="muted">{text("groupProjectCount", {count: Number(item.item_count)})}</small>}
          {item.tags.map(tag => <span key={tag.id} className="budget-tag" title={tag.name} style={{background: `color-mix(in srgb, ${tag.color} 9%, var(--surface))`, boxShadow: `inset 2px 0 0 ${tag.color}`}}>{tag.name}</span>)}
        </div>
      </header>
      <div className="execution-card-main">
        <div className="execution-card-summary"><small>{text("actualSpending2")} <span>{currency}</span></small><strong title={money(actual, currency)}>{compactMoney(actual)}</strong>
          <div className="execution-card-budget"><span>{scope === "year" ? text(grouped ? "tagBudget" : "projectBudget") : text("monthlyPlan")}</span><b title={money(planned, currency)}>{planned === null ? text("unplanned") : compactMoney(planned)}</b></div>
          <div className="progress"><span style={{width: `${width}%`, background: item.color}}/></div>
        </div>
        <div className="execution-card-breakdown"><div className="execution-card-breakdown-heading"><span>{distributionText("expenseTags")}</span>{expenseTags.length > 0 && <button type="button" title={text("allExpenseTags", {count: expenseTags.length})} onClick={() => setRankingOpen(true)}>{text("allTagRanking")}<ArrowRight size={11}/></button>}</div>
          <div className="execution-tag-chart" role="group" aria-label={text("expenseTagChart")}>
            {expenseTags.slice(0, 3).map(tag => tagBar(tag))}
            {!expenseTags.length && <small className="muted">{text("noTagSpending")}</small>}
          </div>
        </div>
      </div>
      <div className="execution-foot"><span title={remaining}>{remaining}</span><button type="button" className="text-button" onClick={() => onDetail(item)}>{text("details")}<ArrowRight size={12}/></button></div>
    </article>{rankingOpen && <Modal title={text("expenseTagRankingTitle", {name})} onClose={() => setRankingOpen(false)}><p className="muted">{text("expenseTagRankingHelp")}</p><div className="execution-tag-ranking-chart">{expenseTags.map(tag => tagBar(tag, true))}</div></Modal>}</>;
}
