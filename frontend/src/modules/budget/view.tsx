"use client";
import {TagBadge} from "@/shared/tag-badge";
import {useMonthName} from "@/i18n/months";
import {useLocale, useTranslations} from "next-intl";
import { useState } from "react";
import { ArrowDown, ArrowRight, ArrowUp, ArrowUpDown, Check, ChevronDown, Copy, LockKeyhole, Plus } from "lucide-react";
import { useWorkspace } from "@/shared/context";
import { useAction, useLoad } from "@/shared/hooks";
import { write } from "@/shared/api";
import {ConsumptionForm} from "../consumption/view";
import {today} from "@/shared/money";
import {decimal, units} from "@/shared/money";
import {useMoney} from "@/i18n/money";
import { Empty, ErrorNotice, Loading, Modal, Pager } from "@/shared/ui";
import { BudgetCharts } from "./charts";
import {TagManager} from "../distribution/tag-manager";
import {expenseTagGroupColor, groupExpenseTags} from "../distribution/tag-order";
import type { Allocation, Budget, BudgetItem, BudgetTag } from "@/shared/types";
type Dialog = {
    type: "create" | "copy" | "lock";
} | {
    type: "item";
    item?: BudgetItem;
    month?: number;
    correction?: boolean;
} | {
    type: "months";
    item: BudgetItem;
    month?: number;
} | {
    type: "delete";
    item: BudgetItem;
};
function amountInput(value: string | null | undefined, currency: string) {
    if (!value || !/^\d+(\.\d{0,4})?$/.test(value)) return value ?? "";
    const precision = currency === "JPY" ? 0 : 2;
    const scale = precision === 0 ? 10000n : 100n;
    const rounded = (units(value) + scale / 2n) / scale;
    return precision === 0 ? String(rounded) : `${rounded / 100n}.${String(rounded % 100n).padStart(2, "0")}`;
}
type BudgetSortKey = "name" | "amount" | "months" | "tags";
const sortColumns = [{key: "name", label: "budgetProject"}, {key: "amount", label: "annualAmount"}, {key: "months", label: "monthlyPlan"}, {key: "tags", label: "tags"}] as const;
function budgetTagRecords(budget: Budget) { return budget.tags.map(tag => ({...tag, version: budget.version})); }
function budgetTagDefaultColor(budget: Budget) { return groupExpenseTags(budgetTagRecords(budget), "zh-CN", false, budget.group_order)[0]?.tags[0]?.color ?? expenseTagGroupColor(0); }
export function BudgetView() {
    const [recordItem, setRecordItem] = useState<BudgetItem | null>(null);
    const money = useMoney();
    const text = useTranslations("budget");
    const locale = useLocale();
    const { organization, year, revision, refresh, setYear, navigate } = useWorkspace();
    const [dialog, setDialog] = useState<Dialog | null>(null);
    const [pagination, setPagination] = useState({budgetId: "", offset: 0, pageSize: 30});
    const [sorting, setSorting] = useState<{budgetId: string; key: BudgetSortKey | null; direction: "asc" | "desc"}>({budgetId: "", key: null, direction: "asc"});
    const [tagDialog, setTagDialog] = useState<BudgetTag | "new" | null>(null);
    const response = useLoad<Budget[]>(`/organizations/${organization.id}/budgets`, revision);
    const action = useAction();
    const budget = response.data?.find(value => value.year === year);
    const tagBudget = response.data?.slice().sort((a, b) => b.year - a.year)[0];
    const roots = budget?.items.filter(item => item.parent_id === null) ?? [];
    const pageSize = pagination.budgetId === budget?.id ? pagination.pageSize : 30;
    const offset = Math.min(pagination.budgetId === budget?.id ? pagination.offset : 0, Math.max(0, Math.ceil(roots.length / pageSize) - 1) * pageSize);
    const sortKey = sorting.budgetId === budget?.id ? sorting.key : null;
    const direction = sorting.budgetId === budget?.id ? sorting.direction : "asc";
    const collator = new Intl.Collator(locale, {numeric: true, sensitivity: "base"});
    const tagNames = (item: BudgetItem) => item.tags.map(tag => tag.name).sort(collator.compare);
    const sortedItems = [...roots].sort((a, b) => {
        if (!sortKey) return 0;
        let comparison = 0;
        if (sortKey === "name") comparison = collator.compare(a.name, b.name);
        if (sortKey === "amount") {
            if (a.amount === null || b.amount === null) return a.amount === b.amount ? 0 : a.amount === null ? 1 : -1;
            const left = units(a.amount), right = units(b.amount);
            comparison = left === right ? 0 : left < right ? -1 : 1;
        }
        if (sortKey === "months") comparison = a.allocations.length - b.allocations.length;
        if (sortKey === "tags") {
            const left = tagNames(a), right = tagNames(b);
            if (!left.length || !right.length) return left.length === right.length ? 0 : !left.length ? 1 : -1;
            for (let index = 0; index < Math.min(left.length, right.length); index++) {
                comparison = collator.compare(left[index], right[index]);
                if (comparison) break;
            }
            if (!comparison) comparison = left.length - right.length;
        }
        return comparison * (direction === "asc" ? 1 : -1) || collator.compare(a.name, b.name);
    });
    const pageItems = sortedItems.slice(offset, offset + pageSize);
    function sortBy(key: BudgetSortKey) {
        if (!budget) return;
        setSorting({budgetId: budget.id, key, direction: sortKey === key && direction === "asc" ? "desc" : "asc"});
        setPagination({budgetId: budget.id, offset: 0, pageSize});
    }
    const admin = organization.role === "admin";
    const editable = admin && budget?.status === "draft";
    const base = `/organizations/${organization.id}/budgets`;
    const saved = () => { setDialog(null); refresh(); };
    if (response.loading)
        return <Loading />;
    if (response.error)
        return <><ErrorNotice error={response.error}/><button onClick={refresh}>{text("reloadBudget")}</button></>;
    return <>{budget && recordItem && <ConsumptionForm key={recordItem.id} item={null} budgetTarget={{budget_id: budget.id, budget_version: budget.version, item_id: recordItem.id, name: recordItem.name}} defaults={{amount: recordItem.amount ?? recordItem.effective_amount ?? "", currency: budget.currency, merchant: recordItem.name, occurred_on: `${budget.year}-${String([...recordItem.allocations].filter(value => Number(value.amount) > 0).sort((a, b) => a.month - b.month)[0]?.month ?? Number(today(organization.timezone).slice(5, 7))).padStart(2, "0")}-01`}} budgetMonths={{year: budget.year, months: [...recordItem.allocations].filter(value => Number(value.amount) > 0).sort((a, b) => a.month - b.month).map(value => value.month)}} onClose={() => setRecordItem(null)}/ >}{tagBudget && tagDialog && <TagForm budget={tagBudget} tag={tagDialog === "new" ? undefined : tagDialog} onClose={() => setTagDialog(null)} onSaved={() => {setTagDialog(null); refresh();}}/>}<div className="section-intro with-action"><div><p>MAKE ROOM FOR WHAT MATTERS</p><h2>{text("planForWhatMatters")}</h2><span>{text("yourAnnualBudgetIsWhatYouIntendToSpend")}</span></div>{admin && <div className="button-row">{response.data!.length > 0 && <button onClick={() => setDialog({ type: "copy" })}><Copy size={16}/>{text("copyBudget")}</button>}{budget?.status === "draft" && <button className="primary" onClick={() => { action.clear(); setDialog({ type: "lock" }); }}><LockKeyhole size={16}/>{text("confirmBudget")}</button>}</div>}</div><ErrorNotice error={action.error}/>{!budget && tagBudget && <details className="panel budget-project-expander"><summary className="budget-project-summary"><div className="budget-project-summary-heading"><h3>{text("budgetProjectsAndTotals")}</h3><ChevronDown size={18}/></div></summary><div className="budget-project-body"><BudgetTagManager key={tagBudget.id} budget={tagBudget} canEdit={admin} open={setTagDialog}/></div></details>}{!budget ? <section className="plan-origin"><span className="origin-year">{year}</span><div><span className="eyebrow">A FRESH START</span><h3>{text("whatWillYouMakeRoomForThisYear")}</h3><p>{text("startWithOneBudgetProjectRecordTransactionsNowAnd")}</p>{admin ? <button className="primary" onClick={() => setDialog({ type: "create" })}>{text("createBudgetForValue", {v0: year})}<Plus size={16}/></button> : <span className="muted">{text("askAnAdministratorToCreateAndConfirmABudget")}</span>}</div></section> : <><div className="budget-status-line"><span className={`pill ${budget.status === "locked" ? "green" : ""}`}>{budget.status === "locked" ? <><LockKeyhole size={13}/>{text("confirmedBudgetLocked")}</> : text("draftAllocationNotStarted")}</span><span>{budget.name} · {budget.currency}</span><small>{text("budgetVersion", {version: budget.version})}</small></div><details key={budget.id} className="panel budget-project-expander"><summary className="budget-project-summary"><div className="budget-project-summary-heading"><div><span className="eyebrow">YOUR BUDGET, YOUR PRIORITIES</span><h3>{text("budgetProjectsAndTotals")}</h3></div><ChevronDown size={18}/></div><div className="budget-summary"><div><span>{text("annualProjectTotal")}</span><strong>{money(budget.total, budget.currency)}</strong></div><div><span>{text("topLevelProjects")}</span><strong>{text("budgetItemCount", {count: roots.length})}</strong></div><div><span>{text("planningBasis")}</span><strong className="summary-text">{text("annualTotal")}<small>{text("monthsOptional")}</small></strong></div></div></summary><div className="budget-project-body">{tagBudget && <BudgetTagManager key={tagBudget.id} budget={tagBudget} canEdit={admin} open={setTagDialog}/ >}<div className="section-heading"><p>{editable ? text("flatProjectsWithTags") : budget.status === "locked" ? text("theBudgetIsLockedKeepRecordingTransactionsProjectAnd") : text("youCanViewThisBudgetAdministratorsManageItsContents")}</p>{editable && <button className="primary" onClick={() => setDialog({type: "item"})}><Plus size={16}/>{text("addBudgetProject")}</button>}</div>{roots.length ? <div className="budget-table"><div className="budget-table-head">{sortColumns.map(column => <span key={column.key}><button type="button" className="budget-sort-button" aria-pressed={sortKey === column.key} aria-label={text("sortColumn", {field: text(column.label), direction: text(sortKey === column.key && direction === "asc" ? "sortDescending" : "sortAscending")})} onClick={() => sortBy(column.key)}>{text(column.label)}{sortKey === column.key ? direction === "asc" ? <ArrowUp size={13} aria-hidden="true"/> : <ArrowDown size={13} aria-hidden="true"/> : <ArrowUpDown size={13} aria-hidden="true"/>}</button></span>)}<span>{text("actions")}</span></div>{pageItems.map(item => <div key={item.id} className="budget-row"><div className="item-name"><b>{item.name}</b>{!item.active && <small>{text("inactive")}</small>}</div><span className="amount">{money(item.amount, budget.currency)}</span><span className="muted">{item.allocations.length ? text("valueMonths", {v0: item.allocations.length}) : text("notPlannedYet")}</span><div className="budget-tag-list budget-tags-cell">{item.tags.map(tag => <TagBadge key={tag.id} tag={tag} kind="budget"/>)}</div><div className="row-actions">{item.active && <button disabled={budget.status !== "locked"} onClick={() => setRecordItem(item)}>{text("recordTransaction")}</button>}{editable ? <><button onClick={() => setDialog({type: "item", item})}>{text("edit")}</button><button className="danger-text" onClick={() => {action.clear(); setDialog({type: "delete", item});}}>{text("delete")}</button></> : admin && <button onClick={() => setDialog({type: "item", item, correction: true})}>{text("adminCorrection")}</button>}</div></div>)}</div> : <Empty title={text("noBudgetProjectsYet")}>{text("startWithDiningEverydayLifeOrSomethingYouWant")}</Empty>}<Pager offset={offset} count={pageItems.length} total={roots.length} pageSize={pageSize} onChange={next => setPagination(previous => ({budgetId: budget.id, offset: next, pageSize: previous.budgetId === budget.id ? previous.pageSize : pageSize}))} onPageSizeChange={next => setPagination({budgetId: budget.id, offset: 0, pageSize: next})}/></div></details><BudgetCharts budget={budget} editable={!!editable} onCreate={month => setDialog({ type: "item", month })} onMonths={(item, month) => setDialog({ type: "months", item, month })}/><div className="notice"><span>{text("budgetsAndActualTransactionsAreSeparateConfirmingABudget")}</span><button onClick={() => navigate("analysis")}>{text("viewExecutionAnalysis")}<ArrowRight size={15}/></button></div></>}{dialog?.type === "create" && <Modal title={text("createBudgetForValue", { v0: year })} onClose={() => setDialog(null)}><CreateBudget onSaved={saved}/></Modal>}{dialog?.type === "copy" && <Modal title={text("copyAnnualBudget")} onClose={() => setDialog(null)}><CopyBudget budgets={response.data!} source={budget} onSaved={value => { saved(); setYear(value); }}/></Modal>}{dialog?.type === "item" && budget && <ItemForm budget={budget} dialog={dialog} onClose={() => setDialog(null)} onSaved={saved}/>} {dialog?.type === "months" && budget && <MonthForm budget={budget} item={dialog.item} month={dialog.month} onClose={() => setDialog(null)} onSaved={saved}/>} {dialog?.type === "lock" && budget && <Modal title={text("confirmAndLockThisBudget")} onClose={() => setDialog(null)} busy={action.busy}><p>{text("allocationBeginsAfterConfirmationProjectsAmountsStructureAndMonthly")}</p><p className="muted">{text("everyProjectMustHaveAKnownAmountMonthlyPlans")}</p><ErrorNotice error={action.error}/><div className="form-actions"><button disabled={action.busy} onClick={() => setDialog(null)}>{text("continuePlanning")}</button><button className="primary" disabled={action.busy} onClick={() => void action.run(async () => { await write(`${base}/${budget.id}/lock`, "POST", { version: budget.version }); saved(); })}><Check size={16}/>{text("confirmBudget")}</button></div></Modal>}{dialog?.type === "delete" && budget && <Modal title={text("deleteValue", { v0: dialog.item.name })} onClose={() => setDialog(null)} busy={action.busy}><p>{text("subprojectsAndMonthlyPlansWillAlsoBeRemovedAudit")}</p><ErrorNotice error={action.error}/><div className="form-actions"><button disabled={action.busy} onClick={() => setDialog(null)}>{text("keep")}</button><button className="danger" disabled={action.busy} onClick={() => void action.run(async () => { await write(`${base}/${budget.id}/items/${dialog.item.id}/delete`, "POST", { version: budget.version }); saved(); })}>{text("confirmDeletion")}</button></div></Modal>}</>;
}

function BudgetTagManager({budget, canEdit: draftEditable, open}: {budget: Budget; canEdit: boolean; open: (tag: BudgetTag | "new") => void}) {
    const text = useTranslations("budget");
    const {organization, refresh} = useWorkspace();
    const canEdit = draftEditable || organization.role === "admin" && budget.status === "locked";
    const base = `/organizations/${organization.id}/budgets/${budget.id}`;
    return <TagManager kind="budget" id={`budget-tags-${budget.id}`} title={text("budgetTags")} description={text(canEdit ? "tagManagerHelp" : "tagManagerReadOnly")} addLabel={text("addTag")} emptyLabel={text("noBudgetTags")} tags={budgetTagRecords(budget)} groupOrder={budget.group_order} canEdit={canEdit} onAdd={() => open("new")} onEdit={tag => open(tag)} onMove={async (tag, group) => {await write(`${base}/tags/${tag.id}/group`, "PUT", {version: budget.version, group_key: group}); refresh();}} onReorder={async groups => {await write(`${base}/tag-groups/order`, "PUT", {version: budget.version, groups}); refresh();}} onReset={async items => {await write(`${base}/tags/colors`, "PUT", {version: budget.version, items: items.map(({id, color}) => ({id, color}))}); refresh();}}/>;
}
function CreateBudget({ onSaved }: {
    onSaved: () => void;
}) {
    const text = useTranslations("budget");
    const { year, organization } = useWorkspace();
    const action = useAction();
    return <form onSubmit={event => { event.preventDefault(); const values = new FormData(event.currentTarget); void action.run(async () => { await write(`/organizations/${organization.id}/budgets`, "POST", { year, name: values.get("name"), currency: values.get("currency") }); onSaved(); }); }}><label>{text("name")}<input name="name" required maxLength={120} defaultValue={text("valueBudget", { v0: year })} autoFocus/></label><label>{text("budgetCurrency")}<select name="currency" defaultValue={organization.currency}>{["CNY", "USD", "JPY", "HKD", "EUR"].map(value => <option key={value}>{value}</option>)}</select></label><p className="muted">{text("eachOrganizationHasOneBudgetPerYearItsCurrency")}</p><ErrorNotice error={action.error}/><button className="primary wide" disabled={action.busy}>{text("createDraft")}<Plus size={16}/></button></form>;
}
function CopyBudget({ budgets, source, onSaved }: {
    budgets: Budget[];
    source?: Budget;
    onSaved: (year: number) => void;
}) {
    const text = useTranslations("budget");
    const { year, organization } = useWorkspace();
    const action = useAction();
    return <form onSubmit={event => { event.preventDefault(); const values = new FormData(event.currentTarget); const selected = budgets.find(item => item.id === values.get("source"))!; const targetYear = Number(values.get("year")); void action.run(async () => { await write(`/organizations/${organization.id}/budgets/${selected.id}/copy`, "POST", { source_version: selected.version, year: targetYear, name: text("valueBudget", { v0: targetYear }) }); onSaved(targetYear); }); }}><label>{text("sourceBudget")}<select name="source" defaultValue={source?.id ?? budgets[0]?.id}>{budgets.map(value => <option key={value.id} value={value.id}>{value.year} · {value.name}</option>)}</select></label><label>{text("targetYear")}<input name="year" type="number" min={2000} max={2200} required defaultValue={source ? year + 1 : year}/></label><p className="muted">{text("copyStructureAmountsAndMonthlyPlansIntoAnIndependent")}</p><ErrorNotice error={action.error}/><button className="primary wide" disabled={action.busy}>{text("copyToNewDraft")}<Copy size={16}/></button></form>;
}
function ItemForm({ budget, dialog, onClose, onSaved }: {
    budget: Budget;
    dialog: Extract<Dialog, {
        type: "item";
    }>;
    onClose: () => void;
    onSaved: () => void;
}) {
    const money = useMoney();
    const monthName = useMonthName();
    const text = useTranslations("budget");
    const { organization } = useWorkspace();
    const action = useAction();
    const item = dialog.item;
    const [tagIds, setTagIds] = useState(item?.tags.map(tag => tag.id) ?? []);
    const [mode, setMode] = useState("annual");
    const [annualAmount, setAnnualAmount] = useState(() => amountInput(item?.amount, budget.currency));
    const [monthlyAmount, setMonthlyAmount] = useState(() => {
        const allocations = item?.allocations ?? [];
        return allocations.length === 12 && allocations.every(value => value.amount === allocations[0].amount) &&
            units(allocations[0].amount) * 12n === units(item?.amount ?? "0") ? amountInput(allocations[0].amount, budget.currency) : "";
    });
    const amount = mode === "monthly" ? monthlyAmount : annualAmount;
    const setAmount = (value: string) => mode === "monthly" ? setMonthlyAmount(value) : setAnnualAmount(value);
    const [monthsOpen, setMonthsOpen] = useState(false);
    const [months, setMonths] = useState<Record<number, string>>(() => Object.fromEntries(item?.allocations.map(value => [value.month, amountInput(value.amount, budget.currency)]) ?? []));
    const annual = mode === "monthly" ? decimal(units(amount) * 12n) : amount;
    const correction = dialog.correction;
    const title = correction ? text("administratorCorrection") : item ? text("editBudgetProject") : text("addBudgetProject");
    return <><Modal title={title} onClose={onClose} busy={action.busy}><form onSubmit={event => { event.preventDefault(); const values = new FormData(event.currentTarget); const allocations = mode === "monthly" ? Array.from({ length: 12 }, (_, index) => ({ month: index + 1, amount })) : dialog.month && annual ? [{ month: dialog.month, amount: annual }] : Object.entries(months).filter(([, value]) => value !== "").map(([month, value]) => ({month: Number(month), amount: value})); const payload = { version: budget.version, name: values.get("name"), amount: annual === "" ? null : annual, tag_ids: tagIds, icon: item?.icon ?? "circle", description: values.get("description"), active: values.get("active") !== "off", ...(allocations ? { allocations } : {}), ...(correction ? { confirmed: true, reason: values.get("reason") } : {}) }; let path = `/organizations/${organization.id}/budgets/${budget.id}`; path += correction ? `/corrections/${item!.id}` : item ? `/items/${item.id}` : "/items"; void action.run(async () => { await write(path, item && !correction ? "PUT" : "POST", payload); onSaved(); }); }}><label>{text("projectName")}<input name="name" required maxLength={120} defaultValue={item?.name} autoFocus/></label><fieldset className="budget-tag-options"><legend>{text("tags")}</legend>{budget.tags.length ? budget.tags.map(tag => <label key={tag.id} className="checkbox-label"><input type="checkbox" checked={tagIds.includes(tag.id)} onChange={event => setTagIds(previous => event.target.checked ? [...previous, tag.id] : previous.filter(id => id !== tag.id))}/><span className="budget-tag" style={{borderColor: tag.color}}><i style={{background: tag.color}}/>{tag.name}</span></label>) : <p className="muted">{text("addTagsFirst")}</p>}</fieldset>{!dialog.month && <div className="segmented"><button type="button" aria-pressed={mode === "annual"} onClick={() => setMode("annual")}>{text("annualTotal2")}</button><button type="button" aria-pressed={mode === "monthly"} onClick={() => setMode("monthly")}>{text("monthlyAmount12")}</button></div>}<label>{mode === "monthly" ? text("monthlyAmount") : text("annualTotal2")}<input type="number" min={0} step={budget.currency === "JPY" ? "1" : "0.01"} value={amount} onChange={event => setAmount(event.target.value)} onBlur={() => setAmount(amountInput(amount, budget.currency))} placeholder={text("mayBeEmptyInADraft")} required={mode === "monthly" || !!dialog.month || !!correction}/></label>{mode === "monthly" && <div className="calculation-note">{text("annualAmountFromMonthly", {amount: money(annual, budget.currency)})}</div>}{dialog.month && <p className="calculation-note">{text("annualAmountInMonth", {month: monthName(dialog.month)})}</p>}{mode === "annual" && !dialog.month && <div className="item-month-plan-button"><button type="button" disabled={!annual} onClick={() => setMonthsOpen(true)}>{text("monthlyPlan")}</button><small className="muted">{text("scheduledAmount", {amount: money(decimal(Object.values(months).reduce((sum, value) => sum + units(value), 0n)), budget.currency)})}</small></div>}<label>{text("descriptionHelpsClassifyTransactions")}<textarea name="description" maxLength={4000} defaultValue={item?.description} rows={2}/></label>{item && <label>{text("availability")}<select name="active" defaultValue={item.active ? "on" : "off"}><option value="on">{text("active")}</option><option value="off">{text("inactiveHistoryRetained")}</option></select></label>}{correction && <><div className="notice">{text("correctionsDoNotUnlockTheBudgetTheReasonAnd")}</div><label>{text("reasonForCorrection")}<textarea name="reason" required maxLength={1000} rows={2}/></label><label className="checkbox-label"><input type="checkbox" required/>{text("iConfirmThisIsANecessaryCorrection")}</label></>}<ErrorNotice error={action.error}/><div className="form-actions"><button type="button" disabled={action.busy} onClick={onClose}>{text("cancel")}</button><button className="primary" disabled={action.busy}>{action.busy ? text("saving") : correction ? text("confirmAuditedCorrection") : text("saveProject")}</button></div></form></Modal>{monthsOpen && <DraftMonthPlan currency={budget.currency} annual={annual} initial={months} onClose={() => setMonthsOpen(false)} onConfirm={values => {setMonths(values); setMonthsOpen(false);}}/>}</>;
}
function MonthForm({ budget, item, month, onClose, onSaved }: {
    budget: Budget;
    item: BudgetItem;
    month?: number;
    onClose: () => void;
    onSaved: () => void;
}) {
    const money = useMoney();
    const monthName = useMonthName();
    const text = useTranslations("budget");
    const { organization } = useWorkspace();
    const action = useAction();
    const [values, setValues] = useState<Record<number, string>>(() => Object.fromEntries(item.allocations.map(value => [value.month, amountInput(value.amount, budget.currency)])));
    const sum = Object.values(values).reduce((total, value) => total + units(value), 0n);
    const overflow = item.amount === null ? sum > 0n : sum > units(item.amount);
    const path = `/organizations/${organization.id}/budgets/${budget.id}/items/${item.id}`;
    const preset = (mode: string, month?: number) => void action.run(async () => { await write(`${path}/allocation-preset`, "POST", { version: budget.version, mode, ...(month ? { month } : {}) }); onSaved(); });
    return <Modal title={text("valueMonthlyPlan", { v0: item.name })} onClose={onClose} busy={action.busy}><div className="section-heading"><p>{text("budgetItemTotal", {amount: money(item.amount, budget.currency)})}</p><button disabled={action.busy || item.amount === null} onClick={() => preset("even")}>{text("spreadEvenlyAcrossAllMonths")}</button></div><form onSubmit={event => { event.preventDefault(); const allocations: Allocation[] = Object.entries(values).filter(([, value]) => value !== "").map(([key, value]) => ({ month: Number(key), amount: value })); void action.run(async () => { await write(`${path}/allocations`, "PUT", { version: budget.version, allocations }); onSaved(); }); }}><div className="month-inputs">{Array.from({ length: 12 }, (_, index) => index + 1).map(value => <label key={value} className={value === month ? "context-month" : ""}><span>{monthName(value, "short")}<button type="button" disabled={action.busy || item.amount === null} onClick={() => preset("all", value)}>{text("all")}</button></span><input aria-label={text("plannedAmountForMonthValue", { v0: monthName(value) })} type="number" min={0} step={budget.currency === "JPY" ? "1" : "0.01"} value={values[value] ?? ""} onChange={event => setValues(previous => ({ ...previous, [value]: event.target.value }))} onBlur={() => setValues(previous => ({ ...previous, [value]: amountInput(previous[value], budget.currency) }))} placeholder={text("unplanned")} autoFocus={value === month} data-autofocus={value === month ? "true" : undefined}/></label>)}</div><div className={`calculation-note ${overflow ? "negative" : ""}`}>{text("scheduledAmount", {amount: money(decimal(sum), budget.currency)})} · {item.amount === null ? text("enterTheProjectAmountFirst") : text("unplannedValue", { v0: money(decimal(units(item.amount) - sum), budget.currency) })}</div><ErrorNotice error={action.error}/><div className="form-actions"><button type="button" disabled={action.busy} onClick={onClose}>{text("cancel")}</button><button className="primary" disabled={action.busy || overflow}>{text("saveMonthlyPlan")}</button></div></form></Modal>;
}

function TagForm({budget, tag, onClose, onSaved}: {budget: Budget; tag?: BudgetTag; onClose: () => void; onSaved: () => void}) {
    const text = useTranslations("budget");
    const {organization} = useWorkspace();
    const action = useAction();
    const base = `/organizations/${organization.id}/budgets/${budget.id}/tags`;
    return <Modal title={text(tag ? "editTag" : "addTag")} onClose={onClose} busy={action.busy}><form onSubmit={event => {event.preventDefault(); const data = new FormData(event.currentTarget); void action.run(async () => {await write(tag ? `${base}/${tag.id}` : base, tag ? "PUT" : "POST", {version: budget.version, name: data.get("name"), color: data.get("color")}); onSaved();});}}><label>{text("tagName")}<input name="name" required maxLength={120} defaultValue={tag?.name} autoFocus/></label><label>{text("tagColor")}<input type="color" className="color-input" name="color" defaultValue={tag?.color ?? budgetTagDefaultColor(budget)}/></label><ErrorNotice error={action.error}/><div className="form-actions">{tag && <button type="button" className="danger-text" disabled={action.busy} onClick={() => void action.run(async () => {await write(`${base}/${tag.id}/delete`, "POST", {version: budget.version}); onSaved();})}>{text("deleteTag")}</button>}<button type="button" disabled={action.busy} onClick={onClose}>{text("cancel")}</button><button className="primary" disabled={action.busy}>{text("saveTag")}</button></div>{tag && <p className="muted">{text("deleteTagHelp")}</p>}</form></Modal>;
}

function DraftMonthPlan({currency, annual, initial, onClose, onConfirm}: {currency: string; annual: string; initial: Record<number, string>; onClose: () => void; onConfirm: (values: Record<number, string>) => void}) {
    const text = useTranslations("budget");
    const monthName = useMonthName();
    const money = useMoney();
    const [values, setValues] = useState(initial);
    const sum = Object.values(values).reduce((total, value) => total + units(value), 0n);
    const overflow = sum > units(annual);
    function distribute(month?: number) {
        const scale = currency === "JPY" ? 10000n : 100n;
        const total = units(annual) / scale;
        setValues(Object.fromEntries(Array.from({length: 12}, (_, index) => {
            const value = month ? (index + 1 === month ? total : 0n) : total / 12n + (BigInt(index) < total % 12n ? 1n : 0n);
            return [index + 1, amountInput(decimal(value * scale), currency)];
        })));
    }
    return <Modal title={text("monthlyPlan")} onClose={onClose}><div className="section-heading"><p>{text("budgetItemTotal", {amount: money(annual, currency)})}</p><button type="button" onClick={() => distribute()}>{text("spreadEvenlyAcrossAllMonths")}</button></div><form onSubmit={event => {event.preventDefault(); if (!overflow) onConfirm(values);}}><div className="month-inputs">{Array.from({length: 12}, (_, index) => index + 1).map(month => <label key={month}><span>{monthName(month, "short")}<button type="button" onClick={() => distribute(month)}>{text("all")}</button></span><input aria-label={text("plannedAmountForMonthValue", {v0: monthName(month)})} type="number" min={0} step={currency === "JPY" ? "1" : "0.01"} value={values[month] ?? ""} placeholder={text("unplanned")} onChange={event => setValues(previous => ({...previous, [month]: event.target.value}))} onBlur={() => setValues(previous => ({...previous, [month]: amountInput(previous[month], currency)}))}/></label>)}</div><div className={`calculation-note ${overflow ? "negative" : ""}`}>{text("scheduledAmount", {amount: money(decimal(sum), currency)})} · {text("unplannedValue", {v0: money(decimal(units(annual) - sum), currency)})}</div><div className="form-actions"><button type="button" onClick={onClose}>{text("cancel")}</button><button className="primary" disabled={overflow}>{text("confirmMonthlyPlan")}</button></div><p className="muted">{text("monthlyPlanDraftHelp")}</p></form></Modal>;
}
