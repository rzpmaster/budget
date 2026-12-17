"use client";
import {useFormatter, useTranslations} from "next-intl";
import {useEffect, useState} from "react";
import {Check, FileText, Trash2, ChevronRight} from "lucide-react";
import {useWorkspace} from "@/shared/context";
import {useAction, useLoad} from "@/shared/hooks";
import {write} from "@/shared/api";
import {Empty, ErrorNotice, Loading, Modal, Pager} from "@/shared/ui";
import {useMoney} from "@/i18n/money";
import type {Consumption} from "@/shared/types";
import {DatePicker} from "@/shared/date-picker";
import {OriginalExpensePicker} from "./original-expense-picker";
import {catalogs} from "@/i18n/catalogs";

type State = "pending" | "confirmed" | "ignored" | "non_consumption";
interface Summary {statements: number; pending: number; confirmed: number; ignored: number; non_consumption: number; unsupported: number; processing: number; parsed: number; failed: number}
interface Statement {id: string; message_id: string; parser: string; parser_version: string; reason: string; parsed_at: string; total: number; pending: number; confirmed: number; ignored: number; non_consumption: number; start_date: string | null; end_date: string | null; card_tails: string[]}
interface Transaction {id: string; statement_id: string; version: number; status: State; account_id: string | null; consumption_id: string | null; candidate: {occurred_on?: string | null; posted_on?: string | null; amount?: string | null; currency?: string | null; kind?: string; merchant?: string; card_tail?: string | null; issues: string[]}}
interface RefundMatches {recommended_id: string | null; ambiguous: boolean; matches: {consumption: Consumption; score: number; days: number; reasons: string[]}[]}
const currencies = ["CNY", "USD", "JPY", "HKD", "EUR"];

export function MailReview() {
  const {organization} = useWorkspace();
  return organization.role === "admin" ? <ReviewPanel key={organization.id}/> : null;
}

function ReviewPanel() {
  const text = useTranslations("mailReview");
  const {organization, revision} = useWorkspace();
  const [local, setLocal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [pageSize, setPageSize] = useState(12);
  const [deleting, setDeleting] = useState<Statement | null>(null);
  const [showDeleted, setShowDeleted] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const base = `/organizations/${organization.id}/mailbox`;
  const summary = useLoad<Summary>(`${base}/review-summary`, revision + local, true);
  const statements = useLoad<Statement[]>(`${base}/statements?offset=${offset}&limit=${pageSize}`, revision + local, true);
  const deleted = useLoad<{message_id: string; deleted_at: string}[]>(showDeleted ? `${base}/deleted-messages` : null, revision + local, true);
  const format = useFormatter();
  const action = useAction();
  const reload = () => window.dispatchEvent(new Event("budget:mail-updated"));
  useEffect(() => {
    const update = () => setLocal(value => value + 1);
    window.addEventListener("budget:mail-updated", update);
    return () => window.removeEventListener("budget:mail-updated", update);
  }, []);
  useEffect(() => {
    if (!summary.data?.processing) return;
    const timer = setInterval(() => window.dispatchEvent(new Event("budget:mail-updated")), 3000);
    return () => clearInterval(timer);
  }, [summary.data?.processing]);
  const current = statements.data?.find(value => value.id === selected);
  return <section className="panel mail-review-panel" aria-label={text("title")}>
    <div className="section-heading"><div><span className="eyebrow">STATEMENT REVIEW</span><h3><FileText size={19}/>{text("title")}</h3><p>{text("intro")}</p></div><div className="button-row"><button disabled={action.busy} onClick={() => void action.run(async () => {await write(`${base}/parse`, "POST"); reload();})}>{text("parseCached")}</button></div></div>
    <ErrorNotice error={summary.error || statements.error || action.error}/>
    {summary.data && <div className="review-counts" aria-live="polite">{(["pending", "confirmed", "ignored", "non_consumption"] as const).map(key => <div key={key}><span>{text(key)}</span><strong>{summary.data![key]}</strong></div>)}</div>}
    {statements.loading ? <Loading/> : statements.data?.length ? <>
      <div className="statement-table"><div className="statement-table-head"><span>{text("mailList")}</span><span>{text("status")}</span><span>{text("actions")}</span></div>{statements.data.map(statement => <div className={`statement-table-row ${current?.id === statement.id ? "selected" : ""}`} key={statement.id}>
        <button className="statement-open" aria-expanded={current?.id === statement.id} onClick={() => setSelected(current?.id === statement.id ? null : statement.id)}><ChevronRight size={16}/><span><b>{statement.start_date && statement.end_date ? text("dateRange", {start: statement.start_date, end: statement.end_date}) : text("noDateRange")}</b><small>{text(statement.parser.startsWith("cmb_") ? "cmb" : "unknownBank")} · {statement.parser === "cmb_pdf_statement" ? "PDF" : "HTML"} · {text("rowCount", {count: statement.total})}</small></span></button>
        <span className={`pill ${statement.pending ? "warning" : "green"}`}>{statement.reason === "duplicate_statement" || !statement.total ? <Reason reason={statement.reason}/> : statement.pending ? text("pendingCount", {count: statement.pending}) : text("processed")}</span>
        <button className="icon-button" aria-label={text("deleteMail")} onClick={() => {action.clear(); setDeleting(statement);}}><Trash2 size={16}/></button>
      </div>)}</div>
      {<Pager pageSize={pageSize} onPageSizeChange={setPageSize} offset={offset} count={statements.data.length} total={summary.data?.statements} onChange={value => {setOffset(value); setSelected(null);}}/>}
      {current && <StatementDetails key={current.id} statement={current} base={base} revision={revision + local} onChanged={reload}/>}
    </> : !statements.error && <Empty title={text("empty")}>{text("emptyHelp")}</Empty>}
    <div className="mail-deletion-history"><button className="text-button" onClick={() => setShowDeleted(value => !value)}>{text("deletionHistory")}</button>{showDeleted && <><ErrorNotice error={deleted.error}/>{deleted.loading ? <Loading/> : deleted.data?.length ? <ul>{deleted.data.map(value => <li key={value.message_id}>{format.dateTime(new Date(value.deleted_at.endsWith("Z") ? value.deleted_at : `${value.deleted_at}Z`), {dateStyle: "medium", timeStyle: "short", timeZone: organization.timezone})} · {value.message_id}</li>)}</ul> : <p className="muted">{text("noDeleted")}</p>}</>}</div>
    {deleting && <Modal title={text("deleteMail")} busy={action.busy} onClose={() => setDeleting(null)}><p>{text("deleteHelp")}</p><ErrorNotice error={action.error}/><div className="form-actions"><button disabled={action.busy} onClick={() => setDeleting(null)}>{text("cancel")}</button><button className="danger" disabled={action.busy} onClick={() => void action.run(async () => {await write(`${base}/statements/${deleting.id}`, "DELETE"); setDeleting(null); setSelected(null); reload();})}>{text("deleteConfirm")}</button></div></Modal>}
  </section>;
}

function Reason({reason}: {reason: string}) {
  const text = useTranslations("mailReviewReasons");
  return <>{reason in catalogs["zh-CN"].mailReviewReasons ? text(reason as keyof typeof catalogs["zh-CN"]["mailReviewReasons"]) : text("unknown")}</>;
}

function StatementDetails({statement, base, revision, onChanged}: {statement: Statement; base: string; revision: number; onChanged: () => void}) {
  const text = useTranslations("mailReview");
  const money = useMoney();
  const format = useFormatter();
  const {organization, user} = useWorkspace();
  const filterKey = `budget:mail-review-filter:${user.id}:${organization.id}`;
  const [filter, setFilter] = useState<State | "all">(() => {
    try {
      const saved = sessionStorage.getItem(filterKey);
      return saved && ["all", "pending", "confirmed", "ignored", "non_consumption"].includes(saved) ? saved as State | "all" : "pending";
    } catch { return "pending"; }
  });
  useEffect(() => {
    try {sessionStorage.setItem(filterKey, filter);} catch { /* Keep the selection in memory if storage is unavailable. */ }
  }, [filterKey, filter]);
  const [offset, setOffset] = useState(0);
  const [pageSize, setPageSize] = useState(30);
  const [reviewing, setReviewing] = useState<Transaction | null>(null);
  const [ignoring, setIgnoring] = useState<Transaction | null>(null);
  const rows = useLoad<Transaction[]>(`${base}/statements/${statement.id}/transactions?offset=${offset}&limit=${pageSize}${filter === "all" ? "" : `&status=${filter}`}`, revision, true);
  const action = useAction();
  const count = filter === "all" ? statement.total : statement[filter];
  return <div className="statement-detail"><div className="section-heading"><div><h4>{text("details")}</h4><p>{text("parsedAt", {date: format.dateTime(new Date(statement.parsed_at.endsWith("Z") || /[+-]\d\d:\d\d$/.test(statement.parsed_at) ? statement.parsed_at : `${statement.parsed_at}Z`), {dateStyle: "medium", timeStyle: "short", timeZone: organization.timezone})})}</p><small className="muted">{text("source", {id: statement.message_id, version: statement.parser_version})}</small></div><label>{text("filter")}<select value={filter} onChange={event => {setFilter(event.target.value as State | "all"); setOffset(0);}}>{(["all", "pending", "confirmed", "ignored", "non_consumption"] as const).map(value => <option key={value} value={value}>{text(value)}</option>)}</select></label></div>
    {!statement.total ? <div className="notice"><Reason reason={statement.reason}/><p>{text("unsupportedHelp")}</p></div> : <>
      <ErrorNotice error={rows.error}/>{rows.loading ? <Loading/> : rows.data?.length ? <><div className="table-scroll"><table><thead><tr>{(["date", "merchant", "type", "amount", "card", "status", "actions"] as const).map(key => <th key={key}>{text(key)}</th>)}</tr></thead><tbody>{rows.data.map(row => <tr key={row.id}><td className="date-cell">{row.candidate.occurred_on ?? text("missing")}<small>{row.candidate.posted_on && text("posted", {date: row.candidate.posted_on})}</small></td><td><b>{row.candidate.merchant || text("missing")}</b>{row.status === "pending" && row.candidate.issues.filter(issue => issue !== "account_required").map(issue => <small className="review-issue" key={issue}><Reason reason={issue}/></small>)}</td><td>{text(row.candidate.kind === "refund" ? "refund" : row.candidate.kind === "repayment" ? "repayment" : row.candidate.kind === "expense" ? "expense" : "unknownType")}</td><td className="numeric amount">{row.candidate.amount && row.candidate.currency ? money(row.candidate.amount, row.candidate.currency) : text("missing")}</td><td>{row.candidate.card_tail ? `•••• ${row.candidate.card_tail}` : text("missing")}</td><td><span className={`pill ${row.status === "confirmed" ? "green" : ""}`}>{text(row.status)}</span></td><td>{row.status === "pending" ? <div className="button-row"><button onClick={() => setReviewing(row)}>{text("review")}</button><button onClick={() => {action.clear(); setIgnoring(row);}}>{text("ignore")}</button></div> : <span className="muted">{row.status === "non_consumption" ? text("excluded") : text("processed")}</span>}</td></tr>)}</tbody></table></div><Pager pageSize={pageSize} onPageSizeChange={setPageSize} offset={offset} count={rows.data.length} total={count} onChange={setOffset}/></> : !rows.error && <><Empty title={text("noRows")}/>{offset > 0 && <Pager pageSize={pageSize} onPageSizeChange={setPageSize} offset={offset} count={0} total={count} onChange={setOffset}/>}</>}
    </>}
    {reviewing && <ReviewForm row={reviewing} base={base} onClose={() => setReviewing(null)} onChanged={onChanged}/>}
    {ignoring && <Modal title={text("ignoreTitle")} busy={action.busy} onClose={() => setIgnoring(null)}><p>{text("ignoreHelp")}</p><ErrorNotice error={action.error}/><div className="form-actions"><button disabled={action.busy} onClick={() => setIgnoring(null)}>{text("cancel")}</button><button disabled={action.busy} onClick={() => void action.run(async () => {await write(`${base}/transactions/${ignoring.id}/review`, "POST", {version: ignoring.version, action: "ignore"}); setIgnoring(null); onChanged();})}>{text("ignore")}</button></div></Modal>}
  </div>;
}

function ReviewForm({row, base, onClose, onChanged}: {row: Transaction; base: string; onClose: () => void; onChanged: () => void}) {
  const text = useTranslations("mailReview");
  const money = useMoney();
  const {refresh} = useWorkspace();
  const [kind, setKind] = useState(row.candidate.kind === "refund" ? "refund" : "expense");
  const [currency, setCurrency] = useState(row.candidate.currency ?? "CNY");
  const [originalChoice, setOriginal] = useState<Consumption | null | undefined>(undefined);
  const [amount, setAmount] = useState(row.candidate.amount ?? "");
  const [occurred, setOccurred] = useState(row.candidate.occurred_on ?? "");
  const [merchant, setMerchant] = useState(row.candidate.merchant ?? "");
  const validMatch = kind === "refund" && /^\d+(?:\.\d{1,4})?$/.test(amount) && Number(amount) > 0 && /^\d{4}-\d{2}-\d{2}$/.test(occurred);
  const matchQuery = new URLSearchParams({amount, currency, occurred_on: occurred, merchant});
  const matches = useLoad<RefundMatches>(validMatch ? `${base}/transactions/${row.id}/refund-matches?${matchQuery}` : null);
  const original = originalChoice === undefined ? matches.data?.matches.find(value => value.consumption.id === matches.data?.recommended_id)?.consumption ?? null : originalChoice;
  const action = useAction();
  return <Modal title={text("reviewTitle")} busy={action.busy} onClose={onClose}>
    <p className="muted">{text("confirmHelp")}</p>
    {kind === "refund" && <div className="refund-original-picker"><h4>{text("suggestedMatches")}</h4><p className="muted">{text("matchHelp")}</p>
      {matches.loading ? <p role="status">{text("matching")}</p> : matches.data?.matches.length ? <div className="refund-suggestions">
        <p className="muted">{text(matches.data.recommended_id && original?.id === matches.data.recommended_id ? "matchPreselected" : matches.data.ambiguous ? "matchAmbiguous" : "matchChoose")}</p>
        {matches.data.matches.map(match => <button type="button" aria-pressed={original?.id === match.consumption.id} className={`refund-suggestion ${original?.id === match.consumption.id ? "selected" : ""}`} key={match.consumption.id} onClick={() => setOriginal(match.consumption)}>
          <b>{match.consumption.merchant || match.consumption.description}</b>
          <span>{match.consumption.occurred_on} · {money(match.consumption.net_amount ?? match.consumption.amount, match.consumption.currency)}</span>
          <small>{match.reasons.map(reason => reason === "time_distance" ? text("time_distance", {days: match.days}) : text(reason as "merchant_exact" | "merchant_similar" | "amount_exact" | "partial_refund")).join(" · ")}</small>
        </button>)}
      </div> : validMatch && !matches.error && <p className="muted">{text("noMatch")}</p>}
      <ErrorNotice error={matches.error}/>
      <OriginalExpensePicker key={`${currency}:${occurred}`} currency={currency} occurredOn={occurred} selected={original} onSelect={setOriginal}/>
      {original && <p className="calculation-note">{text("refundTarget", {date: original.accounting_on, amount: money(original.net_amount ?? original.amount, original.currency)})}</p>}
    </div>}
    <form onSubmit={event => {event.preventDefault(); const data = new FormData(event.currentTarget); void action.run(async () => {await write(`${base}/transactions/${row.id}/review`, "POST", {version: row.version, action: "confirm", occurred_on: data.get("occurred"), amount: data.get("amount"), currency, kind, merchant: data.get("merchant"), ...(kind === "refund" ? {original_consumption_id: original?.id} : {}), accept_duplicate: data.get("duplicate") === "on"}); onClose(); onChanged(); refresh();});}}>
      <div className="form-grid"><label>{text("date")}<DatePicker name="occurred" label={text("date")} required value={occurred} onChange={value => {setOccurred(value); setOriginal(undefined);}}/></label><label>{text("type")}<select value={kind} onChange={event => setKind(event.target.value)}><option value="expense">{text("expense")}</option><option value="refund">{text("refund")}</option></select></label><label>{text("amount")}<input name="amount" type="number" min="0.0001" step="0.0001" required value={amount} onChange={event => {setAmount(event.target.value); setOriginal(undefined);}}/></label><label>{text("currency")}<select value={currency} onChange={event => {setCurrency(event.target.value); setOriginal(undefined);}}>{Array.from(new Set([...currencies, currency])).map(value => <option key={value}>{value}</option>)}</select></label></div>
      <label>{text("merchant")}<input name="merchant" maxLength={160} value={merchant} onChange={event => {setMerchant(event.target.value); setOriginal(undefined);}}/></label>
      <label className="checkbox-label"><input name="duplicate" type="checkbox"/>{text("acceptDuplicate")}</label>{row.candidate.issues.includes("possible_duplicate") && <p className="review-issue"><Reason reason="possible_duplicate"/></p>}
      <ErrorNotice error={action.error}/><div className="form-actions"><button type="button" disabled={action.busy} onClick={onClose}>{text("cancel")}</button><button className="primary" disabled={action.busy || (kind === "refund" && !original)}><Check size={16}/>{action.busy ? text("saving") : text("confirm")}</button></div>
    </form>
  </Modal>;
}
