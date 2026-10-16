"use client";
import {useMonthName} from "@/i18n/months";
import {useLocale, useTranslations} from "next-intl";
import { useEffect, useState } from "react";
import { ArrowRight, CircleAlert, Layers3, Receipt } from "lucide-react";
import { useWorkspace } from "@/shared/context";
import { useAction, useLoad } from "@/shared/hooks";
import {today} from "@/shared/money";
import {useMoney} from "@/i18n/money";
import { Empty, ErrorNotice, Loading, Modal, Pager, Status } from "@/shared/ui";
import {api, write} from "@/shared/api";
import type { Budget, ClassificationConfig, Distribution, DetailConsumption, Consumption, ExecutionItem, Overview, Page } from "@/shared/types";
import {AnnualBudgetShare} from "./annual-budget-share";
import {ConsumptionForm} from "../consumption/view";
import {ExpenseTagBadge} from "../distribution/classification";
import {compareTagNames} from "../distribution/tag-order";
import {readAnalysisSession, writeAnalysisSession, useAnalysisScroll} from "./session";

type Detail = {
    title: string;
    item?: string;
    tag?: string;
    state?: string;
    month?: number;
};
export function AnalysisView() {
    const money = useMoney();
    const text = useTranslations("analysis");
    const monthName = useMonthName();
    const { organization, user, year, revision, refresh, navigate } = useWorkspace();
    const sessionKey = `budget:analysis:${user.id}:${organization.id}:${year}`;
    const [saved] = useState(() => readAnalysisSession(sessionKey, Number(today(organization.timezone).slice(5, 7)), organization.currency));
    const [month, setMonth] = useState(saved.month);
    const [viewMode, setViewMode] = useState<"item" | "tag">(saved.viewMode);
    const [hideSmallItems, setHideSmallItems] = useState(saved.hideSmallItems);
    const [minimumBudget, setMinimumBudget] = useState(saved.minimumBudget);
    const [scope, setScope] = useState<"year" | "month">(saved.scope);
    const [currency, setCurrency] = useState(saved.currency);
    const [detail, setDetail] = useState<Detail | null>(null);
    const base = `/organizations/${organization.id}/analysis`;
    const response = useLoad<Overview>(`${base}/overview?year=${year}&month=${month}&currency=${currency}`, revision, true, `${base}:${year}:${currency}`);
    useEffect(() => {writeAnalysisSession(sessionKey, {month, viewMode, scope, currency, hideSmallItems, minimumBudget});}, [sessionKey, month, viewMode, scope, currency, hideSmallItems, minimumBudget]);
    useAnalysisScroll(sessionKey, !!response.data && !response.loading && !response.error, saved);
    if (response.loading)
        return <div style={{minHeight: saved.contentHeight || undefined}}><Loading /></div>;
    if (response.error)
        return <><ErrorNotice error={response.error}/><button onClick={refresh}>{text("reloadAnalysis")}</button></>;
    const data = response.data!;
    const displayedMonth = Number(new URLSearchParams(response.dataPath?.split("?")[1]).get("month") ?? month);
    const totals = scope === "year" ? data.annual : data.selected_month;
    const roots = viewMode === "tag" ? data.tag_items : data.items.filter(item => !hideSmallItems || minimumBudget === "" || item.planned === null || Number(item.planned) >= Number(minimumBudget));
    const chartMax = Math.max(1, ...data.months.map(point => Math.abs(Number(point.totals.net))), ...data.months.map(point => Number(point.planned ?? 0)));
    const showDetail = (title: string, extra?: Partial<Detail>) => setDetail({ title, month: scope === "month" ? displayedMonth : undefined, ...extra });
    return <><div className="analysis-toolbar"><div className="segmented"><button aria-pressed={scope === "year"} onClick={() => setScope("year")}>{text("annualOverview")}</button><button aria-pressed={scope === "month"} onClick={() => setScope("month")}>{text("monthlyView")}</button></div><div className="toolbar-fields">{scope === "month" && <label className="inline-label">{text("month")}<select value={month} onChange={event => { setMonth(Number(event.target.value)); setScope("month"); }}>{Array.from({ length: 12 }, (_, index) => <option key={index} value={index + 1}>{monthName(index + 1, "short")}</option>)}</select></label>}<select aria-label={text("analysisCurrency")} value={currency} onChange={event => setCurrency(event.target.value)}>{["CNY", "USD", "JPY", "HKD", "EUR"].map(value => <option key={value}>{value}</option>)}</select></div></div><section className="hero"><div className="hero-copy"><span className="eyebrow">{scope === "year" ? "THE YEAR IN PERSPECTIVE" : `A CLOSER LOOK / ${String(displayedMonth).padStart(2, "0")}`}</span><h2>{scope === "year" ? text("knowWhereYourMoneyGoes") : text("aCloserLookAtMonthValue", { v0: monthName(displayedMonth) })}</h2><p className="hero-caption">{scope === "year" ? text("annualNetSpending") : text("monthlyNetSpending")}</p><strong className="hero-number">{money(totals.net, currency)}</strong><p className="hero-note">{text("confirmedTransactionCount", {count: totals.confirmed_count})}</p><button className="hero-link" onClick={() => showDetail(text("transactionsIncludedInTotals"))}>{text("viewTransactions")}<ArrowRight size={16}/></button></div><div className="hero-aside"><div className="hero-seal" aria-hidden="true"><Layers3 size={31}/><span>{year}</span><small>MAKE ROOM<br />FOR WHAT MATTERS</small></div><div><span className="eyebrow">BUDGET STATUS</span><h3>{data.budget ? data.budget.status === "locked" ? text("budgetConfirmed") : text("budgetInProgress") : text("noBudgetYet")}</h3><p>{data.budget?.status === "locked" ? text("annualBudgetValue", { v0: money(data.budget.planned, currency) }) : text("recordTransactionsNowAllocateThemOnceTheBudgetIs")}</p><button onClick={() => navigate("budget")}>{text("viewBudget")}<ArrowRight size={14}/></button></div></div></section><section className="stat-grid"><button className="stat-card" onClick={() => showDetail(text("transactionsAllocatedToBudgetProjects"), { state: "project" })}><span><Layers3 size={15}/>{text("allocatedToBudget")}</span><strong>{money(totals.project_net, currency)}</strong><small>{text("actualAmountAllocatedToBudgetProjects")}<ArrowRight size={13}/></small></button><button className="stat-card" onClick={() => showDetail(text("outsideBudget"), { state: "outside" })}><span><Receipt size={15}/>{text("outsideBudget")}</span><strong>{money(totals.outside_net, currency)}</strong><small>{text("transactionsExplicitlyMarkedOutsideBudget")}<ArrowRight size={13}/></small></button><button className="stat-card" onClick={() => showDetail(text("unclassifiedTransactions"), { state: "unclassified" })}><span><CircleAlert size={15}/>{text("unclassified")}</span><strong>{money(totals.unclassified_net, currency)}</strong><small>{text("stillIncludedInActualSpendingTotals")}<ArrowRight size={13}/></small></button></section>{scope === "year" && <AnnualBudgetShare data={data} currency={currency}/ >}{totals.pending_count > 0 && <div className="notice"><span>{text("pendingTransactionNotice", {count: totals.pending_count, amount: money(totals.pending_net, currency)})}</span><button onClick={() => navigate("consumption")}>{text("viewRecords")}</button></div>}<section className="panel" onClick={event => { if (!(event.target as HTMLElement).closest("button")) setScope("year"); }}><div className="section-heading"><div><span className="eyebrow">TWELVE MONTHS, ONE STORY</span><h3>{text("yourSpendingAcrossTheYear")}</h3><p>{text("confirmedNetSpendingAndOptionalMonthlyPlansMonthlyDifferences")}</p></div><div className="chart-legend"><span><i className="actual-dot"/>{text("actualSpending")}</span><span><i className="planned-dot"/>{text("monthlyPlan")}</span></div></div><div className="trend-chart" role="img" aria-label={text("monthlySpendingAndPlansForValue", { v0: year })}>{data.months.map(point => <button className={`trend-month ${point.month === month && scope === "month" ? "selected" : ""}`} key={point.month} onClick={() => { setMonth(point.month); setScope("month"); }} title={text("monthValueSpendingValuePlannedValue", { v0: monthName(point.month), v1: money(point.totals.net, currency), v2: point.planned === null ? text("unplanned") : money(point.planned, currency) })}><div className="trend-bars"><span className="planned-bar" style={{ height: `${Math.max(Number(point.planned ?? 0) / chartMax * 100, 1)}%` }}/><span className={`actual-bar ${Number(point.totals.net) < 0 ? "negative-bar" : ""}`} style={{ height: `${Math.max(Math.abs(Number(point.totals.net)) / chartMax * 100, 1)}%` }}/></div><b>{monthName(point.month, "short")}</b><small>{money(point.totals.net, currency).replace(`${currency} `, "")}</small></button>)}</div></section><section className="section-block"><div className="section-heading"><div><span className="eyebrow">PLAN MEETS REALITY</span><h3>{scope === "year" ? text("budgetExecution") : text("monthValuePlanningIndicators", { v0: monthName(displayedMonth) })}</h3><p>{scope === "year" ? text("cumulativeProjectSpendingComparedWithItsBudgetOutsideBudget") : text("exceedingAMonthlyPlanDoesNotMeanTheAnnual")}</p></div><div className="execution-view-actions">{data.budget?.status === "locked" && <div className="segmented" aria-label={text("executionView")}><button aria-pressed={viewMode === "item"} onClick={() => setViewMode("item")}>{text("byItem")}</button><button aria-pressed={viewMode === "tag"} onClick={() => setViewMode("tag")}>{text("byTag")}</button></div>}<button className="text-button" onClick={() => navigate("distribution")}>{text("allocateTransactions")}<ArrowRight size={14}/></button></div></div>{data.budget?.status === "locked" && viewMode === "item" && <div className="execution-amount-filter"><label className="checkbox-label"><input type="checkbox" checked={hideSmallItems} onChange={event => setHideSmallItems(event.target.checked)}/>{text("hideSmallBudgetItems")}</label><input type="number" aria-label={text("minimumBudget")} min="0" step="0.01" value={minimumBudget} onChange={event => {const value = event.target.value; if (value === "" || (/^\d+(\.\d{0,2})?$/.test(value) && Number.isFinite(Number(value)))) setMinimumBudget(value);}} onBlur={() => {if (!minimumBudget) setMinimumBudget("200");}}/><span className="muted">{currency} · {text("annualBudgetBasis")}</span></div>}{data.budget?.status === "locked" && viewMode === "tag" && <p className="muted execution-tag-note">{text("tagViewHelp")}</p>}{data.budget?.status === "locked" ? <div className="execution-grid">{roots.map(item => <ExecutionCard key={item.id} item={item} grouped={viewMode === "tag"} currency={currency} scope={scope} onDetail={selected => showDetail(text("valueTransactions", { v0: selected.name }), viewMode === "tag" ? {tag: selected.id} : {item: selected.id})}/>)}</div> : <div className="panel"><Empty title={data.budget ? text("theBudgetIsADraftExecutionIsNotAssessed") : text("seeActualSpendingEvenWithoutABudget")}>{text("createAndConfirmABudgetToSeeProjectSpending")}</Empty><button className="primary centered" onClick={() => navigate("budget")}>{data.budget ? text("continuePlanning") : text("createAnnualBudget")}<ArrowRight size={16}/></button></div>}</section>{detail && <Modal title={detail.title} onClose={() => setDetail(null)}><DetailTable base={base} detail={detail} currency={currency} year={year}/></Modal>}</>;
}
function ExecutionCard({ item, grouped, currency, scope, onDetail }: {
    item: ExecutionItem;
    grouped: boolean;
    currency: string;
    scope: "year" | "month";
    onDetail: (item: ExecutionItem) => void;
}) {
    const money = useMoney();
    const text = useTranslations("analysis");
    const planned = scope === "year" ? item.planned : item.monthly_planned;
    const actual = scope === "year" ? item.actual : item.monthly_actual;
    const width = planned && Number(planned) > 0 ? Math.max(0, Math.min(Number(actual ?? 0) / Number(planned) * 100, 100)) : 0;
    return <article className="execution-card"><div className="card-heading"><h4>{grouped && <i style={{background: item.color}}/>}{item.id === "__untagged__" ? text("untagged") : item.name}</h4><Status signal={scope === "year" ? item.signal : item.monthly_signal}/></div>{grouped && "item_count" in item && <small className="muted">{text("groupProjectCount", {count: Number(item.item_count)})}</small>}<div className="budget-tag-list">{item.tags.map(tag => <span key={tag.id} className="budget-tag" style={{borderColor: tag.color}}><i style={{background: tag.color}}/>{tag.name}</span>)}</div><div className="execution-amounts"><div><small>{text("actualSpending2")}</small><strong>{money(actual, currency)}</strong></div><div><small>{scope === "year" ? text(grouped ? "tagBudget" : "projectBudget") : text("monthlyPlan")}</small><b>{planned === null ? text("unplanned") : money(planned, currency)}</b></div></div><div className="progress"><span style={{ width: `${width}%`, background: item.color }}/></div><div className="execution-foot"><span>{scope === "year" ? text("remainingValue", { v0: money(item.remaining, currency) }) : item.monthly_variance === null ? text("noMonthlyPlanActualSpendingIsStillRecorded") : text("planDifferenceValue", { v0: money(item.monthly_variance, currency) })}</span><button className="text-button" onClick={() => onDetail(item)}>{text("details")}<ArrowRight size={13}/></button></div></article>;
}
function DetailTable({ base, detail, currency, year }: {
    base: string;
    detail: Detail;
    currency: string;
    year: number;
}) {
    const money = useMoney();
    const text = useTranslations("analysis");
    const [offset, setOffset] = useState(0);
    const [pageSize, setPageSize] = useState(30);
    const [expenseTag, setExpenseTag] = useState("");
    const locale = useLocale();
    const params = new URLSearchParams({ year: String(year), currency, offset: String(offset), limit: String(pageSize), group_refunds: "true" });
    if (expenseTag) params.set("expense_tag_id", expenseTag);
    if (detail.item)
        params.set("item_id", detail.item);
    if (detail.tag)
        params.set("tag_id", detail.tag);
    if (detail.state)
        params.set("state", detail.state);
    if (detail.month)
        params.set("month", String(detail.month));
    const {organization, user, revision, refresh} = useWorkspace();
    const distributionText = useTranslations("distribution");
    const [editing, setEditing] = useState<string | null>(null);
    const [editingConsumption, setEditingConsumption] = useState<Consumption | null>(null);
    const [target, setTarget] = useState("");
    const [assignment, setAssignment] = useState<Distribution | null>(null);
    const [selected, setSelected] = useState<string[]>([]);
    const [batchTarget, setBatchTarget] = useState("");
    const action = useAction();
    const organizationBase = `/organizations/${organization.id}`;
    const tagConfig = useLoad<ClassificationConfig>(`${organizationBase}/distribution/classification?year=${year}`, revision);
    const sortedTags = [...(tagConfig.data?.tags ?? [])].sort((a, b) => compareTagNames(locale)(a.name, b.name));
    const budgets = useLoad<Budget[]>(`${organizationBase}/budgets`, revision);
    const budget = budgets.data?.find(value => value.year === year && value.currency === currency && value.status === "locked");
    const records = useLoad<Page<DetailConsumption>>(`${base}/consumptions?${params}`, revision);
    const canEdit = (item: Consumption) => organization.role === "admin" || organization.consumption_access === "edit" || item.created_by === user.id;
    const editableItems = records.data?.items.filter(item => canEdit(item) && item.kind !== "refund") ?? [];
    const selectedItems = editableItems.filter(item => selected.includes(item.id));
    function saveBatch() {
        void action.run(async () => {
            await write(`${organizationBase}/distribution/batch`, "POST", {assignments: selectedItems.map(item => ({consumption_id: item.id, version: item.version, state: batchTarget === "unclassified" ? "unclassified" : batchTarget === "outside" ? "outside" : "project", ...(batchTarget !== "unclassified" ? {budget_id: budget?.id, budget_version: budget?.version} : {}), ...(batchTarget !== "unclassified" && batchTarget !== "outside" ? {item_id: batchTarget} : {})}))});
            setSelected([]); setBatchTarget(""); setEditing(null); refresh();
        });
    }
    function save(item: Consumption) {
        void action.run(async () => {
            await write(`${organizationBase}/distribution`, "PUT", {consumption_id: item.id, version: assignment?.consumption.version ?? item.version, state: target === "unclassified" ? "unclassified" : target === "outside" ? "outside" : "project", ...(target !== "unclassified" ? {budget_id: budget?.id, budget_version: budget?.version} : {}), ...(target !== "unclassified" && target !== "outside" ? {item_id: target} : {})});
            setEditing(null); setTarget(""); setSelected([]); refresh();
        });
    }
    return <>{editingConsumption && <ConsumptionForm key={`${editingConsumption.id}:${editingConsumption.version}`} item={editingConsumption} onClose={() => setEditingConsumption(null)}/>}<ErrorNotice error={records.error || budgets.error || tagConfig.error || action.error}/><div className="analysis-detail-batch"><label className="inline-label">{distributionText("expenseTags")}<select aria-label={distributionText("filterByTag")} value={expenseTag} disabled={action.busy || tagConfig.loading} onChange={event => {setExpenseTag(event.target.value);setOffset(0);setSelected([]);setEditing(null);setBatchTarget("");action.clear();}}><option value="">{distributionText("allTags")}</option><option value="__untagged__">{distributionText("untagged")}</option>{sortedTags.map(tag => <option key={tag.id} value={tag.id}>{tag.name}</option>)}</select></label></div>{records.loading ? <Loading /> : records.data?.items.length ? <>{editableItems.length > 0 && <div className="analysis-detail-batch"><button disabled={action.busy} onClick={() => setSelected(selectedItems.length === editableItems.length ? [] : editableItems.map(item => item.id))}>{distributionText(selectedItems.length === editableItems.length ? "clearPageSelection" : "selectEditablePage")}</button>{selectedItems.length > 0 && <><span>{distributionText("selectedCount", {count: selectedItems.length})}</span><select aria-label={distributionText("bulkAllocationTarget")} value={batchTarget} disabled={action.busy} onChange={event => setBatchTarget(event.target.value)}><option value="" disabled>{distributionText("chooseASharedTarget")}</option><option value="unclassified">{distributionText("moveBackToUnclassified")}</option>{budget && <><option value="outside">{distributionText("outsideBudget")}</option>{budget.items.filter(item => item.active).map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</>}</select><button className="primary" disabled={!batchTarget || action.busy} onClick={saveBatch}>{text("changeAssignment")}</button></>}</div>}<div className="detail-list">{records.data.items.map(item => <div key={item.id} className="analysis-detail-record"><div className="analysis-detail-fact">{canEdit(item) && item.kind !== "refund" && <input type="checkbox" aria-label={text("selectTransaction", {name: item.merchant || item.description || text("noDescription")})} checked={selected.includes(item.id)} disabled={action.busy} onChange={event => setSelected(values => event.target.checked ? [...values, item.id] : values.filter(id => id !== item.id))}/>}<span>{canEdit(item) ? <button type="button" className="analysis-detail-name" disabled={action.busy} onClick={() => setEditingConsumption(item)}>{item.merchant || item.description || text("noDescription")}</button> : <b>{item.merchant || item.description || text("noDescription")}</b>}<small>{item.occurred_on}{item.accounting_on !== item.occurred_on && text("accountingValue", { v0: item.accounting_on })}</small><span className="budget-tag-list analysis-detail-tags">{item.tags.length ? item.tags.map(tag => <ExpenseTagBadge key={tag.id} tag={tag}/>) : <small>{distributionText("untagged")}</small>}</span></span><strong className={item.kind === "refund" ? "refund" : ""}>{item.kind === "refund" ? "−" : ""}{money(item.amount, item.currency)}</strong></div>{item.refunds.length > 0 && <div className="analysis-linked-refunds">{item.refunds.map(refund => <div key={refund.id}><span>{text("linkedRefund")} · {refund.occurred_on}</span><span className="refund">−{money(refund.amount, refund.currency)}</span></div>)}<div><b>{text("netExpense")}</b><strong>{money(item.net_amount ?? item.amount, item.currency)}</strong></div></div>}{canEdit(item) && item.kind !== "refund" && <>{editing === item.id ? <div className="analysis-detail-editor"><select aria-label={text("changeAssignment")} value={target} disabled={action.busy} onChange={event => setTarget(event.target.value)}><option value="" disabled>{text("changeAssignment")}</option><option value="unclassified">{distributionText("moveBackToUnclassified")}</option>{budget && <><option value="outside">{distributionText("outsideBudget")}</option>{assignment?.candidates.length ? <optgroup label={distributionText("recommendedTargets")}>{assignment.candidates.map(value => <option key={value.item_id} value={value.item_id}>{value.name}</option>)}</optgroup> : null}<optgroup label={distributionText("otherTargets")}>{budget.items.filter(value => (value.active || value.id === assignment?.item_id) && !assignment?.candidates.some(candidate => candidate.item_id === value.id)).map(value => <option key={value.id} value={value.id}>{value.name}</option>)}</optgroup></>}</select><button disabled={!target || action.busy} onClick={() => save(item)}>{distributionText("save")}</button><button disabled={action.busy} onClick={() => {setEditing(null); action.clear();}}>{distributionText("cancel")}</button></div> : <button className="text-button" disabled={action.busy || budgets.loading} onClick={() => void action.run(async () => {const row = await api<Distribution>(`${organizationBase}/distribution/record/${item.id}`); setAssignment(row); setTarget(row.state === "project" ? row.item_id ?? "" : row.state); setEditing(item.id);})}>{text("changeAssignment")}</button>}</>}</div>)}</div><Pager pageSize={pageSize} onPageSizeChange={value => {setPageSize(value);setSelected([]);setEditing(null);}} offset={offset} count={records.data.items.length} total={records.data.total} onChange={value => {setOffset(value);setSelected([]);setEditing(null);}}/></> : !records.error && <Empty title={text("noTransactionsInThisSelection")}/>}</>;
}
