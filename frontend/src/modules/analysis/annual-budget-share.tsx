"use client";
import {useLocale, useTranslations} from "next-intl";
import {useMoney} from "@/i18n/money";
import {units} from "@/shared/money";
import type {Overview} from "@/shared/types";

export function AnnualBudgetShare({data, currency}: {data: Overview; currency: string}) {
    const text = useTranslations("analysis");
    const locale = useLocale();
    const money = useMoney();
    const budget = data.budget?.planned == null ? null : units(data.budget.planned);
    const shares = [
        {label: text("inBudgetSpendingShare"), amount: data.annual.project_net, color: "var(--primary)"},
        {label: text("totalSpendingShare"), amount: data.annual.net, color: "var(--accent)"},
    ].map(share => {
        const percentage = budget !== null && budget > 0n ? Number(units(share.amount)) / Number(budget) * 100 : null;
        return {...share, percentage,
            display: percentage === null ? "—" : new Intl.NumberFormat(locale, {maximumFractionDigits: 1}).format(percentage) + "%",
            filled: Math.max(0, Math.min(100, percentage ?? 0)),
            color: percentage !== null && percentage > 100 ? "var(--danger)" : share.color};
    });
    return <section className="panel annual-budget-share"><div className="annual-budget-share-copy"><h3 title={text("annualSpendingShareHelp")}>{text("annualSpendingShare")}</h3><dl>
      <div><dt>{text("allocatedToBudget")}</dt><dd>{money(data.annual.project_net, currency)}</dd></div>
      <div><dt>{text("annualNetSpending")}</dt><dd>{money(data.annual.net, currency)}</dd></div>
      <div><dt>{text("annualBudgetTotal")}</dt><dd>{money(data.budget?.planned ?? null, currency)}</dd></div>
    </dl><p className="muted annual-budget-share-note">{text("annualSpendingShareNote")}</p>{budget === null || budget <= 0n ? <p className="muted">{text(budget === 0n ? "zeroBudgetShare" : "unknownBudgetShare")}</p> : null}</div>
    <div className="annual-budget-share-chart">{shares.map(share => <figure key={share.label}><div className="budget-donut" role="img" aria-label={text("spendingShareAccessible", {label: share.label, percentage: share.display})} style={{background: `conic-gradient(${share.color} 0% ${share.filled}%, var(--line) ${share.filled}% 100%)`}}><div><strong>{share.display}</strong></div></div><figcaption>{share.label}</figcaption></figure>)}</div></section>;
}
