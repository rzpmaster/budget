"use client";
import { useState } from "react";
import { ArrowRight, Check } from "lucide-react";
import { useWorkspace } from "@/shared/context";
import { useAction, useLoad } from "@/shared/hooks";
import { write } from "@/shared/api";
import { money } from "@/shared/money";
import { Empty, ErrorNotice, Loading, Pager } from "@/shared/ui";
import type { Budget, Distribution, Page } from "@/shared/types";

export function DistributionView() {
  const {organization, user, year, revision, refresh, navigate} = useWorkspace();
  const [state, setState] = useState("unclassified");
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<string[]>([]);
  const [batchTarget, setBatchTarget] = useState("");
  const action = useAction();
  const base = `/organizations/${organization.id}`;
  const records = useLoad<Page<Distribution>>(`${base}/distribution?year=${year}&offset=${offset}&limit=30${state ? `&state=${state}` : ""}`, revision);
  const budgets = useLoad<Budget[]>(`${base}/budgets`, revision);
  const budget = budgets.data?.find(value => value.year === year);
  const locked = budget?.status === "locked";
  const leaves = budget?.items.filter(item => item.active && !budget.items.some(child => child.parent_id === item.id) && (!item.parent_id || budget.items.find(parent => parent.id === item.parent_id)?.active)) ?? [];
  const label = (id: string) => { const item = budget?.items.find(value => value.id === id); const parent = budget?.items.find(value => value.id === item?.parent_id); return item ? `${parent ? `${parent.name} / ` : ""}${item.name}` : "项目已不可用"; };
  const canEdit = (row: Distribution) => organization.role === "admin" || row.consumption.created_by === user.id || organization.consumption_access === "edit";
  function payload(row: Distribution, target: string) {
    return {consumption_id: row.consumption.id, version: row.consumption.version, state: target === "unclassified" ? "unclassified" : target === "outside" ? "outside" : "project", ...(target !== "unclassified" ? {budget_id: budget?.id, budget_version: budget?.version} : {}), ...(target !== "unclassified" && target !== "outside" ? {item_id: target} : {})};
  }
  function complete() { setSelected([]); setBatchTarget(""); refresh(); }
  return <><div className="section-intro"><p>GIVE EACH EXPENSE A PLACE</p><h2>发生的每一笔，找到归处。</h2><span>分发只调整预算归属，不改变消费总额。当前支持手工分发。</span></div><ErrorNotice error={records.error || budgets.error || action.error}/>{!budgets.loading && !budgets.error && !locked && <div className="notice"><span>{budget ? "这份预算尚未定档，消费先保留为未归类。" : "这一年还没有预算，消费记录仍正常保存。"}</span><button onClick={() => navigate("budget")}>前往预算编制 <ArrowRight size={14}/></button></div>}<section className="panel"><div className="section-heading"><div><h3>消费分发队列</h3><p>{records.data?.total ?? "—"} 笔已确认记录 · {year}</p></div><select aria-label="分发状态筛选" value={state} onChange={event => { setState(event.target.value); setOffset(0); setSelected([]); }}><option value="unclassified">未归类</option><option value="project">已归入预算</option><option value="outside">预算外支出</option><option value="">全部已确认消费</option></select></div>{selected.length > 0 && <div className="batch-bar"><b>已选 {selected.length} 笔</b><select aria-label="批量分发目标" value={batchTarget} onChange={event => setBatchTarget(event.target.value)}><option value="">选择共同归属</option><option value="unclassified">撤回为未归类</option>{locked && <><option value="outside">预算外支出</option>{leaves.map(item => <option key={item.id} value={item.id}>{label(item.id)}</option>)}</>}</select><button className="primary" disabled={!batchTarget || action.busy} onClick={() => void action.run(async () => { const rows = records.data?.items.filter(row => selected.includes(row.consumption.id)) ?? []; await write(`${base}/distribution/batch`, "POST", {assignments: rows.map(row => payload(row, batchTarget))}); complete(); })}>批量确认</button></div>}{records.loading || budgets.loading ? <Loading/> : records.error || budgets.error ? <button onClick={refresh}>重新读取</button> : records.data?.items.length ? <><div className="distribution-list">{records.data.items.map(row => <DistributionRow key={`${row.consumption.id}:${row.consumption.version}`} row={row} label={label} canEdit={canEdit(row)} selected={selected.includes(row.consumption.id)} select={() => setSelected(values => values.includes(row.consumption.id) ? values.filter(id => id !== row.consumption.id) : [...values, row.consumption.id])} targets={locked ? leaves.filter(() => row.consumption.currency === budget?.currency).map(item => ({value: item.id, label: label(item.id)})) : []} locked={locked} busy={action.busy} onAssign={target => void action.run(async () => { await write(`${base}/distribution`, "PUT", payload(row, target)); complete(); })}/>)}</div><Pager offset={offset} count={records.data.items.length} total={records.data.total} onChange={value => { setOffset(value); setSelected([]); }}/></> : <Empty title="这个队列已经清空">可以切换筛选查看其他记录，或先记一笔消费。</Empty>}</section><p className="footnote">规则与 AI 自动归类仍在开发中。信息不明确时保留未归类，不强行猜测。</p></>;
}
function DistributionRow({row, label, canEdit, selected, select, targets, locked, busy, onAssign}: {row: Distribution; label: (id: string) => string; canEdit: boolean; selected: boolean; select: () => void; targets: {value: string; label: string}[]; locked: boolean; busy: boolean; onAssign: (value: string) => void}) {
  const [target, setTarget] = useState(row.item_id ?? row.state);
  return <article className="distribution-row"><input type="checkbox" aria-label={`选择${row.consumption.merchant || "消费"}`} disabled={!canEdit || busy} checked={selected} onChange={select}/><div><b>{row.consumption.merchant || row.consumption.description || "未填写用途"}</b><small>{row.consumption.occurred_on} · {row.state === "project" ? label(row.item_id!) : row.state === "outside" ? "预算外支出" : "等待分发"}</small></div><strong className="amount">{row.consumption.kind === "refund" ? "−" : ""}{money(row.consumption.amount, row.consumption.currency)}</strong><select aria-label="选择预算归属" value={target} disabled={!canEdit || busy} onChange={event => setTarget(event.target.value)}><option value="unclassified">未归类</option>{locked && <option value="outside">预算外支出</option>}{targets.map(item => <option key={item.value} value={item.value}>{item.label}</option>)}</select><button className="small-button" disabled={!canEdit || busy || target === (row.item_id ?? row.state)} onClick={() => onAssign(target)}><Check size={15}/>确认</button></article>;
}
