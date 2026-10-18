"use client";
import {useTranslations} from "next-intl";
import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Calendar, CheckCircle2, CircleAlert, CircleDashed, Clock, Pencil, X } from "lucide-react";
import type { Signal } from "./types";
import {catalogs} from "@/i18n/catalogs";
export function ErrorNotice({ error }: {
    error?: string;
}) {
    const text = useTranslations("errors");
    const known = Object.entries(catalogs["zh-CN"].errors).find(([key, value]) => error === key || error === value)?.[0] as keyof typeof catalogs["zh-CN"]["errors"] | undefined;
    const message = error?.startsWith("requestFailed:") ? text("requestFailed", {status: error.split(":")[1]}) : known ? text(known) : error;
    return error ? <div className="notice error" role="alert"><CircleAlert size={17}/><span>{message}</span></div> : null;
}
export function Loading() { const text = useTranslations("common"); return <div className="loading" role="status"><span className="loader"/>{text("loadingYourLedger")}</div>; }
export function Empty({ title, children }: {
    title: string;
    children?: React.ReactNode;
}) { return <div className="empty"><CircleDashed size={32}/><h3>{title}</h3>{children && <p>{children}</p>}</div>; }
export function Modal({ title, children, onClose, busy = false }: {
    title: string;
    children: React.ReactNode;
    onClose: () => void;
    busy?: boolean;
}) {
    const text = useTranslations("common");
    const ref = useRef<HTMLDialogElement>(null);
    useEffect(() => { const dialog = ref.current!; const previous = document.activeElement as HTMLElement | null; const x = window.scrollX, y = window.scrollY; dialog.showModal(); window.scrollTo(x, y); dialog.querySelector<HTMLElement>('[data-autofocus="true"]')?.focus({preventScroll:true}); return () => { dialog.close(); previous?.focus({preventScroll:true}); window.scrollTo(x, y); }; }, []);
    return <dialog ref={ref} className="modal" aria-label={title} onCancel={event => { event.preventDefault(); if (!busy)
        onClose(); }} onClick={event => { if (event.target === event.currentTarget && !busy)
        onClose(); }}><header className="modal-title"><div><span className="eyebrow">YOUR LEDGER</span><h2>{title}</h2></div><button className="icon-button" aria-label={text("close")} disabled={busy} onClick={onClose}><X size={20}/></button></header>{children}</dialog>;
}
export function Status({ signal }: {
    signal: Signal;
}) {
    const text = useTranslations("status");
    const label = signal.code in catalogs["zh-CN"].status ? text(signal.code as keyof typeof catalogs["zh-CN"]["status"]) : signal.label;
    const Icon = signal.code === "over" ? CircleAlert : signal.code === "warning" ? AlertTriangle : signal.code === "draft" ? Pencil : signal.code === "idle" ? CircleDashed : signal.code === "above" || signal.code === "near" ? Clock : signal.code === "unplanned" ? Calendar : CheckCircle2;
    return <span className={`status ${signal.code}`}><Icon size={14}/>{label}</span>;
}
export function Pager({offset, count, total, onChange, pageSize = 30, onPageSizeChange}: {
    offset: number; count: number; pageSize?: number; total?: number;
    onChange: (offset: number) => void; onPageSizeChange?: (size: number) => void;
}) {
    const text = useTranslations("common");
    const pages = total === undefined ? undefined : Math.max(1, Math.ceil(total / pageSize));
    const page = Math.min(Math.floor(offset / pageSize) + 1, pages ?? Infinity);
    const [jump, setJump] = useState("");
    return <div className="pager"><small>{total === undefined ? text("recordsValueValue", {v0: offset + 1, v1: offset + count}) : text("pagePosition", {page, pages: pages!, count: total})}</small>
      {onPageSizeChange && <label className="pager-control">{text("perPage")}<select value={pageSize} onChange={event => {onPageSizeChange(Number(event.target.value)); onChange(0);}}>{[12, 30, 50, 100].map(size => <option key={size} value={size}>{size}</option>)}</select></label>}
      <button disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - pageSize))}>{text("previous")}</button><button disabled={total === undefined ? count < pageSize : offset + count >= total} onClick={() => onChange(offset + pageSize)}>{text("next")}</button>
      {pages !== undefined && <form className="pager-jump" onSubmit={event => {event.preventDefault(); const target = Number(jump); if (Number.isInteger(target) && target >= 1 && target <= pages) {onChange((target - 1) * pageSize); setJump("");}}}><label className="pager-control">{text("jumpPage")}<input type="number" min={1} max={pages} step={1} required value={jump} placeholder={String(page)} onChange={event => setJump(event.target.value)}/></label><button>{text("goPage")}</button></form>}
    </div>;
}
