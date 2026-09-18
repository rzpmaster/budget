"use client";

import { useEffect, useState } from "react";
import { api, type ApiPlanOverview, type ApiTransaction } from "@/lib/api";
import { BudgetCard } from "./budget-card";
import { icons } from "./icons";
import type { BudgetItem } from "@/lib/types";

const money = new Intl.NumberFormat("zh-CN", { style: "currency", currency: "CNY", maximumFractionDigits: 0 });

export function Dashboard({ onNavigate }: { onNavigate: (id: string) => void }) {
  const [month, setMonth] = useState(new Date().toLocaleDateString("sv-SE").slice(0, 7));
  const [overview, setOverview] = useState<ApiPlanOverview | null>(null);
  const [transactions, setTransactions] = useState<ApiTransaction[]>([]);
  const [missing, setMissing] = useState(false);
  useEffect(() => { let active=true; api.planOverview(month).then(value=>{if(active){setOverview(value);setMissing(false);}}).catch(()=>{if(active){setOverview(null);setMissing(true);}}); api.transactions().then(value=>{if(active)setTransactions(value);}).catch(()=>{if(active)setTransactions([]);}); return()=>{active=false;}; }, [month]);
  const items: BudgetItem[] = (overview?.items??[]).map(item=>({id:item.id,name:item.name,budget:Number(item.total_amount),actual:Number(item.actual),color:item.color,status:item.status as BudgetItem["status"],meta:item.monthly_planned===null?`本月未安排 · 实际 ${money.format(Number(item.monthly_actual))}`:`本月 ${item.monthly_hint}`}));
  const alerts=items.filter(item=>item.status==="over");
  const warnings=items.filter(item=>item.status==="warning");
  const planned=Number(overview?.total_planned??0), actual=Number(overview?.total_actual??0);
  const rate=planned?Math.round(actual/planned*100):0;
  return <main className="main">
    <header className="topbar"><div><p className="eyebrow">ANNUAL EXECUTION</p><h1>{month.slice(0,4)} 年 Plan 执行看板</h1></div><div className="top-actions"><label className="month-select"><span>查看月份</span><input type="month" value={month} onChange={e=>setMonth(e.target.value)}/></label><button className="primary-button" onClick={()=>onNavigate("consumption")}><icons.plus size={17}/>记一笔</button></div></header>
    {missing&&<section className="notice"><div className="notice-mark">!</div><div><strong>该年度尚未创建 Plan</strong><p>消费仍可记录，创建 Plan 后再归入计划项。</p></div><button onClick={()=>onNavigate("budget")}>去创建</button></section>}
    {overview&&<><section className="hero-grid"><article className="spending-hero"><div><p className="eyebrow">年度累计实际</p><strong>{money.format(actual)}</strong><p className="muted">项目总额 {money.format(planned)} · 剩余 {money.format(planned-actual)}</p></div><div className="dial" style={{"--rate":`${Math.min(rate,100)*3.6}deg`} as React.CSSProperties}><span><b>{rate}%</b><small>项目使用率</small></span></div></article><article className="answer-card"><span>01</span><p>哪些项目准确超支？</p><strong>{alerts.length} 项</strong><small>{warnings.length} 项接近项目总额</small></article><article className="answer-card"><span>02</span><p>本月怎么看？</p><strong>仅作提示</strong><small>消费时间可能提前或延后</small></article><article className="answer-card"><span>03</span><p>有什么待处理？</p><strong>{overview.pending_count+overview.unassigned_count} 笔</strong><small>{overview.unassigned_count} 笔尚未纳入 Plan</small></article></section><section className="section-block"><div className="section-title"><div><p className="eyebrow">PROJECT TRUTH</p><h2>按项目准确核算</h2></div><button onClick={()=>onNavigate("budget")}>管理 Plan →</button></div><div className="budget-grid">{items.map(item=><BudgetCard key={item.id} item={item} project/>)}</div></section></>}
    <section className="section-block"><div className="section-title"><div><p className="eyebrow">RECENT</p><h2>最近消费</h2></div><button onClick={()=>onNavigate("consumption")}>消费明细 →</button></div><div className="transaction-list">{transactions.slice(0,5).map(item=><div className="transaction" key={item.id}><span className="transaction-icon">{item.merchant_name[0]}</span><div><b>{item.merchant_name}</b><small>{item.transaction_at}</small></div><div className="transaction-value"><b>-{money.format(Number(item.amount))}</b><small>{item.plan_item_id?"已纳入 Plan":"未纳入 Plan"}</small></div></div>)}</div></section>
  </main>;
}
