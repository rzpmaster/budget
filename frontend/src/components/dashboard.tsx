"use client";

import { useEffect, useState } from "react";
import { api, type ApiPlanOverview, type ApiTransaction } from "@/lib/api";
import { BudgetCard } from "./budget-card";
import type { BudgetItem } from "@/lib/types";
import { planColor } from "./plan-colors";

const money = new Intl.NumberFormat("zh-CN", { style: "currency", currency: "CNY", maximumFractionDigits: 0 });

export function Dashboard({ year, onNavigate }: { year: number; onNavigate: (id: string) => void }) {
  const queryMonth = `${year}-${String(new Date().getMonth()+1).padStart(2,"0")}`;
  const [overview, setOverview] = useState<ApiPlanOverview | null>(null);
  const [transactions, setTransactions] = useState<ApiTransaction[]>([]);
  const [missing, setMissing] = useState(false);
  useEffect(() => { let active=true; api.planOverview(queryMonth).then(value=>{if(active){setOverview(value);setMissing(false);}}).catch(()=>{if(active){setOverview(null);setMissing(true);}}); api.transactions().then(value=>{if(active)setTransactions(value.filter(item=>item.transaction_at.startsWith(String(year))));}).catch(()=>{if(active)setTransactions([]);}); return()=>{active=false;}; }, [queryMonth,year]);
  const items: BudgetItem[] = (overview?.items??[]).map((item,index)=>({id:item.id,name:item.name,budget:Number(item.total_amount),actual:Number(item.actual),color:planColor(index),status:item.status as BudgetItem["status"],meta:`年度实际 ${money.format(Number(item.actual))}`}));
  const alerts=items.filter(item=>item.status==="over");
  const warnings=items.filter(item=>item.status==="warning");
  const planned=Number(overview?.total_planned??0), actual=Number(overview?.total_actual??0);
  const rate=planned?Math.round(actual/planned*100):0;
  return <main className="main">
    {missing&&<section className="notice"><div className="notice-mark">!</div><div><strong>该年度尚未创建 Plan</strong><p>消费仍可记录，创建 Plan 后再归入计划项。</p></div><button onClick={()=>onNavigate("budget")}>去创建</button></section>}
    {overview&&<><section className="hero-grid"><article className="spending-hero"><div><p className="eyebrow">年度累计实际</p><strong>{money.format(actual)}</strong><p className="muted">项目总额 {money.format(planned)} · 剩余 {money.format(planned-actual)}</p></div><div className="dial" style={{"--rate":`${Math.min(rate,100)*3.6}deg`} as React.CSSProperties}><span><b>{rate}%</b><small>项目使用率</small></span></div></article><article className="answer-card"><span>01</span><p>哪些项目准确超支？</p><strong>{alerts.length} 项</strong><small>{warnings.length} 项接近项目总额</small></article><article className="answer-card"><span>02</span><p>全年执行如何？</p><strong>{rate}%</strong><small>按年度计划与累计消费计算</small></article><article className="answer-card"><span>03</span><p>有什么待处理？</p><strong>{overview.pending_count+overview.unassigned_count} 笔</strong><small>{overview.unassigned_count} 笔尚未纳入计划</small></article></section><section className="section-block"><div className="section-title"><div><p className="eyebrow">PROJECT TRUTH</p><h2>按项目准确核算</h2></div><button onClick={()=>onNavigate("budget")}>管理计划 →</button></div><div className="budget-grid">{items.map(item=><BudgetCard key={item.id} item={item} project/>)}</div></section></>}
    <section className="section-block"><div className="section-title"><div><p className="eyebrow">RECENT</p><h2>最近消费</h2></div><button onClick={()=>onNavigate("consumption")}>消费明细 →</button></div><div className="transaction-list">{transactions.slice(0,5).map(item=><div className="transaction" key={item.id}><span className="transaction-icon">{item.merchant_name[0]}</span><div><b>{item.merchant_name}</b><small>{item.transaction_at}</small></div><div className="transaction-value"><b>-{money.format(Number(item.amount))}</b><small>{item.plan_item_id?"已纳入 Plan":"未纳入 Plan"}</small></div></div>)}</div></section>
  </main>;
}
