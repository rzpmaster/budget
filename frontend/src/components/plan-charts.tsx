"use client";

import { useMemo } from "react";
import type { ApiPlan, ApiPlanItem } from "@/lib/api";

const money = new Intl.NumberFormat("zh-CN", {
  style: "currency",
  currency: "CNY",
  maximumFractionDigits: 0,
});

const compactMoney = new Intl.NumberFormat("zh-CN", {
  notation: "compact",
  maximumFractionDigits: 1,
});

const palette = ["#d65a3a", "#395f6b", "#d5a33f", "#75826a", "#835f46", "#6f7692", "#a56b7a", "#4f806d"];

interface GroupSchedule {
  id: string;
  name: string;
  color: string;
  months: number[];
  total: number;
  budgetTotal: number;
  unallocated: number;
}

interface CalendarEntry {
  itemId: string;
  name: string;
  color: string;
  month: number;
  amount: number;
  isRecurring: boolean;
  isAllInMonth: boolean;
}

interface UnallocatedEntry {
  itemId: string | null;
  name: string;
  color: string;
  amount: number;
  kind: "months" | "children";
}

function scheduleFor(root: ApiPlanItem, items: ApiPlanItem[], index: number): GroupSchedule {
  const children = items.filter((item) => item.parent_id === root.id);
  const sources = children.length ? children : [root];
  const months = Array.from({ length: 12 }, (_, monthIndex) => sources.reduce(
    (sum, item) => sum + item.allocations
      .filter((allocation) => allocation.month === monthIndex + 1)
      .reduce((allocationSum, allocation) => allocationSum + Number(allocation.amount), 0),
    0,
  ));

  const scheduledTotal = months.reduce((sum, value) => sum + value, 0);
  const budgetTotal = Number(root.total_amount) > 0
    ? Number(root.total_amount)
    : children.reduce((sum, child) => sum + Number(child.total_amount), 0);
  return {
    id: root.id,
    name: root.name,
    color: palette[index % palette.length],
    months,
    total: scheduledTotal,
    budgetTotal,
    unallocated: Math.max(budgetTotal - scheduledTotal, 0),
  };
}

export function PlanCharts({ plan, roots, onCreateAtMonth, onEditAtMonth, onEditUnallocated }: {
  plan: ApiPlan;
  roots: ApiPlanItem[];
  onCreateAtMonth: (month: number) => void;
  onEditAtMonth: (itemId: string, month: number) => void;
  onEditUnallocated: (itemId: string) => void;
}) {
  const groups = useMemo(
    () => roots.map((root, index) => scheduleFor(root, plan.items, index)),
    [plan.items, roots],
  );
  const monthlyTotals = useMemo(
    () => Array.from({ length: 12 }, (_, index) => groups.reduce((sum, group) => sum + group.months[index], 0)),
    [groups],
  );
  const calendarEntries = useMemo<CalendarEntry[]>(() => roots.flatMap((root, rootIndex) => {
    const children = plan.items.filter((item) => item.parent_id === root.id);
    const sources = children.length ? children : [root];
    return sources.flatMap((item) => {
      const positiveAllocations = item.allocations.filter((allocation) => Number(allocation.amount) > 0);
      const allocatedTotal = positiveAllocations.reduce((sum, allocation) => sum + Number(allocation.amount), 0);
      const isRecurring = new Set(positiveAllocations.map((allocation) => allocation.month)).size === 12;
      return positiveAllocations.map((allocation) => ({
        itemId: item.id,
        name: children.length ? `${root.name} / ${item.name}` : root.name,
        color: palette[rootIndex % palette.length],
        month: allocation.month,
        amount: Number(allocation.amount),
        isRecurring,
        isAllInMonth: positiveAllocations.length === 1
          && Math.abs(allocatedTotal - Number(item.total_amount)) < .005,
      }));
    });
  }), [plan.items, roots]);
  const unallocatedEntries = useMemo<UnallocatedEntry[]>(() => roots.flatMap((root, rootIndex) => {
    const children = plan.items.filter((item) => item.parent_id === root.id);
    const color = palette[rootIndex % palette.length];
    const sources = children.length ? children : [root];
    const monthEntries = sources.map((item) => ({
      itemId: item.id,
      name: children.length ? `${root.name} / ${item.name}` : root.name,
      color,
      amount: Math.max(Number(item.total_amount) - item.allocations.reduce((sum, allocation) => sum + Number(allocation.amount), 0), 0),
      kind: "months" as const,
    })).filter((entry) => entry.amount > 0);
    const childTotal = children.reduce((sum, child) => sum + Number(child.total_amount), 0);
    const childGap = children.length && Number(root.total_amount) > childTotal
      ? [{ itemId: null, name: `${root.name} / 待拆分到子项`, color, amount: Number(root.total_amount) - childTotal, kind: "children" as const }]
      : [];
    return [...monthEntries, ...childGap];
  }).sort((a, b) => b.amount - a.amount), [plan.items, roots]);
  const scheduledTotal = monthlyTotals.reduce((sum, value) => sum + value, 0);
  const unallocatedTotal = groups.reduce((sum, group) => sum + group.unallocated, 0);
  const distributionTotals = [...monthlyTotals, unallocatedTotal];
  const planDistributionTotal = scheduledTotal + unallocatedTotal;
  const maxColumn = Math.max(...distributionTotals, 0);
  const activeGroups = groups.filter((group) => group.budgetTotal > 0);
  const pieStops = activeGroups.map((group, index) => {
    const start = activeGroups.slice(0, index).reduce((sum, value) => sum + value.budgetTotal, 0) / planDistributionTotal * 100;
    const end = start + group.budgetTotal / planDistributionTotal * 100;
    return `${group.color} ${start}% ${end}%`;
  });

  return <section className="plan-insights" aria-label="Plan 月份安排图表">
    <div className="plan-insights-heading">
      <div><p className="eyebrow">ALLOCATION MAP</p><h2>钱会在哪个月发生</h2></div>
    </div>

    {planDistributionTotal === 0 ? <div className="chart-empty">
      <span>○</span><div><b>还没有月份安排</b><p>在任一计划项中点击“安排月份”，图表会自动生成。</p></div>
    </div> : <>
      <div className="chart-grid">
        <article className="chart-card monthly-bars">
          <header><div><small>MONTHLY FLOW</small><h3>全年月份分布</h3></div><strong>{money.format(planDistributionTotal)}</strong></header>
          <div className="bars" role="img" aria-label={`全年预算分布 ${money.format(planDistributionTotal)}，其中未安排 ${money.format(unallocatedTotal)}`}>
            {distributionTotals.map((value, index) => <div className={`bar-column ${index===12?"unallocated-column":""}`} key={index} title={`${index===12?"未安排":`${index+1} 月`}：${money.format(value)}`}>
              <span className="bar-value">{value ? compactMoney.format(value) : "—"}</span>
              <div className="bar-track"><div className="bar-stack" style={{ height: `${maxColumn ? Math.max((value / maxColumn) * 100, value ? 4 : 0) : 0}%` }}>
                {groups.map((group)=>({group,amount:index===12?group.unallocated:group.months[index]})).filter(({amount})=>amount>0).map(({group,amount})=><span className="bar-segment" key={group.id} style={{background:group.color,height:`${amount/value*100}%`}} title={`${group.name}：${money.format(amount)}`}/>)}
              </div></div>
              <b>{index===12?"未安排":`${index+1}月`}</b>
            </div>)}
          </div>
        </article>

        <article className="chart-card group-share">
          <header><div><small>GROUP SHARE</small><h3>各组年度预算占比</h3></div></header>
          <div className="donut-layout">
            <div className="donut" style={{ background: `conic-gradient(${pieStops.join(",")})` }} role="img" aria-label="各一级组年度预算占比">
              <div><small>年度预算</small><strong>{compactMoney.format(planDistributionTotal)}</strong></div>
            </div>
            <div className="donut-legend">{activeGroups.map((group) => <div key={group.id}>
              <i style={{ background: group.color }} /><span><b>{group.name}</b><small>{money.format(group.budgetTotal)}</small></span><strong>{Math.round(group.budgetTotal / planDistributionTotal * 100)}%</strong>
            </div>)}</div>
          </div>
        </article>
      </div>

      <article className="schedule-calendar">
        <header><div><small>YEAR AT A GLANCE</small><h3>各组月份落点</h3></div><span>单月集中项优先 · 全年重复项使用小标签</span></header>
        <div className="calendar-grid">{monthlyTotals.map((monthTotal, monthIndex) => {
          const monthEntries = calendarEntries
            .filter((entry) => entry.month === monthIndex + 1)
            .sort((a, b) => Number(b.isAllInMonth) - Number(a.isAllInMonth)
              || Number(a.isRecurring) - Number(b.isRecurring)
              || b.amount - a.amount);
          const fullEntries = monthEntries.filter((entry) => !entry.isRecurring).slice(0, 4);
          const compactEntries = [
            ...monthEntries.filter((entry) => entry.isRecurring),
            ...monthEntries.filter((entry) => !entry.isRecurring).slice(4),
          ];
          return <section className={`calendar-month ${monthEntries.length ? "has-plans" : ""}`} key={monthIndex} aria-label={`${monthIndex + 1} 月，合计 ${money.format(monthTotal)}`} role="button" tabIndex={0} onClick={()=>onCreateAtMonth(monthIndex+1)} onKeyDown={event=>{if(event.key==="Enter"||event.key===" "){event.preventDefault();onCreateAtMonth(monthIndex+1);}}}>
            <div className="calendar-month-head"><div><strong>{String(monthIndex + 1).padStart(2, "0")}</strong><span>月</span></div><b>{monthTotal ? money.format(monthTotal) : "未安排"}</b></div>
            <div className="calendar-plans">{monthEntries.length ? <>{fullEntries.map((entry) => <button type="button" className={`calendar-plan-card ${entry.isAllInMonth?"all-in-month":""}`} key={entry.itemId} style={{ borderLeftColor: entry.color }} onClick={event=>{event.stopPropagation();onEditAtMonth(entry.itemId,monthIndex+1);}}>
              <span><i style={{ background: entry.color }} />{entry.name}</span><strong>{money.format(entry.amount)}</strong>
            </button>)}{compactEntries.length>0&&<div className="calendar-compact-list">{compactEntries.map((entry)=><button type="button" className="calendar-plan-tag" key={entry.itemId} title={`${entry.name}：${money.format(entry.amount)}`} onClick={event=>{event.stopPropagation();onEditAtMonth(entry.itemId,monthIndex+1);}}><i style={{background:entry.color}}/>{entry.name}</button>)}</div>}</> : <div className="calendar-month-empty"><span>＋</span><small>点击新增本月项目</small></div>}</div>
          </section>;
        })}</div>
        <section className="unallocated-panel" aria-label={`未分配月份，合计 ${money.format(unallocatedTotal)}`}>
          <div className="unallocated-panel-head"><div><span>未分配月份</span><small>还没有落到 1—12 月的预算</small></div><strong>{money.format(unallocatedTotal)}</strong></div>
          {unallocatedEntries.length ? <div className="unallocated-items">{unallocatedEntries.map((entry, index) => entry.itemId
            ? <button type="button" key={entry.itemId} style={{borderLeftColor:entry.color}} onClick={()=>onEditUnallocated(entry.itemId!)}><span><i style={{background:entry.color}}/>{entry.name}</span><strong>{money.format(entry.amount)}</strong></button>
            : <div className="unallocated-child-gap" key={`${entry.name}-${index}`} style={{borderLeftColor:entry.color}}><span><i style={{background:entry.color}}/>{entry.name}</span><strong>{money.format(entry.amount)}</strong></div>)}</div>
            : <div className="unallocated-empty"><span>✓</span>所有项目预算都已安排到月份</div>}
        </section>
      </article>
    </>}
  </section>;
}
