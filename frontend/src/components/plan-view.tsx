"use client";

import { useEffect, useMemo, useState } from "react";
import { api, type ApiPlan } from "@/lib/api";
import { ConfirmDialog } from "./confirm-dialog";
import { icons } from "./icons";
import { PlanCharts } from "./plan-charts";

const money = new Intl.NumberFormat("zh-CN", { style: "currency", currency: "CNY", maximumFractionDigits: 0 });

export function PlanView({ onNavigate }: { onNavigate: (id: string) => void }) {
  const now = new Date();
  const [plans, setPlans] = useState<ApiPlan[]>([]);
  const [year, setYear] = useState(now.getFullYear());
  const [open, setOpen] = useState<"plan" | "item" | "child" | "edit" | "months" | "">("");
  const [name, setName] = useState("");
  const [amount, setAmount] = useState("");
  const [parentId, setParentId] = useState("");
  const [selectedItem, setSelectedItem] = useState("");
  const [months, setMonths] = useState<Record<number, string>>({});
  const [budgetMode, setBudgetMode] = useState<"total" | "monthly">("total");
  const [initialBudgetMode, setInitialBudgetMode] = useState<"total" | "monthly">("total");
  const [presetMonth, setPresetMonth] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [deleteTarget, setDeleteTarget] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [draggedChild, setDraggedChild] = useState<{ id: string; parentId: string } | null>(null);
  const [dropTarget, setDropTarget] = useState("");
  const plan = plans.find((value) => value.year === year);
  const roots = useMemo(() => plan?.items.filter((item) => !item.parent_id) ?? [], [plan]);
  const leaves = useMemo(() => plan?.items.filter((item) => !plan.items.some((child) => child.parent_id === item.id)) ?? [], [plan]);
  const effectiveTotal = (item: ApiPlan["items"][number]) => { const children=plan?.items.filter(child=>child.parent_id===item.id)??[]; return Number(item.total_amount)>0?Number(item.total_amount):children.reduce((sum,child)=>sum+Number(child.total_amount),0); };
  const allocationTotal = Object.values(months).reduce((sum, value) => sum + (Number(value) || 0), 0);
  const allocationOverflow = open === "months" && amount !== "" && allocationTotal > Number(amount);
  const allocationList = () => Object.entries(months)
    .filter(([, value]) => value !== "")
    .map(([month, value]) => ({ month: Number(month), amount: value }));
  const annualAmount = budgetMode === "monthly" ? String((Number(amount) || 0) * 12) : amount || "0";
  const monthlyAllocations = () => budgetMode === "monthly"
    ? Array.from({ length: 12 }, (_, index) => ({ month: index + 1, amount }))
    : [];

  async function load() { try { setPlans(await api.plans()); } catch (e) { setError(e instanceof Error ? e.message : "读取 Plan 失败"); } }
  useEffect(() => { let active=true; api.plans().then(values=>{if(active)setPlans(values);}).catch(e=>{if(active)setError(e instanceof Error?e.message:"读取 Plan 失败");}); return()=>{active=false;}; }, []);
  useEffect(() => {
    if (!draggedChild) return;
    let speed = 0;
    let frame: number | null = null;
    const stop = () => { speed = 0; if (frame !== null) cancelAnimationFrame(frame); frame = null; };
    const tick = () => {
      if (speed === 0) { frame = null; return; }
      window.scrollBy(0, speed);
      frame = requestAnimationFrame(tick);
    };
    const handleDragOver = (event: DragEvent) => {
      const edge = Math.min(140, Math.max(80, window.innerHeight * .16));
      const distanceFromTop = event.clientY;
      const distanceFromBottom = window.innerHeight - event.clientY;
      const nextSpeed = distanceFromTop < edge
        ? -Math.ceil(4 + (edge - distanceFromTop) / edge * 16)
        : distanceFromBottom < edge
          ? Math.ceil(4 + (edge - distanceFromBottom) / edge * 16)
          : 0;
      speed = nextSpeed;
      if (speed === 0) stop();
      else if (frame === null) frame = requestAnimationFrame(tick);
    };
    window.addEventListener("dragover", handleDragOver);
    window.addEventListener("drop", stop);
    window.addEventListener("dragend", stop);
    return () => {
      window.removeEventListener("dragover", handleDragOver);
      window.removeEventListener("drop", stop);
      window.removeEventListener("dragend", stop);
      stop();
    };
  }, [draggedChild]);
  async function save(event: React.FormEvent) {
    event.preventDefault(); setError("");
    try {
      if (open === "plan") await api.createPlan(year, name || `${year} 年家庭 Plan`);
      if (open === "item" && plan) await api.createPlanItem(plan.id, { name, total_amount: annualAmount, parent_id: null, allocations: presetMonth ? [{ month: presetMonth, amount: annualAmount }] : monthlyAllocations() });
      if (open === "child" && plan && parentId) await api.createPlanItem(plan.id, { name, total_amount: annualAmount, parent_id: parentId, allocations: monthlyAllocations() });
      if (open === "edit" && plan && selectedItem) { const current=plan.items.find(item=>item.id===selectedItem); if(current) await api.updatePlanItem(current.id,{name,total_amount:annualAmount,parent_id:parentId||null,category_id:current.category_id,color:current.color,icon:current.icon,description:current.description,sort_order:current.sort_order,version:current.version,...(budgetMode==="monthly"?{allocations:monthlyAllocations()}:initialBudgetMode==="monthly"?{allocations:[]}: {})}); }
      if (open === "months" && selectedItem) await api.setAllocations(selectedItem, allocationList());
      setOpen(""); setName(""); setAmount(""); setParentId(""); setMonths({}); setBudgetMode("total"); setPresetMonth(null); await load();
    } catch (e) { setError(e instanceof Error ? e.message : "保存失败"); }
  }
  function editMonths(id:string, contextMonth: number | null = null) { const item=plan?.items.find(value=>value.id===id); setSelectedItem(id); setAmount(item?.total_amount??""); setMonths(Object.fromEntries((item?.allocations??[]).map(value=>[value.month,value.amount]))); setPresetMonth(contextMonth); setOpen("months"); }
  function distributeAcrossAllMonths() {
    const totalInCents = Math.round(Number(amount || 0) * 100);
    const baseInCents = Math.floor(totalInCents / 12);
    const remainder = totalInCents - baseInCents * 12;
    setMonths(Object.fromEntries(Array.from({ length: 12 }, (_, index) => [
      index + 1,
      ((baseInCents + (index < remainder ? 1 : 0)) / 100).toFixed(2),
    ])));
  }
  function allocateAllToMonth(month: number) {
    setMonths({ [month]: Number(amount || 0).toFixed(2) });
  }
  function editItem(id:string) { const item=plan?.items.find(value=>value.id===id); if(!item)return; const recurring=item.allocations.length===12&&item.allocations.every(value=>Number(value.amount)===Number(item.allocations[0]?.amount))&&item.allocations.reduce((sum,value)=>sum+Number(value.amount),0)===Number(item.total_amount); const mode=recurring?"monthly":"total"; setSelectedItem(id); setName(item.name); setAmount(recurring?item.allocations[0].amount:!item.parent_id&&Number(item.total_amount)===0?"":item.total_amount); setParentId(item.parent_id??""); setBudgetMode(mode); setInitialBudgetMode(mode); setPresetMonth(null); setOpen("edit"); }
  function addChild(id:string) { setSelectedItem(""); setParentId(id); setName(""); setAmount(""); setBudgetMode("total"); setPresetMonth(null); setOpen("child"); }
  function addItem() { setName(""); setAmount(""); setParentId(""); setBudgetMode("total"); setPresetMonth(null); setOpen("item"); }
  function addItemAtMonth(month: number) { setName(""); setAmount(""); setParentId(""); setBudgetMode("total"); setPresetMonth(month); setOpen("item"); }
  function removeItem(id:string) { setDeleteTarget(id); }
  async function confirmRemove() { const item=plan?.items.find(value=>value.id===deleteTarget); if(!item)return; setDeleting(true); try{await api.deletePlanItem(item.id,item.version);setDeleteTarget("");await load();}catch(e){setError(e instanceof Error?e.message:"删除失败");setDeleteTarget("");}finally{setDeleting(false);} }
  async function reorderChild(targetParentId: string, targetId: string | null) {
    if (!plan || !draggedChild || draggedChild.id === targetId) return;
    const sourceParentId = draggedChild.parentId;
    const sourceChildren = plan.items.filter(item => item.parent_id === sourceParentId).sort((a, b) => a.sort_order - b.sort_order);
    const moved = sourceChildren.find(item => item.id === draggedChild.id);
    if (!moved) return;
    const nextSource = sourceChildren.filter(item => item.id !== moved.id);
    const nextTarget = sourceParentId === targetParentId
      ? nextSource
      : plan.items.filter(item => item.parent_id === targetParentId).sort((a, b) => a.sort_order - b.sort_order);
    const targetIndex = targetId ? nextTarget.findIndex(item => item.id === targetId) : nextTarget.length;
    nextTarget.splice(targetIndex < 0 ? nextTarget.length : targetIndex, 0, moved);
    const groups = sourceParentId === targetParentId
      ? [{ parent_id: targetParentId, item_ids: nextTarget.map(item => item.id) }]
      : [
          { parent_id: sourceParentId, item_ids: nextSource.map(item => item.id) },
          { parent_id: targetParentId, item_ids: nextTarget.map(item => item.id) },
        ];
    const placements = new Map<string, { parentId: string; sortOrder: number }>();
    groups.forEach(group => group.item_ids.forEach((id, index) => placements.set(id, { parentId: group.parent_id, sortOrder: index })));
    setPlans(values => values.map(value => value.id === plan.id ? {
      ...value,
      items: value.items.map(item => placements.has(item.id) ? { ...item, parent_id: placements.get(item.id)!.parentId, sort_order: placements.get(item.id)!.sortOrder } : item),
    } : value));
    setDraggedChild(null); setDropTarget("");
    try { await api.reorderPlanItems(plan.id, groups); await load(); }
    catch (e) { setError(e instanceof Error ? e.message : "调整子项顺序失败"); await load(); }
  }

  return <main className="main inner-view">
    <header className="topbar"><div><p className="eyebrow">ANNUAL PLAN</p><h1>{year}，把钱安排给重要的事。</h1></div><div className="top-actions"><input aria-label="Plan 年份" type="number" min="2000" max="2200" value={year} onChange={e=>setYear(Number(e.target.value))}/>{!plan&&<button className="primary-button" onClick={()=>setOpen("plan")}><icons.plus size={17}/>创建年度 Plan</button>}</div></header>
    {error&&<section className="notice"><div className="notice-mark">!</div><strong>{error}</strong></section>}
    {!plan?<section className="section-block"><h2>这一年还没有 Plan</h2><p className="muted">先创建年度 Plan，再设置项目总额；月份安排可以稍后再填，也可以完全不填。</p></section>:<>
      <section className="summary-strip"><div><small>项目总额</small><strong>{money.format(roots.reduce((sum,item)=>sum+effectiveTotal(item),0))}</strong></div><div><small>一级项目</small><strong>{roots.length} 项</strong></div><div><small>未分配月份</small><strong>{money.format(leaves.reduce((sum,item)=>sum+Number(item.total_amount)-item.allocations.reduce((a,v)=>a+Number(v.amount),0),0))}</strong></div></section>
      <PlanCharts plan={plan} roots={roots} onCreateAtMonth={addItemAtMonth} onEditAtMonth={editMonths} onEditUnallocated={editMonths} />
      <section className="section-block"><div className="section-title"><div><p className="eyebrow">PROJECT TOTALS</p><h2>计划项与项目总额</h2></div><div className="table-head-actions"><button className="execution-link" onClick={()=>onNavigate("execution")}>查看执行看板 →</button><button className="primary-button" onClick={addItem}><icons.plus size={16}/>新增计划项</button></div></div>
        <div className="plan-table">
          <div className="plan-row plan-head"><b>计划项</b><b>项目总额</b><b>拆分/月份</b><b>操作</b></div>
          {roots.map(root=>{
            const children=plan.items.filter(item=>item.parent_id===root.id).sort((a,b)=>a.sort_order-b.sort_order);
            const childTotal=children.reduce((s,i)=>s+Number(i.total_amount),0);
            const derived=Number(root.total_amount)===0;
            const groupTarget=`group:${root.id}`;
            return <div key={root.id} className="plan-group">
              <div className={`plan-row plan-parent-row ${dropTarget===groupTarget?"is-drop-target":""}`} onDragOver={event=>{if(draggedChild){event.preventDefault();event.dataTransfer.dropEffect="move";setDropTarget(groupTarget);}}} onDragLeave={()=>setDropTarget(value=>value===groupTarget?"":value)} onDrop={event=>{event.preventDefault();void reorderChild(root.id,null);}}>
                <b>{root.name}</b>
                <b>{money.format(effectiveTotal(root))}{derived&&children.length>0?<small> · 子项汇总</small>:""}</b>
                <span>{children.length?(derived?`由 ${children.length} 个子项汇总`:`子项 ${money.format(childTotal)} · 待分配 ${money.format(Number(root.total_amount)-childTotal)}`):derived?"总额待子项汇总":"尚未拆分子项"}</span>
                <span className="row-actions"><button onClick={()=>editItem(root.id)}>修改</button><button onClick={()=>addChild(root.id)}>新增子项</button>{children.length===0&&<button onClick={()=>editMonths(root.id)}>安排月份</button>}<button className="danger-action" onClick={()=>removeItem(root.id)}>删除</button></span>
              </div>
              {children.map(item=><div className={`plan-row child-row ${draggedChild?.id===item.id?"is-dragging":""} ${dropTarget===item.id?"is-drop-target":""}`} key={item.id} onDragOver={event=>{if(draggedChild){event.preventDefault();event.dataTransfer.dropEffect="move";setDropTarget(item.id);}}} onDragLeave={()=>setDropTarget(value=>value===item.id?"":value)} onDrop={event=>{event.preventDefault();void reorderChild(root.id,item.id);}}>
                <span className="child-name"><span className="drag-handle" draggable aria-label={`拖动排序：${item.name}`} title="拖动调整子项顺序" onDragStart={event=>{event.dataTransfer.effectAllowed="move";event.dataTransfer.setData("text/plain",item.id);setDraggedChild({id:item.id,parentId:root.id});}} onDragEnd={()=>{setDraggedChild(null);setDropTarget("");}}><icons.grip size={14}/></span><span>↳ {item.name}</span></span>
                <b>{money.format(Number(item.total_amount))}</b>
                <span>{item.allocations.length?`${item.allocations.length} 个月 / ${money.format(item.allocations.reduce((s,v)=>s+Number(v.amount),0))}`:"未设置月份"}</span>
                <span className="row-actions"><button onClick={()=>editItem(item.id)}>修改</button><button onClick={()=>editMonths(item.id)}>安排月份</button><button className="danger-action" onClick={()=>removeItem(item.id)}>删除</button></span>
              </div>)}
            </div>;
          })}
        </div>
      </section></>}
    {open&&<div className="modal-backdrop"><form className={`modal ${open==="months"?"plan-modal-wide":""}`} onSubmit={save}>
      <h2>{open==="plan"?"创建年度 Plan":open==="item"?(presetMonth?`为 ${presetMonth} 月新增计划项`:"新增一级项目"):open==="child"?`在“${plan?.items.find(item=>item.id===parentId)?.name??"项目"}”下新增子项`:open==="edit"?"修改计划项":presetMonth?`安排月份 · 从 ${presetMonth} 月进入`:"安排月份（可选）"}</h2>
      {open!=="months"&&<label>名称<input required value={name} onChange={e=>setName(e.target.value)}/></label>}
      {(open==="item"||open==="child"||open==="edit")&&!presetMonth&&<div className="budget-mode" role="group" aria-label="预算金额类型">
        <button type="button" className={budgetMode==="total"?"active":""} onClick={()=>setBudgetMode("total")}>年度总额</button>
        <button type="button" className={budgetMode==="monthly"?"active":""} onClick={()=>setBudgetMode("monthly")}>每月金额</button>
      </div>}
      {(open==="item"||open==="child"||open==="edit")&&<label>
        {budgetMode==="monthly"?"每月预算":"年度预算总额"}
        <input required={open==="child"||Boolean(parentId)||budgetMode==="monthly"||Boolean(presetMonth)} type="number" min="0" step="0.01" placeholder={presetMonth?`将全部安排到 ${presetMonth} 月`:budgetMode==="monthly"?"例如 2,000":"请输入全年预算"} value={amount} onChange={e=>setAmount(e.target.value)}/>
      </label>}
      {open==="item"&&presetMonth&&<div className="month-context-note"><b>{presetMonth} 月上下文已保留</b><span>保存后，项目预算将全部安排到 {presetMonth} 月。</span></div>}
      {(open==="item"||open==="child"||open==="edit")&&budgetMode==="monthly"&&<div className="annual-preview"><span>年度预算</span><b>{money.format((Number(amount)||0)*12)}</b><small>{amount||"0"} × 12 个月</small></div>}
      {open==="months"&&<><div className="month-tools"><div><b>按月安排</b><small>项目总额 {money.format(Number(amount||0))}{presetMonth?` · 当前定位 ${presetMonth} 月`:""}</small></div><button type="button" onClick={distributeAcrossAllMonths}>平均分配到所有月</button></div><div className="month-grid">{Array.from({length:12},(_,i)=>i+1).map(month=><label className={presetMonth===month?"context-month":""} key={month}>{month} 月{presetMonth===month&&<small>当前月份</small>}<div className="month-input-row"><input autoFocus={presetMonth===month} type="number" min="0" step="0.01" value={months[month]??""} onChange={e=>setMonths(values=>({...values,[month]:e.target.value}))}/><button type="button" onClick={()=>allocateAllToMonth(month)} aria-label={`全部预算放到 ${month} 月`}>全部</button></div></label>)}</div><div className={`allocation-summary ${allocationOverflow?"allocation-overflow":""}`}><span>月份预算合计</span><b>{money.format(allocationTotal)}</b><small>不能超过项目总额 {money.format(Number(plan?.items.find(item=>item.id===selectedItem)?.total_amount??0))}</small></div></>}
      <div className="modal-actions"><button type="button" onClick={()=>{setOpen("");setBudgetMode("total");setPresetMonth(null);}}>取消</button><button className="primary-button" disabled={allocationOverflow}>保存</button></div>
    </form></div>}
    <ConfirmDialog open={Boolean(deleteTarget)} title={`删除“${plan?.items.find(item=>item.id===deleteTarget)?.name??"计划项"}”？`} description={(()=>{const count=plan?.items.filter(item=>item.parent_id===deleteTarget).length??0;return count?`这个一级项目下还有 ${count} 个子项。确认后，项目、子项及其月份安排将一起删除，且无法撤销。`:`确认后，这个计划项及其月份安排将被删除，且无法撤销。`;})()} busy={deleting} onCancel={()=>setDeleteTarget("")} onConfirm={confirmRemove}/>
  </main>;
}
