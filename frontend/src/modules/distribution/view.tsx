"use client";
import {useTranslations} from "next-intl";
import { useState } from "react";
import { ArrowRight, Check } from "lucide-react";
import { useWorkspace } from "@/shared/context";
import { useAction, useLoad } from "@/shared/hooks";
import { write } from "@/shared/api";
import {useMoney} from "@/i18n/money";
import { Empty, ErrorNotice, Loading, Pager } from "@/shared/ui";
import type { Budget, Distribution, Page } from "@/shared/types";
export function DistributionView() {
    const text = useTranslations("distribution");
    const { organization, user, year, revision, refresh, navigate } = useWorkspace();
    const [state, setState] = useState("unclassified");
    const [offset, setOffset] = useState(0);
    const [pageSize, setPageSize] = useState(30);
    const [selected, setSelected] = useState<string[]>([]);
    const [batchTarget, setBatchTarget] = useState("");
    const action = useAction();
    const base = `/organizations/${organization.id}`;
    const records = useLoad<Page<Distribution>>(`${base}/distribution?year=${year}&offset=${offset}&limit=${pageSize}${state ? `&state=${state}` : ""}`, revision);
    const budgets = useLoad<Budget[]>(`${base}/budgets`, revision);
    const budget = budgets.data?.find(value => value.year === year);
    const locked = budget?.status === "locked";
    const leaves = budget?.items.filter(item => item.active && !budget.items.some(child => child.parent_id === item.id) && (!item.parent_id || budget.items.find(parent => parent.id === item.parent_id)?.active)) ?? [];
    const label = (id: string) => { const item = budget?.items.find(value => value.id === id); const parent = budget?.items.find(value => value.id === item?.parent_id); return item ? `${parent ? `${parent.name} / ` : ""}${item.name}` : text("projectUnavailable"); };
    const canEdit = (row: Distribution) => organization.role === "admin" || row.consumption.created_by === user.id || organization.consumption_access === "edit";
    function payload(row: Distribution, target: string) {
        return { consumption_id: row.consumption.id, version: row.consumption.version, state: target === "unclassified" ? "unclassified" : target === "outside" ? "outside" : "project", ...(target !== "unclassified" ? { budget_id: budget?.id, budget_version: budget?.version } : {}), ...(target !== "unclassified" && target !== "outside" ? { item_id: target } : {}) };
    }
    function complete() { setSelected([]); setBatchTarget(""); refresh(); }
    return <><div className="section-intro"><p>GIVE EACH EXPENSE A PLACE</p><h2>{text("giveEveryTransactionAPlace")}</h2><span>{text("allocationChangesTheBudgetLinkNotTransactionTotalsManual")}</span></div><ErrorNotice error={records.error || budgets.error || action.error}/>{!budgets.loading && !budgets.error && !locked && <div className="notice"><span>{budget ? text("thisBudgetIsStillADraftTransactionsRemainUnclassified") : text("thereIsNoBudgetForThisYearTransactionsAre")}</span><button onClick={() => navigate("budget")}>{text("goToBudget")}<ArrowRight size={14}/></button></div>}<section className="panel"><div className="section-heading"><div><h3>{text("allocationQueue")}</h3><p>{records.data ? text("queueCount", {count: records.data.total, year}) : "—"}</p></div><select aria-label={text("filterByAllocationStatus")} value={state} onChange={event => { setState(event.target.value); setOffset(0); setSelected([]); }}><option value="unclassified">{text("unclassified")}</option><option value="project">{text("allocatedToBudget")}</option><option value="outside">{text("outsideBudget")}</option><option value="">{text("allConfirmedTransactions")}</option></select></div>{selected.length > 0 && <div className="batch-bar"><b>{text("selectedCount", {count: selected.length})}</b><select aria-label={text("bulkAllocationTarget")} value={batchTarget} onChange={event => setBatchTarget(event.target.value)}><option value="">{text("chooseASharedTarget")}</option><option value="unclassified">{text("moveBackToUnclassified")}</option>{locked && <><option value="outside">{text("outsideBudget")}</option>{leaves.map(item => <option key={item.id} value={item.id}>{label(item.id)}</option>)}</>}</select><button className="primary" disabled={!batchTarget || action.busy} onClick={() => void action.run(async () => { const rows = records.data?.items.filter(row => selected.includes(row.consumption.id)) ?? []; await write(`${base}/distribution/batch`, "POST", { assignments: rows.map(row => payload(row, batchTarget)) }); complete(); })}>{text("confirmSelected")}</button></div>}{records.loading || budgets.loading ? <Loading /> : records.error || budgets.error ? <button onClick={refresh}>{text("reload")}</button> : records.data?.items.length ? <><div className="distribution-list">{records.data.items.map(row => <DistributionRow key={`${row.consumption.id}:${row.consumption.version}`} row={row} label={label} canEdit={canEdit(row)} selected={selected.includes(row.consumption.id)} select={() => setSelected(values => values.includes(row.consumption.id) ? values.filter(id => id !== row.consumption.id) : [...values, row.consumption.id])} targets={locked ? leaves.filter(() => row.consumption.currency === budget?.currency).map(item => ({ value: item.id, label: label(item.id) })) : []} locked={locked} busy={action.busy} onAssign={target => void action.run(async () => { await write(`${base}/distribution`, "PUT", payload(row, target)); complete(); })}/>)}</div><Pager pageSize={pageSize} onPageSizeChange={setPageSize} offset={offset} count={records.data.items.length} total={records.data.total} onChange={value => { setOffset(value); setSelected([]); }}/></> : <Empty title={text("thisQueueIsEmpty")}>{text("changeTheFilterToSeeOtherRecordsOrAdd")}</Empty>}</section><p className="footnote">{text("rulesAndAIClassificationAreStillInDevelopmentUnclear")}</p></>;
}
function DistributionRow({ row, label, canEdit, selected, select, targets, locked, busy, onAssign }: {
    row: Distribution;
    label: (id: string) => string;
    canEdit: boolean;
    selected: boolean;
    select: () => void;
    targets: {
        value: string;
        label: string;
    }[];
    locked: boolean;
    busy: boolean;
    onAssign: (value: string) => void;
}) {
    const money = useMoney();
    const text = useTranslations("distribution");
    const [target, setTarget] = useState(row.item_id ?? row.state);
    return <article className="distribution-row"><input type="checkbox" aria-label={text("selectValue", { v0: row.consumption.merchant || text("expense") })} disabled={!canEdit || busy} checked={selected} onChange={select}/><div><b>{row.consumption.merchant || row.consumption.description || text("noDescription")}</b><small>{row.consumption.occurred_on} · {row.state === "project" ? label(row.item_id!) : row.state === "outside" ? text("outsideBudget") : text("awaitingAllocation")}</small></div><strong className="amount">{row.consumption.kind === "refund" ? "−" : ""}{money(row.consumption.net_amount ?? row.consumption.amount, row.consumption.currency)}</strong><select aria-label={text("chooseBudgetTarget")} value={target} disabled={!canEdit || busy} onChange={event => setTarget(event.target.value)}><option value="unclassified">{text("unclassified")}</option>{locked && <option value="outside">{text("outsideBudget")}</option>}{targets.map(item => <option key={item.value} value={item.value}>{item.label}</option>)}</select><button className="small-button" disabled={!canEdit || busy || target === (row.item_id ?? row.state)} onClick={() => onAssign(target)}><Check size={15}/>{text("confirm")}</button></article>;
}
