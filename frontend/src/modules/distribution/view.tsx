"use client";
import {useLocale, useTranslations} from "next-intl";
import { useState } from "react";
import { ArrowRight, Check } from "lucide-react";
import { useWorkspace } from "@/shared/context";
import { useAction, useLoad } from "@/shared/hooks";
import { write } from "@/shared/api";
import {useMoney} from "@/i18n/money";
import { Empty, ErrorNotice, Loading, Pager, Modal } from "@/shared/ui";
import {ClassificationPanel, ClassificationModal, ExpenseTagBadge, type ClassificationDialog} from "./classification";
import type { Budget, ClassificationConfig, Distribution, Page } from "@/shared/types";
import {compareTagNames} from "./tag-order";
export function DistributionView() {
    const text = useTranslations("distribution");
    const locale = useLocale();
    const { organization, user, year, revision, refresh, navigate } = useWorkspace();
    const [detail, setDetail] = useState<Distribution | null>(null);
    const [autoResult, setAutoResult] = useState<{assigned: number; ambiguous: number; unmatched: number; read_only: number} | null>(null);
    const [stage, setStage] = useState<"queue" | "rules" | "routing">("queue");
    const [dialog, setDialog] = useState<ClassificationDialog | null>(null);
    const [tagFilter, setTagFilter] = useState("");
    const [state, setState] = useState("unclassified");
    const [offset, setOffset] = useState(0);
    const [pageSize, setPageSize] = useState(30);
    const [selected, setSelected] = useState<string[]>([]);
    const [batchTarget, setBatchTarget] = useState("");
    const action = useAction();
    const base = `/organizations/${organization.id}`;
    const records = useLoad<Page<Distribution>>(`${base}/distribution?year=${year}&offset=${offset}&limit=${pageSize}${state ? `&state=${state}` : ""}${tagFilter ? `&tag_id=${encodeURIComponent(tagFilter)}` : ""}`, revision);
    const budgets = useLoad<Budget[]>(`${base}/budgets`, revision);
    const configResponse = useLoad<ClassificationConfig>(`${base}/distribution/classification`, revision);
    const compareNames = compareTagNames(locale);
    const config = {...configResponse, data: configResponse.data ? {...configResponse.data, tags: [...configResponse.data.tags].sort((left, right) => compareNames(left.name, right.name) || left.id.localeCompare(right.id))} : undefined};
    const budget = budgets.data?.find(value => value.year === year);
    const locked = budget?.status === "locked";
    const leaves = budget?.items.filter(item => item.active) ?? [];
    const label = (id: string) => { const item = budget?.items.find(value => value.id === id); return item ? item.name : text("projectUnavailable"); };
    const canEdit = (row: Distribution) => organization.role === "admin" || row.consumption.created_by === user.id || organization.consumption_access === "edit";
    function payload(row: Distribution, target: string) {
        return { consumption_id: row.consumption.id, version: row.consumption.version, state: target === "unclassified" ? "unclassified" : target === "outside" ? "outside" : "project", ...(target !== "unclassified" ? { budget_id: budget?.id, budget_version: budget?.version } : {}), ...(target !== "unclassified" && target !== "outside" ? { item_id: target } : {}) };
    }
    function complete() { setSelected([]); setBatchTarget(""); setDialog(null); refresh(); }
    const editableRows = records.data?.items.filter(canEdit) ?? [];
    const uniqueRows = editableRows.filter(row => row.state === "unclassified" && row.candidates.length === 1);

    const stageNavigation = <div className="segmented distribution-stages" aria-label={text("workflowStage")}>{(["queue", "rules", "routing"] as const).map(value => <button key={value} aria-pressed={stage === value} onClick={() => setStage(value)}>{text(value === "queue" ? "tagAndAllocate" : value === "rules" ? "merchantRules" : "budgetTagRouting")}</button>)}</div>;

    return <><div className="section-intro"><p>GIVE EACH EXPENSE A PLACE</p><h2>{text("giveEveryTransactionAPlace")}</h2><span>{text("tagFirstWorkflow")}</span></div><ErrorNotice error={records.error || budgets.error || config.error || action.error}/>{config.data ? <ClassificationPanel stage={stage} config={config.data} budget={budget} open={setDialog} navigation={stageNavigation}/> : stageNavigation}{!budgets.loading && !budgets.error && !locked && <div className="notice"><span>{budget ? text("thisBudgetIsStillADraftTransactionsRemainUnclassified") : text("thereIsNoBudgetForThisYearTransactionsAre")}</span><button onClick={() => navigate("budget")}>{text("goToBudget")}<ArrowRight size={14}/></button></div>}{stage === "queue" && <><div className="distribution-page-actions"><button className="primary" disabled={action.busy || !locked || budgets.loading || config.loading} onClick={() => void action.run(async () => {setAutoResult(null); const result = await write<{assigned: number; ambiguous: number; unmatched: number; read_only: number}>(`${base}/distribution/auto?year=${year}`, "POST"); setAutoResult(result); complete();})}>{text(action.busy ? "autoDistributing" : "autoDistribute")}</button><span className="muted">{text("autoDistributeHelp")}</span></div>{autoResult && <p className="notice" role="status">{text("autoDistributeResult", autoResult)}</p>}</>}{stage === "queue" && <section className="panel"><div className="section-heading"><div><h3>{text("allocationQueue")}</h3><p>{records.data ? text("queueCount", {count: records.data.total, year}) : "—"}</p></div><div className="distribution-queue-filters"><select aria-label={text("filterByTag")} value={tagFilter} onChange={event => {setTagFilter(event.target.value);setOffset(0);setSelected([]);}}><option value="">{text("allTags")}</option><option value="__untagged__">{text("untagged")}</option>{config.data?.tags.map(tag => <option key={tag.id} value={tag.id}>{tag.name}</option>)}</select><select aria-label={text("filterByAllocationStatus")} value={state} onChange={event => { setState(event.target.value); setOffset(0); setSelected([]); }}><option value="unclassified">{text("unclassified")}</option><option value="project">{text("allocatedToBudget")}</option><option value="outside">{text("outsideBudget")}</option><option value="">{text("allConfirmedTransactions")}</option></select></div></div>{records.data?.items.length && !records.loading ? <div className="distribution-page-actions"><button disabled={action.busy || !editableRows.length} onClick={() => setSelected(selected.length === editableRows.length ? [] : editableRows.map(row => row.consumption.id))}>{text(selected.length === editableRows.length ? "clearPageSelection" : "selectEditablePage")}</button>{locked && <button disabled={action.busy || !uniqueRows.length} onClick={() => void action.run(async () => {await write(`${base}/distribution/batch`, "POST", {assignments: uniqueRows.map(row => payload(row, row.candidates[0].item_id))}); complete();})}>{text("confirmUniquePage", {count: uniqueRows.length})}</button>}</div> : null}{selected.length > 0 && <div className="batch-bar"><b>{text("selectedCount", {count: selected.length})}</b><button disabled={action.busy || !config.data} onClick={() => setDialog({type: "labels", rows: records.data?.items.filter(row => selected.includes(row.consumption.id)) ?? []})}>{text("labelSelected")}</button><select aria-label={text("bulkAllocationTarget")} value={batchTarget} onChange={event => setBatchTarget(event.target.value)}><option value="">{text("chooseASharedTarget")}</option><option value="unclassified">{text("moveBackToUnclassified")}</option>{locked && <><option value="outside">{text("outsideBudget")}</option>{leaves.map(item => <option key={item.id} value={item.id}>{label(item.id)}</option>)}</>}</select><button className="primary" disabled={!batchTarget || action.busy} onClick={() => void action.run(async () => { const rows = records.data?.items.filter(row => selected.includes(row.consumption.id)) ?? []; await write(`${base}/distribution/batch`, "POST", { assignments: rows.map(row => payload(row, batchTarget)) }); complete(); })}>{text("confirmSelected")}</button></div>}{records.loading || budgets.loading || config.loading ? <Loading /> : records.error || budgets.error || config.error ? <button onClick={refresh}>{text("reload")}</button> : records.data?.items.length ? <><div className="distribution-list">{records.data.items.map(row => <DistributionRow key={`${row.consumption.id}:${row.consumption.version}:${row.candidates.map(item => item.item_id).join(",")}`} row={row} onDetail={() => setDetail(row)} label={label} canEdit={canEdit(row)} selected={selected.includes(row.consumption.id)} select={() => setSelected(values => values.includes(row.consumption.id) ? values.filter(id => id !== row.consumption.id) : [...values, row.consumption.id])} targets={locked ? leaves.filter(() => row.consumption.currency === budget?.currency).map(item => ({ value: item.id, label: label(item.id) })) : []} locked={locked} busy={action.busy} onTags={() => setDialog({type: "labels", rows: [row]})} onRule={organization.role === "admin" ? () => setDialog({type: "rule", merchant: row.consumption.merchant}) : undefined} onAssign={target => void action.run(async () => { await write(`${base}/distribution`, "PUT", payload(row, target)); complete(); })}/>)}</div><Pager pageSize={pageSize} onPageSizeChange={setPageSize} offset={offset} count={records.data.items.length} total={records.data.total} onChange={value => { setOffset(value); setSelected([]); }}/></> : <Empty title={text("thisQueueIsEmpty")}>{text("changeTheFilterToSeeOtherRecordsOrAdd")}</Empty>}</section>}<p className="footnote">{text("candidateHelp")}</p>{detail && <ConsumptionDetail row={detail} target={detail.state === "project" ? label(detail.item_id!) : text(detail.state === "outside" ? "outsideBudget" : "awaitingAllocation")} close={() => setDetail(null)}/>} {dialog && config.data && <ClassificationModal key={JSON.stringify(dialog)} dialog={dialog} config={config.data} budget={budget} close={() => setDialog(null)} saved={removedTagId => {if (removedTagId && removedTagId === tagFilter) {setTagFilter("");setOffset(0);} complete();}}/>}</>;
}
function DistributionRow({ row, label, canEdit, selected, select, targets, locked, busy, onTags, onRule, onAssign, onDetail }: {
    row: Distribution;
    onDetail: () => void;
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
    onTags: () => void;
    onRule?: () => void;
    onAssign: (value: string) => void;
}) {
    const money = useMoney();
    const text = useTranslations("distribution");
    const [target, setTarget] = useState(row.item_id ?? (row.state === "unclassified" && row.candidates.length === 1 ? row.candidates[0].item_id : row.candidates.length > 1 && row.state === "unclassified" ? "" : row.state));
    return <article className="distribution-row"><input type="checkbox" aria-label={text("selectValue", { v0: row.consumption.merchant || text("expense") })} disabled={!canEdit || busy} checked={selected} onChange={select}/><div><button type="button" className="text-button consumption-detail-trigger" onClick={onDetail} aria-label={text("viewDetails")}><b>{row.consumption.merchant || row.consumption.description || text("noDescription")}</b></button><small>{row.consumption.occurred_on}{row.consumption.occurred_time ? ` ${row.consumption.occurred_time}` : ""} · {row.state === "project" ? label(row.item_id!) : row.state === "outside" ? text("outsideBudget") : text("awaitingAllocation")}</small><div className="expense-row-tags">{row.tags.map(tag => <ExpenseTagBadge key={tag.id} tag={tag}/>)}{!row.tags.length && <small className="muted">{text("untagged")}</small>}{canEdit && <button className="text-button" disabled={busy} onClick={onTags}>{text("setTags")}</button>}{row.tag_source !== "none" && <small>{text(row.tag_source === "rule" ? "ruleTagged" : "manualTagged")}</small>}</div>{row.candidates.length > 0 && <small className={row.candidates.length > 1 ? "review-issue" : "muted"}>{text(row.candidates.length > 1 ? "ambiguousCandidates" : "singleCandidate", {count: row.candidates.length})}</small>}{onRule && row.consumption.merchant && <button className="text-button expense-rule-shortcut" disabled={busy} onClick={onRule}>{text("createRuleForMerchant")}</button>}</div><strong className="amount">{row.consumption.kind === "refund" ? "−" : ""}{money(row.consumption.net_amount ?? row.consumption.amount, row.consumption.currency)}</strong><select aria-label={text("chooseBudgetTarget")} value={target} disabled={!canEdit || busy} onChange={event => setTarget(event.target.value)}><option value="" disabled>{text("chooseCandidate")}</option><option value="unclassified">{text("unclassified")}</option>{locked && <option value="outside">{text("outsideBudget")}</option>}{row.candidates.length > 0 && <optgroup label={text("recommendedTargets")}>{targets.filter(item => row.candidates.some(value => value.item_id === item.value)).map(item => <option key={item.value} value={item.value}>{item.label}</option>)}</optgroup>}<optgroup label={text("otherTargets")}>{targets.filter(item => !row.candidates.some(value => value.item_id === item.value)).map(item => <option key={item.value} value={item.value}>{item.label}</option>)}</optgroup></select><button className="small-button" disabled={!canEdit || busy || !target || target === (row.item_id ?? row.state)} onClick={() => onAssign(target)}><Check size={15}/>{text("confirm")}</button></article>;
}

function ConsumptionDetail({row, target, close}: {row: Distribution; target: string; close: () => void}) {
    const text = useTranslations("consumptionDetail");
    const consumption = useTranslations("consumption");
    const distribution = useTranslations("distribution");
    const money = useMoney();
    const item = row.consumption;
    return <Modal title={text("title")} onClose={close}><dl className="consumption-detail-fields">
      <div><dt>{consumption("actualTransactionDate")}</dt><dd><time dateTime={item.occurred_time ? item.occurred_on + "T" + item.occurred_time : item.occurred_on}>{item.occurred_on}{item.occurred_time ? " " + item.occurred_time : ""}</time>{!item.occurred_time && <small className="muted">{text("timeUnavailable")}</small>}</dd></div>
      <div><dt>{text("accountingDate")}</dt><dd>{item.accounting_on}</dd></div>
      <div><dt>{text("merchant")}</dt><dd>{item.merchant || "—"}</dd></div>
      <div><dt>{text("description")}</dt><dd>{item.description || "—"}</dd></div>
      <div><dt>{consumption("amount")}</dt><dd>{money(item.amount, item.currency)}</dd></div>
      <div><dt>{text("netAmount")}</dt><dd>{money(item.net_amount ?? item.amount, item.currency)}</dd></div>
      <div><dt>{text("refundedAmount")}</dt><dd>{money(item.refunded_amount ?? "0", item.currency)}</dd></div>
      <div><dt>{consumption("type")}</dt><dd>{consumption(item.kind === "refund" ? "refund" : "expense")}</dd></div>
      <div><dt>{text("source")}</dt><dd>{consumption(item.source === "mail" ? "email" : "manual")}</dd></div>
      <div><dt>{text("allocation")}</dt><dd>{target}</dd></div>
      <div><dt>{distribution("setTags")}</dt><dd>{row.tags.length ? row.tags.map(tag => <ExpenseTagBadge key={tag.id} tag={tag}/>) : distribution("untagged")}</dd></div>
    </dl></Modal>;
}
