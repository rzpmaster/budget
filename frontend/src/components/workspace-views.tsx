"use client";

import { useEffect, useState } from "react";
import { BudgetCard } from "./budget-card";
import { ConfirmDialog } from "./confirm-dialog";
import { icons } from "./icons";
import { api, type ApiCategory, type ApiTransaction, type ApiOverview, type ApiPlanItem } from "@/lib/api";
import type { BudgetItem } from "@/lib/types";

const currency = new Intl.NumberFormat("zh-CN", { style: "currency", currency: "CNY", minimumFractionDigits: 2, maximumFractionDigits: 2 });

export function BudgetView({ onNavigate }: { onNavigate: (id: string) => void }) {
  const [tab, setTab] = useState<"monthly" | "project">("monthly");
  const [showHint, setShowHint] = useState(false);
  const [overview, setOverview] = useState<ApiOverview | null>(null);
  const [categories, setCategories] = useState<ApiCategory[]>([]);
  const [name, setName] = useState('');
  const [amount, setAmount] = useState('');
  const [category, setCategory] = useState('');
  const [month, setMonth] = useState(new Date().toLocaleDateString('sv-SE').slice(0,7));
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [adjustId, setAdjustId] = useState('');
  const [reason, setReason] = useState('');
  const [projectRecords, setProjectRecords] = useState<{id:string;name:string;amount:string;version:number}[]>([]);
  useEffect(() => { let active = true; Promise.all([api.overview(month), api.categories()]).then(([data, cats]) => {if(active){setOverview(data);setCategories(cats);}}).catch(() => {if(active)setError('预算读取失败，请检查后端连接');});return () => {active=false;}; }, [month]);
  const convert = (items: ApiOverview['projects']): BudgetItem[] => items.map(item => ({id:item.id,name:item.name,budget:Number(item.budget),actual:Number(item.actual),color:item.color ?? '#395f6b',status:item.status as BudgetItem['status']}));
  const monthlyBudgets = convert(overview?.monthly_budgets ?? []);
  const projectBudgets = convert(overview?.projects ?? []);
  async function saveBudget(event: React.FormEvent) {
    event.preventDefault();setSaving(true);setError('');
    try { if(tab==='project') await api.createProject(name.trim(),amount); else await api.createMonthly(category,amount,month);setOverview(await api.overview(month));setShowHint(false);setName('');setAmount(''); }
    catch(e){setError(e instanceof Error ? e.message : '保存失败');}finally{setSaving(false);}
  }
  async function openAdjust() {try {setProjectRecords(await api.projects());setAdjustId('choose');setAmount('');}catch{setError('读取项目失败');}}
  async function adjust(event:React.FormEvent) {event.preventDefault();const item=projectRecords.find(p=>p.id===adjustId);if(!item)return;setSaving(true);try{await api.adjustProject(item.id,amount,reason,item.version);setOverview(await api.overview(month));setAdjustId('');setReason('');}catch(e){setError(e instanceof Error?e.message:'调整失败');}finally{setSaving(false);}}
  return (
    <main className="main inner-view">
      <header className="topbar"><div><p className="eyebrow">BUDGET PLANNING</p><h1>先计划，再安心生活。</h1></div><button className="primary-button" type="button" onClick={() => setShowHint(true)}><icons.plus size={17}/>新建预算</button></header>
      {error && <p role="alert">{error}</p>}
      <label>预算月份 <input type="month" value={month} onChange={e=>setMonth(e.target.value)} required /></label>
      {tab==='project'&&<button type="button" onClick={openAdjust}>调整项目预算</button>}
      {adjustId&&<div className="modal-backdrop"><form className="modal" role="dialog" aria-modal="true" aria-label="调整项目预算" onSubmit={adjust}><h2>调整项目预算</h2><label>项目<select required value={adjustId==='choose'?'':adjustId} onChange={e=>setAdjustId(e.target.value)}><option value="">选择项目</option>{projectRecords.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select></label><label>新预算金额<input required type="number" min="0" step="0.01" value={amount} onChange={e=>setAmount(e.target.value)}/></label><label>调整原因<input required value={reason} onChange={e=>setReason(e.target.value)}/></label>{error&&<p role="alert">{error}</p>}<div className="modal-actions"><button type="button" disabled={saving} onClick={()=>setAdjustId('')}>取消</button><button className="primary-button" disabled={saving}>保存调整</button></div></form></div>}
      {showHint && <div className="modal-backdrop"><form className="modal" role="dialog" aria-modal="true" aria-label="新建预算" onSubmit={saveBudget}><h2>新建{tab==='project'?'项目':'月度'}预算</h2>{tab==='project'?<label>项目名称<input required value={name} onChange={e=>setName(e.target.value)}/></label>:<label>消费分类<select required value={category} onChange={e=>setCategory(e.target.value)}><option value="">请选择分类</option>{categories.map(c=><option key={c.id} value={c.id}>{c.name}</option>)}</select></label>}<label>预算金额<input required min="0" step="0.01" type="number" value={amount} onChange={e=>setAmount(e.target.value)}/></label>{error&&<p role="alert">{error}</p>}<div className="modal-actions"><button type="button" disabled={saving} onClick={()=>setShowHint(false)}>取消</button><button className="primary-button" disabled={saving}>{saving?'保存中…':'保存预算'}</button></div></form></div>}
      <div className="view-tabs" role="tablist"><button className={tab === "monthly" ? "active" : ""} onClick={() => setTab("monthly")} type="button">每月预算</button><button className={tab === "project" ? "active" : ""} onClick={() => setTab("project")} type="button">项目预算</button></div>
      <section className="section-block">
        <div className="section-title"><div><p className="eyebrow">{tab === "monthly" ? "RECURRING" : "ONE-OFF & CROSS-MONTH"}</p><h2>{tab === "monthly" ? `${month} 分类预算` : "预算项目"}</h2></div><button type="button" onClick={() => onNavigate("execution")}>查看执行情况 <span>→</span></button></div>
        <div className={tab === "monthly" ? "budget-grid" : "project-list"}>{(tab === "monthly" ? monthlyBudgets : projectBudgets).map((item) => <BudgetCard item={item} project={tab === "project"} key={item.id}/>)}</div>
      </section>
    </main>
  );
}

export function ConsumptionView() {
  const [transactions, setTransactions] = useState<ApiTransaction[]>([]);
  const [categories, setCategories] = useState<ApiCategory[]>([]);
  const [open, setOpen] = useState(false);
  const [merchant, setMerchant] = useState("");
  const [amount, setAmount] = useState("");
  const [categoryId, setCategoryId] = useState("");
  const [planItems, setPlanItems] = useState<ApiPlanItem[]>([]);
  const [planItemId, setPlanItemId] = useState("");
  const [error, setError] = useState("");
  const [editing, setEditing] = useState<ApiTransaction | null>(null);
  const [saving, setSaving] = useState(false);
  const [query, setQuery] = useState('');
  const [date, setDate] = useState(new Date().toLocaleDateString('sv-SE'));
  const [deleteTarget, setDeleteTarget] = useState<ApiTransaction | null>(null);
  const [deleting, setDeleting] = useState(false);

  useEffect(() => {
    Promise.all([api.transactions(), api.categories(), api.plans()])
      .then(([items, values, plans]) => { setTransactions(items); setCategories(values); setPlanItems(plans.flatMap(plan=>plan.items).filter(item=>!plans.flatMap(plan=>plan.items).some(child=>child.parent_id===item.id))); setCategoryId(values.find((item) => item.name === "未分类")?.id ?? values[0]?.id ?? ""); })
      .catch(() => setError("暂时无法连接后端，请稍后刷新。"));
  }, []);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!merchant.trim() || Number(amount) <= 0 || !categoryId) return;
    setSaving(true);
    try {
      const item = editing ? await api.updateTransaction({...editing,merchant_name:merchant.trim(),amount,category_id:categoryId,plan_item_id:planItemId||null,transaction_at:date}) : await api.createTransaction({ merchant_name: merchant.trim(), amount, category_id: categoryId, plan_item_id:planItemId||null, transaction_at: date });
      setTransactions((items) => [item, ...items.filter(row=>row.id!==item.id)]); setMerchant(""); setAmount(""); setEditing(null); setOpen(false); setError("");
    } catch(e) { setError(e instanceof Error ? e.message : '保存失败'); }finally{setSaving(false);}
  }

  function edit(item: ApiTransaction) {setEditing(item);setMerchant(item.merchant_name);setAmount(item.amount);setCategoryId(item.category_id);setPlanItemId(item.plan_item_id??"");setDate(item.transaction_at);setOpen(true);}
  function remove(item: ApiTransaction) {setDeleteTarget(item);}
  async function confirmRemove() {if(!deleteTarget)return;setDeleting(true);try{await api.deleteTransaction(deleteTarget.id,deleteTarget.version);setTransactions(items=>items.filter(row=>row.id!==deleteTarget.id));setDeleteTarget(null);}catch(e){setError(e instanceof Error?e.message:'删除失败');setDeleteTarget(null);}finally{setDeleting(false);}}

  return <main className="main inner-view"><header className="topbar"><div><p className="eyebrow">CONSUMPTION</p><h1>每一笔，都有来处与去处。</h1></div><button className="primary-button" type="button" onClick={() => setOpen(true)}><icons.plus size={17}/>记一笔</button></header>
    {error && <section className="notice"><div className="notice-mark">!</div><div><strong>{error}</strong></div><button onClick={() => setError("")} type="button">关闭</button></section>}
    <section className="summary-strip"><div><small>本月已确认净消费</small><strong>{currency.format(transactions.filter(item => item.status === 'confirmed' && item.currency === 'CNY' && item.transaction_at.startsWith(new Date().toLocaleDateString('sv-SE').slice(0,7)) && ['expense','refund','fee','interest'].includes(item.transaction_type)).reduce((sum, item) => sum + Math.round(Number(item.amount) * 100) * (item.transaction_type === 'refund' ? -1 : 1), 0) / 100)}</strong></div><div><small>待确认账单</small><strong>{transactions.filter((item) => item.status === "pending").length} 笔</strong></div><div><small>未分类</small><strong>{transactions.filter((item) => item.category.name === "未分类").length} 笔</strong></div></section>
    <section className="section-block"><div className="section-title"><h2>消费明细</h2><input aria-label="搜索消费" placeholder="搜索商户或分类" value={query} onChange={e=>setQuery(e.target.value)}/></div><div className="ledger">{transactions.filter(item=>`${item.merchant_name} ${item.category.name}`.includes(query)).map((item) => <div className="ledger-row" key={item.id}><span className="transaction-icon" style={{background:`${item.category.color}1a`,color:item.category.color}}>{item.merchant_name[0]}</span><div><b>{item.merchant_name}</b><small>{item.transaction_at} · {item.category.name}</small><button type="button" onClick={()=>edit(item)}>编辑</button> <button type="button" onClick={()=>remove(item)}>删除</button></div><span className="ledger-category">{item.category.name}</span><b>{currency.format(Number(item.amount))}</b></div>)}</div></section>
    {open && <div className="modal-backdrop"><form className="modal" role="dialog" aria-modal="true" aria-label="消费表单" onSubmit={save}><h2>{editing?'编辑消费':'记一笔消费'}</h2><label>商户或说明<input required value={merchant} onChange={(e) => setMerchant(e.target.value)}/></label><label>日期<input required type="date" value={date} onChange={e=>setDate(e.target.value)}/></label><label>金额<input required type="number" min="0.01" step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)}/></label><label>稳定分类<select value={categoryId} onChange={(e) => setCategoryId(e.target.value)}>{categories.map((item) => <option value={item.id} key={item.id}>{item.name}</option>)}</select></label><label>Plan 计划项（可选）<select value={planItemId} onChange={e=>setPlanItemId(e.target.value)}><option value="">未纳入 Plan</option>{planItems.map(item=><option key={item.id} value={item.id}>{item.name}</option>)}</select></label>{error&&<p role="alert">{error}</p>}<div className="modal-actions"><button disabled={saving} type="button" onClick={() => {setOpen(false);setEditing(null);setMerchant('');setAmount('');setPlanItemId('');}}>取消</button><button disabled={saving} className="primary-button" type="submit">{saving?'保存中…':'保存消费'}</button></div></form></div>}
    <ConfirmDialog open={Boolean(deleteTarget)} eyebrow="移至已删除记录" title={`删除“${deleteTarget?.merchant_name??"这笔消费"}”？`} description="删除后它将不再参与 Plan 核算，但审计记录会保留，管理员之后仍可恢复。" confirmLabel="确认移除" busy={deleting} onCancel={()=>setDeleteTarget(null)} onConfirm={confirmRemove}/>
  </main>;
}
