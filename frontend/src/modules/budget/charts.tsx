"use client";
import {useTranslations} from "next-intl";
import { Plus } from "lucide-react";
import {decimal, units} from "@/shared/money";
import {useMoney} from "@/i18n/money";
import { Empty } from "@/shared/ui";
import type { Budget, BudgetItem } from "@/shared/types";
export function BudgetCharts({ budget, editable, onCreate, onMonths }: {
    budget: Budget;
    editable: boolean;
    onCreate: (month: number) => void;
    onMonths: (item: BudgetItem, month?: number) => void;
}) {
    const money = useMoney();
    const text = useTranslations("budgetCharts");
    const roots = budget.items.filter(item => item.parent_id === null);
    const groups = roots.filter(root => root.effective_amount !== null).map(root => {
        const children = budget.items.filter(item => item.parent_id === root.id);
        const leaves = children.length ? children : [root];
        const months = Array.from({ length: 12 }, (_, index) => leaves.reduce((sum, leaf) => sum + leaf.allocations.filter(value => value.month === index + 1).reduce((total, value) => total + units(value.amount), 0n), 0n));
        const total = units(root.effective_amount!);
        return { root, leaves, months, total, unarranged: total - months.reduce((sum, value) => sum + value, 0n) };
    });
    const totals = Array.from({ length: 13 }, (_, index) => groups.reduce((sum, group) => sum + (index === 12 ? group.unarranged : group.months[index]), 0n));
    const total = groups.reduce((sum, group) => sum + group.total, 0n);
    const max = totals.reduce((maximum, value) => value > maximum ? value : maximum, 1n);
    const positiveGroups = groups.filter(group => group.total > 0n);
    const stops = positiveGroups.map((group, index) => { const start = Number(positiveGroups.slice(0, index).reduce((sum, value) => sum + value.total, 0n)) / Number(total || 1n) * 100; const end = start + Number(group.total) / Number(total || 1n) * 100; return `${group.root.color} ${start}% ${end}%`; });
    const entries = groups.flatMap(group => group.leaves.map(item => ({ item, color: group.root.color, name: item.parent_id ? `${group.root.name} / ${item.name}` : item.name, recurring: item.allocations.filter(value => units(value.amount) > 0n).length === 12 })));
    const unarranged = groups.flatMap(group => {
        const leaves = group.leaves.map(item => ({ item: item as BudgetItem | null, name: item.parent_id ? `${group.root.name} / ${item.name}` : item.name, color: group.root.color, amount: units(item.amount ?? "0") - item.allocations.reduce((sum, value) => sum + units(value.amount), 0n) })).filter(item => item.amount > 0n);
        const gap = group.root.amount !== null && group.leaves[0]?.parent_id ? units(group.root.amount) - group.leaves.reduce((sum, leaf) => sum + units(leaf.amount ?? "0"), 0n) : 0n;
        return gap > 0n ? [...leaves, { item: null, name: text("valueNotSplitIntoSubprojects", { v0: group.root.name }), color: group.root.color, amount: gap }] : leaves;
    });
    return <section className="section-block"><div className="section-heading"><div><span className="eyebrow">THE SHAPE OF YOUR YEAR</span><h3>{text("giveYourBudgetARhythm")}</h3><p>{text("monthsAreOptionalChartsIncludeTopLevelProjectsWith")}{roots.filter(root => root.effective_amount === null).length}{text("groupsStillNeedAnAmount")}</p></div></div>{total <= 0n ? <section className="panel"><Empty title={text("addProjectAmountsToSeeYourYearlyPlan")}>{text("monthlyPlansAreOptionalOnceAnnualAmountsAreSet")}</Empty></section> : <><div className="budget-charts"><section className="panel"><div className="section-heading"><div><h3>{text("monthlyAndUnplannedAmounts")}</h3><p>{text("includesTheFullKnownBudgetTotal")}</p></div><strong className="amount">{money(decimal(total), budget.currency)}</strong></div><div className="allocation-bars" role="img" aria-label={text("distributionAcross12MonthsAndUnplannedAmounts")}>{totals.map((value, index) => <div className={`allocation-column ${index === 12 ? "unarranged-column" : ""}`} key={index}><small title={money(decimal(value), budget.currency)}>{Number(value) / 10000 > 9999 ? text("value10k", { v0: (Number(value) / 100000000).toFixed(1) }) : (Number(value) / 10000).toLocaleString("zh-CN", { maximumFractionDigits: 0 })}</small><div className="allocation-track"><div className="allocation-stack" style={{ height: `${Number(value) / Number(max) * 100}%` }}>{groups.map(group => ({ group, amount: index === 12 ? group.unarranged : group.months[index] })).filter(row => row.amount > 0n).map(({ group, amount }) => <span key={group.root.id} title={`${group.root.name}：${money(decimal(amount), budget.currency)}`} style={{ background: group.root.color, height: `${Number(amount) / Number(value) * 100}%` }}/>)}</div></div><b>{index === 12 ? text("unplanned") : text("mValue", { v0: index + 1 })}</b></div>)}</div></section><section className="panel share-panel"><div className="section-heading"><div><h3>{text("annualBudgetShares")}</h3><p>{text("basedOnFullProjectTotals")}</p></div></div><div className="budget-donut" style={{ background: `conic-gradient(${stops.join(",")})` }} role="img" aria-label={text("shareOfAnnualTotalsByTopLevelProject")}><div><small>{text("annualBudget")}</small><b>{money(decimal(total), budget.currency)}</b></div></div><div className="share-legend">{groups.map(group => <div key={group.root.id}><i style={{ background: group.root.color }}/><span>{group.root.name}</span><b>{money(decimal(group.total), budget.currency)}</b></div>)}</div></section></div><section className="calendar-section"><div className="section-heading"><div><span className="eyebrow">A YEAR AT A GLANCE</span><h3>{text("twelveMonthsRoomForEverything")}</h3></div><span className="muted">{editable ? text("clickAnEmptyAreaToAddAProjectClick") : text("confirmedBudgetIsReadOnly")}</span></div><div className="budget-calendar">{Array.from({ length: 12 }, (_, index) => index + 1).map(month => {
                const monthlyEntries = entries.flatMap(entry => entry.item.allocations.filter(value => value.month === month && units(value.amount) > 0n).map(value => ({ ...entry, amount: units(value.amount), all: entry.item.allocations.filter(row => units(row.amount) > 0n).length === 1 && units(value.amount) === units(entry.item.amount ?? "0") }))).sort((a, b) => Number(b.all) - Number(a.all) || Number(a.recurring) - Number(b.recurring) || (a.amount > b.amount ? -1 : 1));
                const full = monthlyEntries.filter(entry => !entry.recurring).slice(0, 4);
                const compact = [...monthlyEntries.filter(entry => !entry.recurring).slice(4), ...monthlyEntries.filter(entry => entry.recurring)];
                return <section key={month} className="calendar-month" role={editable ? "button" : undefined} tabIndex={editable ? 0 : undefined} aria-label={text("monthValuePlan", { v0: month })} onClick={() => { if (editable)
                    onCreate(month); }} onKeyDown={event => { if (editable && event.target === event.currentTarget && ["Enter", " "].includes(event.key)) {
                    event.preventDefault();
                    onCreate(month);
                } }}><header><strong>{String(month).padStart(2, "0")}<small>{text("mo")}</small></strong><span>{money(decimal(totals[month - 1]), budget.currency)}</span>{editable && <Plus size={15}/>}</header><div className="calendar-entries">{full.map(entry => <button disabled={!editable} key={entry.item.id} className="calendar-entry" style={{ borderLeftColor: entry.color }} onClick={event => { event.stopPropagation(); onMonths(entry.item, month); }}><span><i style={{ background: entry.color }}/>{entry.name}</span><b>{money(decimal(entry.amount), budget.currency)}</b></button>)}<div className="calendar-tags">{compact.map(entry => <button disabled={!editable} key={entry.item.id} title={`${entry.name}：${money(decimal(entry.amount), budget.currency)}`} onClick={event => { event.stopPropagation(); onMonths(entry.item, month); }}><i style={{ background: entry.color }}/>{entry.name}</button>)}</div>{!monthlyEntries.length && <div className="calendar-empty">{editable ? text("addAProjectForThisMonth") : text("unplanned")}</div>}</div></section>;
            })}</div><div className="unarranged-panel"><div className="section-heading"><div><h3>{text("unplannedMonths")}</h3><p>{text("budgetAmountsWithoutAMonthDoNotAffectActual")}</p></div><b className="amount">{money(decimal(totals[12]), budget.currency)}</b></div>{unarranged.length ? <div className="unarranged-grid">{unarranged.map(entry => <button key={entry.item?.id ?? entry.name} disabled={!editable || !entry.item} style={{ borderLeftColor: entry.color }} onClick={() => { if (entry.item)
            onMonths(entry.item); }}><span>{entry.name}</span><b>{money(decimal(entry.amount), budget.currency)}</b></button>)}</div> : <p className="muted">{text("allBudgetAmountsHaveAMonthlyPlan")}</p>}</div></section></>}</section>;
}
