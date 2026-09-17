"use client";

import { useEffect, useState } from "react";
import { BudgetCard } from "./budget-card";
import { icons } from "./icons";
import { api, type ApiOverview, type ApiTransaction } from "@/lib/api";
import type { BudgetItem } from "@/lib/types";

const currency = new Intl.NumberFormat("zh-CN", { style: "currency", currency: "CNY", maximumFractionDigits: 0 });

export function Dashboard({ onNavigate }: { onNavigate: (id: string) => void }) {
  const [month, setMonth] = useState(new Date().toLocaleDateString('sv-SE').slice(0,7));
  const [noticeOpen, setNoticeOpen] = useState(true);
  const [overview, setOverview] = useState<ApiOverview | null>(null);
  const [transactions, setTransactions] = useState<ApiTransaction[]>([]);
  useEffect(() => { api.overview(month).then(setOverview).catch(() => setOverview(null)); api.transactions().then(setTransactions).catch(() => setTransactions([])); }, [month]);
  const monthlyBudgets: BudgetItem[] = (overview?.monthly_budgets ?? []).map((item) => ({ id: item.id, name: item.name, budget: Number(item.budget), actual: Number(item.actual), color: item.color ?? "#d65a3a", status: item.status as BudgetItem["status"] }));
  const projectBudgets: BudgetItem[] = (overview?.projects ?? []).map((item) => ({ id: item.id, name: item.name, budget: Number(item.budget), actual: Number(item.actual), color: "#395f6b", status: item.status as BudgetItem["status"] }));
  const totals = monthlyBudgets.reduce((acc, item) => ({ budget: acc.budget + item.budget, actual: acc.actual + item.actual }), { budget: 0, actual: 0 });
  const totalSpending = Number(overview?.total_spending ?? totals.actual);
  const rate = totals.budget ? Math.round((totals.actual / totals.budget) * 100) : 0;
  const alerts = [...monthlyBudgets,...projectBudgets].filter(item=>item.status==='over');
  const warnings = [...monthlyBudgets,...projectBudgets].filter(item=>item.status==='warning');

  return (
    <main className="main">
      <header className="topbar">
        <div><p className="eyebrow">预算执行 · 家庭视角</p><h1>{month}，计划与实际。</h1></div>
        <div className="top-actions">
          <label className="month-select"><span>查看月份</span><input aria-label="查看月份" type="month" value={month} onChange={(event) => setMonth(event.target.value)} /></label>
          <button className="icon-button" aria-label="通知" onClick={()=>setNoticeOpen(!noticeOpen)} type="button"><icons.bell size={19} /></button>
          <button className="primary-button" onClick={() => onNavigate("consumption")} type="button"><icons.plus size={17} />记一笔</button>
        </div>
      </header>

      {noticeOpen && alerts.length>0 && <section className="notice"><div className="notice-mark">!</div><div><strong>{alerts.length} 项预算已超支</strong><p>{alerts.map(item=>`${item.name}：超出 ${currency.format(item.actual-item.budget)}`).join('；')}</p></div><button onClick={() => setNoticeOpen(false)} type="button">知道了</button></section>}

      <section className="hero-grid">
        <article className="spending-hero">
          <div><p className="eyebrow">本月实际消费</p><strong>{currency.format(totalSpending)}</strong><p className="muted">包含已确认的全部消费</p></div>
          <div className="dial" style={{ "--rate": `${rate * 3.6}deg` } as React.CSSProperties}><span><b>{rate}%</b><small>预算使用</small></span></div>
        </article>
        <article className="answer-card"><span>01</span><p>这个月花了多少？</p><strong>{currency.format(totalSpending)}</strong><small>共 {transactions.filter((item) => item.status === "confirmed").length} 笔已确认消费</small></article>
        <article className="answer-card alert"><span>02</span><p>哪里需要留意？</p><strong>{alerts.length} 项超支</strong><small>{warnings.length} 项接近预算线</small></article>
        <article className="answer-card"><span>03</span><p>有什么待处理？</p><strong>{overview?.pending_count ?? 0} 笔消费</strong><small>等待确认后计入预算</small></article>
      </section>

      <section className="section-block">
        <div className="section-title"><div><p className="eyebrow">MONTHLY RHYTHM</p><h2>每月预算</h2></div><button onClick={() => onNavigate("budget")} type="button">查看全部 <span>→</span></button></div>
        <div className="budget-grid">{monthlyBudgets.map((item) => <BudgetCard item={item} key={item.id} />)}</div>
      </section>

      <section className="lower-grid">
        <div className="section-block projects">
          <div className="section-title"><div><p className="eyebrow">ON THE HORIZON</p><h2>进行中的项目</h2></div><button onClick={() => onNavigate("budget")} type="button">管理项目 <span>→</span></button></div>
          <div className="project-list">{projectBudgets.map((item) => <BudgetCard item={item} key={item.id} project />)}</div>
        </div>
        <div className="section-block recent">
          <div className="section-title"><div><p className="eyebrow">RECENT</p><h2>最近消费</h2></div><button onClick={() => onNavigate("consumption")} type="button">消费明细 <span>→</span></button></div>
          <div className="transaction-list">{transactions.slice(0, 4).map((item) => <div className="transaction" key={item.id}><span className="transaction-icon" style={{ background: `${item.category.color}1a`, color: item.category.color }}>{item.merchant_name.slice(0, 1)}</span><div><b>{item.merchant_name}</b><small>{item.category.name}</small></div><div className="transaction-value"><b>-{currency.format(Number(item.amount))}</b><small>{item.transaction_at}</small></div></div>)}</div>
        </div>
      </section>
    </main>
  );
}
