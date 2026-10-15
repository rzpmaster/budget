"use client";
import { useEffect, useRef } from "react";
import { AlertTriangle, Calendar, CheckCircle2, CircleAlert, CircleDashed, Clock, Pencil, X } from "lucide-react";
import type { Signal } from "./types";

export function ErrorNotice({error}: {error?: string}) { return error ? <div className="notice error" role="alert"><CircleAlert size={17}/><span>{error}</span></div> : null; }
export function Loading() { return <div className="loading" role="status"><span className="loader"/>正在读取账本…</div>; }
export function Empty({title, children}: {title: string; children?: React.ReactNode}) { return <div className="empty"><CircleDashed size={32}/><h3>{title}</h3>{children && <p>{children}</p>}</div>; }
export function Modal({title, children, onClose, busy = false}: {title: string; children: React.ReactNode; onClose: () => void; busy?: boolean}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { const dialog = ref.current!; const previous = document.activeElement as HTMLElement | null; dialog.showModal(); dialog.querySelector<HTMLElement>('[data-autofocus="true"]')?.focus(); return () => { dialog.close(); previous?.focus(); }; }, []);
  return <dialog ref={ref} className="modal" aria-label={title} onCancel={event => { event.preventDefault(); if (!busy) onClose(); }} onClick={event => { if (event.target === event.currentTarget && !busy) onClose(); }}><header className="modal-title"><div><span className="eyebrow">YOUR LEDGER</span><h2>{title}</h2></div><button className="icon-button" aria-label="关闭" disabled={busy} onClick={onClose}><X size={20}/></button></header>{children}</dialog>;
}
export function Status({signal}: {signal: Signal}) {
  const Icon = signal.code === "over" ? CircleAlert : signal.code === "warning" ? AlertTriangle : signal.code === "draft" ? Pencil : signal.code === "idle" ? CircleDashed : signal.code === "above" || signal.code === "near" ? Clock : signal.code === "unplanned" ? Calendar : CheckCircle2;
  return <span className={`status ${signal.code}`}><Icon size={14}/>{signal.label}</span>;
}
export function Pager({offset, count, total, onChange}: {offset: number; count: number; total?: number; onChange: (offset: number) => void}) {
  return <div className="pager"><small>{total === undefined ? `第 ${offset + 1}—${offset + count} 条` : `共 ${total} 条`}</small><button disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - 30))}>上一页</button><button disabled={total === undefined ? count < 30 : offset + count >= total} onClick={() => onChange(offset + 30)}>下一页</button></div>;
}
