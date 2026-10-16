"use client";
import {useLocale, useTranslations} from "next-intl";
import {useMoney} from "@/i18n/money";
import {decimal, units} from "@/shared/money";
import type {Overview} from "@/shared/types";

export function AnnualBudgetShare({data, currency}: {data: Overview; currency: string}) {
    const text = useTranslations("analysis");
    const locale = useLocale();
    const money = useMoney();
    const budget = data.budget?.planned == null ? null : units(data.budget.planned);
    const spending = units(data.annual.net);
    const percentage = budget !== null && budget > 0n ? Number(spending) / Number(budget) * 100 : null;
    const display = percentage === null ? "—" : new Intl.NumberFormat(locale, {maximumFractionDigits: 1}).format(percentage) + "%";
    const filled = Math.max(0, Math.min(100, percentage ?? 0));
    const exceeded = budget !== null && spending > budget;
    const difference = budget === null ? 0n : budget - spending;
    const differenceAmount = decimal(difference < 0n ? -difference : difference);
    const color = exceeded ? "var(--danger)" : "var(--primary)";
    return <section className="panel annual-budget-share"><div className="annual-budget-share-copy"><span className="eyebrow">THE YEAR, IN BALANCE</span><h3>{text("annualSpendingShare")}</h3><p className="muted">{text("annualSpendingShareHelp")}</p><dl><div><dt><i style={{background: color}}/>{text("annualNetSpending")}</dt><dd>{money(data.annual.net, currency)}</dd></div><div><dt><i style={{background: "var(--line)"}}/>{text("annualBudgetTotal")}</dt><dd>{money(data.budget?.planned ?? null, currency)}</dd></div>{budget !== null && <div><dt>{text(exceeded ? "budgetExceededBy" : "budgetRemaining")}</dt><dd className={exceeded ? "danger-text" : ""}>{money(differenceAmount, currency)}</dd></div>}</dl>{percentage === null && <p className="muted">{text(budget === 0n ? "zeroBudgetShare" : "unknownBudgetShare")}</p>}</div><div className="annual-budget-share-chart"><div className="budget-donut" role="img" aria-label={text("annualSpendingShareAccessible", {percentage: display})} style={{background: `conic-gradient(${color} 0% ${filled}%, var(--line) ${filled}% 100%)`}}><div><strong>{display}</strong><small>{text("annualBudgetUsed")}</small></div></div></div></section>;
}
