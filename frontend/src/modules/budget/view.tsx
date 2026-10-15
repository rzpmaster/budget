"use client";
import {useMonthName} from "@/i18n/months";
import {useTranslations} from "next-intl";
import { useEffect, useState } from "react";
import { ArrowRight, Check, Copy, GripVertical, LockKeyhole, Plus } from "lucide-react";
import { useWorkspace } from "@/shared/context";
import { useAction, useLoad } from "@/shared/hooks";
import { write } from "@/shared/api";
import {decimal, units} from "@/shared/money";
import {useMoney} from "@/i18n/money";
import { Empty, ErrorNotice, Loading, Modal } from "@/shared/ui";
import { BudgetCharts } from "./charts";
import type { Allocation, Budget, BudgetItem } from "@/shared/types";
type Dialog = {
    type: "create" | "copy" | "lock";
} | {
    type: "item";
    item?: BudgetItem;
    parent?: BudgetItem;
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
const palette = ["#416d5c", "#b56248", "#a0803d", "#697994", "#89637a", "#66734f"];
export function BudgetView() {
    const money = useMoney();
    const text = useTranslations("budget");
    const { organization, year, revision, refresh, setYear, navigate } = useWorkspace();
    const [dialog, setDialog] = useState<Dialog | null>(null);
    const [dragged, setDragged] = useState<BudgetItem | null>(null);
    const [dropId, setDropId] = useState("");
    const response = useLoad<Budget[]>(`/organizations/${organization.id}/budgets`, revision);
    const action = useAction();
    const budget = response.data?.find(value => value.year === year);
    const roots = budget?.items.filter(item => item.parent_id === null) ?? [];
    const admin = organization.role === "admin";
    const editable = admin && budget?.status === "draft";
    const base = `/organizations/${organization.id}/budgets`;
    const saved = () => { setDialog(null); refresh(); };
    useEffect(() => {
        if (!dragged)
            return;
        let frame = 0;
        let speed = 0;
        const tick = () => { if (!speed)
            return; window.scrollBy(0, speed); frame = requestAnimationFrame(tick); };
        const stop = () => { speed = 0; cancelAnimationFrame(frame); frame = 0; };
        const over = (event: DragEvent) => { const edge = 100; const distance = event.clientY < edge ? event.clientY - edge : window.innerHeight - event.clientY < edge ? edge - (window.innerHeight - event.clientY) : 0; speed = distance ? Math.sign(distance) * Math.ceil(4 + Math.abs(distance) / edge * 16) : 0; if (!speed)
            stop();
        else if (!frame)
            frame = requestAnimationFrame(tick); };
        document.addEventListener("dragover", over);
        document.addEventListener("drop", stop);
        document.addEventListener("dragend", stop);
        return () => { stop(); document.removeEventListener("dragover", over); document.removeEventListener("drop", stop); document.removeEventListener("dragend", stop); };
    }, [dragged]);
    async function move(item: BudgetItem, targetParent: string, targetId?: string) {
        setDragged(null);
        setDropId("");
        if (!budget || !editable || !item.parent_id || item.id === targetId)
            return;
        const source = budget.items.filter(value => value.parent_id === item.parent_id).sort((a, b) => a.sort_order - b.sort_order);
        const nextSource = source.filter(value => value.id !== item.id);
        const target = item.parent_id === targetParent ? nextSource : budget.items.filter(value => value.parent_id === targetParent).sort((a, b) => a.sort_order - b.sort_order);
        const targetIndex = targetId ? target.findIndex(value => value.id === targetId) : target.length;
        target.splice(targetIndex < 0 ? target.length : targetIndex, 0, item);
        const groups = item.parent_id === targetParent ? [{ parent_id: targetParent, item_ids: target.map(value => value.id) }] : [{ parent_id: item.parent_id, item_ids: nextSource.map(value => value.id) }, { parent_id: targetParent, item_ids: target.map(value => value.id) }];
        await action.run(async () => { await write(`${base}/${budget.id}/order`, "PUT", { version: budget.version, groups }); refresh(); });
    }
    if (response.loading)
        return <Loading />;
    if (response.error)
        return <><ErrorNotice error={response.error}/><button onClick={refresh}>{text("reloadBudget")}</button></>;
    return <><div className="section-intro with-action"><div><p>MAKE ROOM FOR WHAT MATTERS</p><h2>{text("planForWhatMatters")}</h2><span>{text("yourAnnualBudgetIsWhatYouIntendToSpend")}</span></div>{admin && <div className="button-row">{response.data!.length > 0 && <button onClick={() => setDialog({ type: "copy" })}><Copy size={16}/>{text("copyBudget")}</button>}{budget?.status === "draft" && <button className="primary" onClick={() => { action.clear(); setDialog({ type: "lock" }); }}><LockKeyhole size={16}/>{text("confirmBudget")}</button>}</div>}</div><ErrorNotice error={action.error}/>{!budget ? <section className="plan-origin"><span className="origin-year">{year}</span><div><span className="eyebrow">A FRESH START</span><h3>{text("whatWillYouMakeRoomForThisYear")}</h3><p>{text("startWithOneBudgetProjectRecordTransactionsNowAnd")}</p>{admin ? <button className="primary" onClick={() => setDialog({ type: "create" })}>{text("createBudgetForValue", {v0: year})}<Plus size={16}/></button> : <span className="muted">{text("askAnAdministratorToCreateAndConfirmABudget")}</span>}</div></section> : <><div className="budget-status-line"><span className={`pill ${budget.status === "locked" ? "green" : ""}`}>{budget.status === "locked" ? <><LockKeyhole size={13}/>{text("confirmedBudgetLocked")}</> : text("draftAllocationNotStarted")}</span><span>{budget.name} · {budget.currency}</span><small>{text("budgetVersion", {version: budget.version})}</small></div><div className="budget-summary"><div><span>{text("annualProjectTotal")}</span><strong>{money(budget.total, budget.currency)}</strong></div><div><span>{text("topLevelProjects")}</span><strong>{text("budgetItemCount", {count: roots.length})}</strong></div><div><span>{text("planningBasis")}</span><strong className="summary-text">{text("annualTotal")}<small>{text("monthsOptional")}</small></strong></div></div><section className="panel"><div className="section-heading"><div><span className="eyebrow">YOUR BUDGET, YOUR PRIORITIES</span><h3>{text("budgetProjectsAndTotals")}</h3><p>{editable ? text("splitProjectsIntoSubprojectsDragSubprojectsToReorderOr") : budget.status === "locked" ? text("theBudgetIsLockedKeepRecordingTransactionsProjectAnd") : text("youCanViewThisBudgetAdministratorsManageItsContents")}</p></div>{editable && <button className="primary" onClick={() => setDialog({ type: "item" })}><Plus size={16}/>{text("addBudgetProject")}</button>}</div>{roots.length ? <div className="budget-table"><div className="budget-table-head"><span>{text("budgetProject")}</span><span>{text("annualAmount")}</span><span>{text("monthlyPlan")}</span><span>{text("actions")}</span></div>{roots.map(root => { const children = budget.items.filter(value => value.parent_id === root.id).sort((a, b) => a.sort_order - b.sort_order); return <div className="budget-group" key={root.id}><div className={`budget-row parent ${dropId === root.id ? "drop-target" : ""}`} onDragOver={event => { if (dragged) {
        event.preventDefault();
        setDropId(root.id);
    } }} onDrop={event => { event.preventDefault(); if (dragged)
        void move(dragged, root.id); }}><span className="item-name"><i style={{ background: root.color }}/><b>{root.name}</b>{!root.active && <small>{text("inactive")}</small>}</span><span className="amount">{money(root.effective_amount, budget.currency)}{root.amount === null && children.length > 0 && <small>{text("sumOfSubprojects")}</small>}</span><span className="muted">{children.length ? text("valueSubprojects", { v0: children.length }) : root.allocations.length ? text("valueMonths", { v0: root.allocations.length }) : text("notPlannedYet")}</span><div className="row-actions">{editable ? <><button onClick={() => setDialog({ type: "item", item: root })}>{text("edit")}</button><button onClick={() => setDialog({ type: "item", parent: root })}>{text("addSubproject")}</button>{!children.length && <button onClick={() => setDialog({ type: "months", item: root })}>{text("month")}</button>}<button className="danger-text" onClick={() => { action.clear(); setDialog({ type: "delete", item: root }); }}>{text("delete")}</button></> : admin && <button className="text-button" onClick={() => setDialog({ type: "item", item: root, correction: true })}>{text("adminCorrection")}</button>}</div></div>{children.map(child => <div className={`budget-row child ${dropId === child.id ? "drop-target" : ""}`} key={child.id} onDragOver={event => { if (dragged) {
        event.preventDefault();
        event.stopPropagation();
        setDropId(child.id);
    } }} onDrop={event => { event.preventDefault(); event.stopPropagation(); if (dragged)
        void move(dragged, root.id, child.id); }}><span className="item-name">{editable && <span className="drag-handle" draggable tabIndex={0} aria-label={text("dragValue", { v0: child.name })} title={text("dragToReorderOrUseTheMoveSelectorOn")} onDragStart={event => { event.dataTransfer.setData("text/plain", child.id); event.dataTransfer.effectAllowed = "move"; setDragged(child); }} onDragEnd={() => { setDragged(null); setDropId(""); }}><GripVertical size={16}/></span>}<span>↳ {child.name}</span>{!child.active && <small>{text("inactive")}</small>}</span><span className="amount">{money(child.amount, budget.currency)}</span><span className="muted">{child.allocations.length ? text("valueMonths", { v0: child.allocations.length }) : text("notPlannedYet")}</span><div className="row-actions">{editable ? <><button onClick={() => setDialog({ type: "item", item: child, parent: root })}>{text("edit")}</button><button onClick={() => setDialog({ type: "months", item: child })}>{text("month")}</button><select aria-label={text("moveValueToAnotherGroup", { v0: child.name })} value={root.id} disabled={action.busy} onChange={event => void move(child, event.target.value)}>{roots.map(parent => <option key={parent.id} value={parent.id} disabled={parent.id !== root.id && parent.allocations.length > 0}>{parent.name}</option>)}</select><button className="danger-text" onClick={() => { action.clear(); setDialog({ type: "delete", item: child }); }}>{text("delete")}</button></> : admin && <button onClick={() => setDialog({ type: "item", item: child, parent: root, correction: true })}>{text("adminCorrection")}</button>}</div></div>)}</div>; })}</div> : <Empty title={text("noBudgetProjectsYet")}>{text("startWithDiningEverydayLifeOrSomethingYouWant")}</Empty>}</section><BudgetCharts budget={budget} editable={!!editable} onCreate={month => setDialog({ type: "item", month })} onMonths={(item, month) => setDialog({ type: "months", item, month })}/><div className="notice"><span>{text("budgetsAndActualTransactionsAreSeparateConfirmingABudget")}</span><button onClick={() => navigate("analysis")}>{text("viewExecutionAnalysis")}<ArrowRight size={15}/></button></div></>}{dialog?.type === "create" && <Modal title={text("createBudgetForValue", { v0: year })} onClose={() => setDialog(null)}><CreateBudget onSaved={saved}/></Modal>}{dialog?.type === "copy" && <Modal title={text("copyAnnualBudget")} onClose={() => setDialog(null)}><CopyBudget budgets={response.data!} source={budget} onSaved={value => { saved(); setYear(value); }}/></Modal>}{dialog?.type === "item" && budget && <ItemForm budget={budget} dialog={dialog} color={palette[roots.length % palette.length]} onClose={() => setDialog(null)} onSaved={saved}/>} {dialog?.type === "months" && budget && <MonthForm budget={budget} item={dialog.item} month={dialog.month} onClose={() => setDialog(null)} onSaved={saved}/>} {dialog?.type === "lock" && budget && <Modal title={text("confirmAndLockThisBudget")} onClose={() => setDialog(null)} busy={action.busy}><p>{text("allocationBeginsAfterConfirmationProjectsAmountsStructureAndMonthly")}</p><p className="muted">{text("everyProjectMustHaveAPositiveAmountMonthlyPlans")}</p><ErrorNotice error={action.error}/><div className="form-actions"><button disabled={action.busy} onClick={() => setDialog(null)}>{text("continuePlanning")}</button><button className="primary" disabled={action.busy} onClick={() => void action.run(async () => { await write(`${base}/${budget.id}/lock`, "POST", { version: budget.version }); saved(); })}><Check size={16}/>{text("confirmBudget")}</button></div></Modal>}{dialog?.type === "delete" && budget && <Modal title={text("deleteValue", { v0: dialog.item.name })} onClose={() => setDialog(null)} busy={action.busy}><p>{text("subprojectsAndMonthlyPlansWillAlsoBeRemovedAudit")}</p><ErrorNotice error={action.error}/><div className="form-actions"><button disabled={action.busy} onClick={() => setDialog(null)}>{text("keep")}</button><button className="danger" disabled={action.busy} onClick={() => void action.run(async () => { await write(`${base}/${budget.id}/items/${dialog.item.id}/delete`, "POST", { version: budget.version }); saved(); })}>{text("confirmDeletion")}</button></div></Modal>}</>;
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
function ItemForm({ budget, dialog, color, onClose, onSaved }: {
    budget: Budget;
    dialog: Extract<Dialog, {
        type: "item";
    }>;
    color: string;
    onClose: () => void;
    onSaved: () => void;
}) {
    const money = useMoney();
    const monthName = useMonthName();
    const text = useTranslations("budget");
    const { organization } = useWorkspace();
    const action = useAction();
    const item = dialog.item;
    const [mode, setMode] = useState("annual");
    const [amount, setAmount] = useState(item?.amount ?? "");
    const annual = mode === "monthly" ? decimal(units(amount) * 12n) : amount;
    const correction = dialog.correction;
    const title = correction ? text("administratorCorrection") : item ? text("editBudgetProject") : dialog.parent ? text("addSubprojectValue", { v0: dialog.parent.name }) : dialog.month ? text("addAProjectForMonthValue", { v0: monthName(dialog.month) }) : text("addTopLevelBudgetProject");
    return <Modal title={title} onClose={onClose} busy={action.busy}><form onSubmit={event => { event.preventDefault(); const values = new FormData(event.currentTarget); const inherited = values.get("inherit") === "on"; const allocations = mode === "monthly" ? Array.from({ length: 12 }, (_, index) => ({ month: index + 1, amount })) : dialog.month && annual ? [{ month: dialog.month, amount: annual }] : undefined; const payload = { version: budget.version, name: values.get("name"), amount: annual === "" ? null : annual, color: values.get("color") ?? dialog.parent?.color ?? item?.color ?? color, icon: item?.icon ?? "circle", description: values.get("description"), active: values.get("active") !== "off", ...(allocations ? { allocations } : {}), ...(correction ? { confirmed: true, reason: values.get("reason") } : {}) }; let path = `/organizations/${organization.id}/budgets/${budget.id}`; path += correction ? `/corrections/${item!.id}` : item ? `/items/${item.id}` : dialog.parent ? `/items/${dialog.parent.id}/children${inherited ? "?inherit_allocations=true" : ""}` : "/items"; void action.run(async () => { await write(path, item && !correction ? "PUT" : "POST", payload); onSaved(); }); }}><label>{text("projectName")}<input name="name" required maxLength={120} defaultValue={item?.name} autoFocus/></label>{!dialog.month && <div className="segmented"><button type="button" aria-pressed={mode === "annual"} onClick={() => setMode("annual")}>{text("annualTotal2")}</button><button type="button" aria-pressed={mode === "monthly"} onClick={() => setMode("monthly")}>{text("monthlyAmount12")}</button></div>}<label>{mode === "monthly" ? text("monthlyAmount") : text("annualTotal2")}<input type="number" min={0} step={budget.currency === "JPY" ? "1" : "0.01"} value={amount} onChange={event => setAmount(event.target.value)} placeholder={dialog.parent ? text("mayBeEmptyInADraft") : text("leaveEmptyToSumSubprojects")} required={mode === "monthly" || !!dialog.month || (!!correction && !!dialog.parent)}/></label>{mode === "monthly" && <div className="calculation-note">{text("annualAmountFromMonthly", {amount: money(annual, budget.currency)})}</div>}{dialog.month && <p className="calculation-note">{text("annualAmountInMonth", {month: monthName(dialog.month)})}</p>}{!dialog.parent && <label>{text("groupColor")}<input className="color-input" name="color" type="color" defaultValue={item?.color ?? color}/></label>}<label>{text("descriptionHelpsClassifyTransactions")}<textarea name="description" maxLength={4000} defaultValue={item?.description} rows={2}/></label>{item && <label>{text("availability")}<select name="active" defaultValue={item.active ? "on" : "off"}><option value="on">{text("active")}</option><option value="off">{text("inactiveHistoryRetained")}</option></select></label>}{!item && dialog.parent && dialog.parent.allocations.length > 0 && <label className="checkbox-label"><input name="inherit" type="checkbox" required/>{text("moveTheParentSExistingMonthlyPlansIntoThis")}</label>}{correction && <><div className="notice">{text("correctionsDoNotUnlockTheBudgetTheReasonAnd")}</div><label>{text("reasonForCorrection")}<textarea name="reason" required maxLength={1000} rows={2}/></label><label className="checkbox-label"><input type="checkbox" required/>{text("iConfirmThisIsANecessaryCorrection")}</label></>}<ErrorNotice error={action.error}/><div className="form-actions"><button type="button" disabled={action.busy} onClick={onClose}>{text("cancel")}</button><button className="primary" disabled={action.busy}>{action.busy ? text("saving") : correction ? text("confirmAuditedCorrection") : text("saveProject")}</button></div></form></Modal>;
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
    const [values, setValues] = useState<Record<number, string>>(() => Object.fromEntries(item.allocations.map(value => [value.month, value.amount])));
    const sum = Object.values(values).reduce((total, value) => total + units(value), 0n);
    const overflow = item.amount === null ? sum > 0n : sum > units(item.amount);
    const path = `/organizations/${organization.id}/budgets/${budget.id}/items/${item.id}`;
    const preset = (mode: string, month?: number) => void action.run(async () => { await write(`${path}/allocation-preset`, "POST", { version: budget.version, mode, ...(month ? { month } : {}) }); onSaved(); });
    return <Modal title={text("valueMonthlyPlan", { v0: item.name })} onClose={onClose} busy={action.busy}><div className="section-heading"><p>{text("budgetItemTotal", {amount: money(item.amount, budget.currency)})}</p><button disabled={action.busy || item.amount === null} onClick={() => preset("even")}>{text("spreadEvenlyAcrossAllMonths")}</button></div><form onSubmit={event => { event.preventDefault(); const allocations: Allocation[] = Object.entries(values).filter(([, value]) => value !== "").map(([key, value]) => ({ month: Number(key), amount: value })); void action.run(async () => { await write(`${path}/allocations`, "PUT", { version: budget.version, allocations }); onSaved(); }); }}><div className="month-inputs">{Array.from({ length: 12 }, (_, index) => index + 1).map(value => <label key={value} className={value === month ? "context-month" : ""}><span>{monthName(value, "short")}<button type="button" disabled={action.busy || item.amount === null} onClick={() => preset("all", value)}>{text("all")}</button></span><input aria-label={text("plannedAmountForMonthValue", { v0: monthName(value) })} type="number" min={0} step={budget.currency === "JPY" ? "1" : "0.01"} value={values[value] ?? ""} onChange={event => setValues(previous => ({ ...previous, [value]: event.target.value }))} placeholder={text("unplanned")} autoFocus={value === month} data-autofocus={value === month ? "true" : undefined}/></label>)}</div><div className={`calculation-note ${overflow ? "negative" : ""}`}>{text("scheduledAmount", {amount: money(decimal(sum), budget.currency)})} · {item.amount === null ? text("enterTheProjectAmountFirst") : text("unplannedValue", { v0: money(decimal(units(item.amount) - sum), budget.currency) })}</div><ErrorNotice error={action.error}/><div className="form-actions"><button type="button" disabled={action.busy} onClick={onClose}>{text("cancel")}</button><button className="primary" disabled={action.busy || overflow}>{text("saveMonthlyPlan")}</button></div></form></Modal>;
}
