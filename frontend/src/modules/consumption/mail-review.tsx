"use client";
import {useFormatter, useTranslations} from "next-intl";
import {useEffect, useState} from "react";
import {Check, FileText, RefreshCw} from "lucide-react";
import {useWorkspace} from "@/shared/context";
import {useAction, useLoad} from "@/shared/hooks";
import {write} from "@/shared/api";
import {Empty, ErrorNotice, Loading, Modal, Pager} from "@/shared/ui";
import {useMoney} from "@/i18n/money";
import {catalogs} from "@/i18n/catalogs";

type State = "pending" | "confirmed" | "ignored" | "non_consumption";
interface Summary {pending: number; confirmed: number; ignored: number; non_consumption: number; unsupported: number; processing: number}
interface Statement {id: string; message_id: string; parser: string; parser_version: string; reason: string; parsed_at: string; total: number; pending: number; confirmed: number; ignored: number; non_consumption: number; start_date: string | null; end_date: string | null; card_tails: string[]}
interface Account {id: string; name: string; currency: string; card_tail: string; enabled: boolean}
interface Transaction {id: string; statement_id: string; version: number; status: State; account_id: string | null; consumption_id: string | null; candidate: {occurred_on?: string | null; posted_on?: string | null; amount?: string | null; currency?: string | null; kind?: string; merchant?: string; card_tail?: string | null; issues: string[]}}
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
  const [selected, setSelected] = useState<string | null>(null);
  const base = `/organizations/${organization.id}/mailbox`;
  const summary = useLoad<Summary>(`${base}/review-summary`, revision + local);
  const statements = useLoad<Statement[]>(`${base}/statements?offset=${offset}&limit=30`, revision + local);
  const action = useAction();
  const reload = () => setLocal(value => value + 1);
  useEffect(() => {
    const update = () => setLocal(value => value + 1);
    window.addEventListener("budget:mail-updated", update);
    return () => window.removeEventListener("budget:mail-updated", update);
  }, []);
  useEffect(() => {
    if (!summary.data?.processing) return;
    const timer = setInterval(() => setLocal(value => value + 1), 3000);
    return () => clearInterval(timer);
  }, [summary.data?.processing]);
  const current = statements.data?.find(value => value.id === selected) ?? statements.data?.find(value => value.total > 0) ?? statements.data?.[0];
  return <section className="panel mail-review-panel" aria-label={text("title")}>
    <div className="section-heading"><div><span className="eyebrow">STATEMENT REVIEW</span><h3><FileText size={19}/>{text("title")}</h3><p>{text("intro")}</p></div><div className="button-row"><button onClick={reload}><RefreshCw size={16}/>{text("refresh")}</button><button disabled={action.busy} onClick={() => void action.run(async () => {await write(`${base}/parse`, "POST"); reload();})}>{text("parseCached")}</button></div></div>
    <ErrorNotice error={summary.error || statements.error || action.error}/>
    {summary.data && <div className="review-counts" aria-live="polite">{(["pending", "confirmed", "non_consumption", "unsupported"] as const).map(key => <div key={key}><span>{text(key)}</span><strong>{summary.data![key]}</strong></div>)}</div>}
    {statements.loading ? <Loading/> : statements.data?.length ? <>
      <div className="statement-list">{statements.data.map(statement => <button className={`statement-choice ${current?.id === statement.id ? "selected" : ""}`} aria-pressed={current?.id === statement.id} key={statement.id} onClick={() => setSelected(statement.id)}>
        <span><b>{text(statement.parser === "cmb_html_statement" ? "cmb" : "unknownBank")}</b><span className={`pill ${statement.total ? "" : "warning"}`}>{statement.total ? text("pendingCount", {count: statement.pending}) : <Reason reason={statement.reason}/>}</span></span>
        <span>{statement.start_date && statement.end_date ? text("dateRange", {start: statement.start_date, end: statement.end_date}) : text("noDateRange")}</span>
        <small>{statement.card_tails.length ? text("tails", {tails: statement.card_tails.join(", ")}) : text("noCard")}{" · "}{text("rowCount", {count: statement.total})}</small>
      </button>)}</div>
      {(offset > 0 || statements.data.length === 30) && <Pager offset={offset} count={statements.data.length} onChange={value => {setOffset(value); setSelected(null);}}/>}
      {current && <StatementDetails key={current.id} statement={current} base={base} revision={revision + local} onChanged={reload}/>}
    </> : !statements.error && <Empty title={text("empty")}>{text("emptyHelp")}</Empty>}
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
  const {organization} = useWorkspace();
  const [filter, setFilter] = useState<State | "all">("pending");
  const [offset, setOffset] = useState(0);
  const [reviewing, setReviewing] = useState<Transaction | null>(null);
  const [ignoring, setIgnoring] = useState<Transaction | null>(null);
  const rows = useLoad<Transaction[]>(`${base}/statements/${statement.id}/transactions?offset=${offset}&limit=30${filter === "all" ? "" : `&status=${filter}`}`, revision);
  const action = useAction();
  const count = filter === "all" ? statement.total : statement[filter];
  return <div className="statement-detail"><div className="section-heading"><div><h4>{text("details")}</h4><p>{text("parsedAt", {date: format.dateTime(new Date(statement.parsed_at.endsWith("Z") || /[+-]\d\d:\d\d$/.test(statement.parsed_at) ? statement.parsed_at : `${statement.parsed_at}Z`), {dateStyle: "medium", timeStyle: "short", timeZone: organization.timezone})})}</p><small className="muted">{text("source", {id: statement.message_id, version: statement.parser_version})}</small></div><label>{text("filter")}<select value={filter} onChange={event => {setFilter(event.target.value as State | "all"); setOffset(0);}}>{(["pending", "all", "confirmed", "ignored", "non_consumption"] as const).map(value => <option key={value} value={value}>{text(value)}</option>)}</select></label></div>
    {!statement.total ? <div className="notice"><Reason reason={statement.reason}/><p>{text("unsupportedHelp")}</p></div> : <>
      <ErrorNotice error={rows.error}/>{rows.loading ? <Loading/> : rows.data?.length ? <><div className="table-scroll"><table><thead><tr>{(["date", "merchant", "type", "amount", "card", "status", "actions"] as const).map(key => <th key={key}>{text(key)}</th>)}</tr></thead><tbody>{rows.data.map(row => <tr key={row.id}><td className="date-cell">{row.candidate.occurred_on ?? text("missing")}<small>{row.candidate.posted_on && text("posted", {date: row.candidate.posted_on})}</small></td><td><b>{row.candidate.merchant || text("missing")}</b>{row.candidate.issues.filter(issue => issue !== "account_required" || !row.account_id).map(issue => <small className="review-issue" key={issue}><Reason reason={issue}/></small>)}</td><td>{text(row.candidate.kind === "refund" ? "refund" : row.candidate.kind === "repayment" ? "repayment" : row.candidate.kind === "expense" ? "expense" : "unknownType")}</td><td className="numeric amount">{row.candidate.amount && row.candidate.currency ? money(row.candidate.amount, row.candidate.currency) : text("missing")}</td><td>{row.candidate.card_tail ? `•••• ${row.candidate.card_tail}` : text("missing")}</td><td><span className={`pill ${row.status === "confirmed" ? "green" : ""}`}>{text(row.status)}</span></td><td>{row.status === "pending" ? <div className="button-row"><button onClick={() => setReviewing(row)}>{text("review")}</button><button onClick={() => {action.clear(); setIgnoring(row);}}>{text("ignore")}</button></div> : <span className="muted">{row.status === "non_consumption" ? text("excluded") : text("processed")}</span>}</td></tr>)}</tbody></table></div><Pager offset={offset} count={rows.data.length} total={count} onChange={setOffset}/></> : !rows.error && <><Empty title={text("noRows")}/>{offset > 0 && <Pager offset={offset} count={0} total={count} onChange={setOffset}/>}</>}
    </>}
    {reviewing && <ReviewForm row={reviewing} base={base} onClose={() => setReviewing(null)} onChanged={onChanged}/>}
    {ignoring && <Modal title={text("ignoreTitle")} busy={action.busy} onClose={() => setIgnoring(null)}><p>{text("ignoreHelp")}</p><ErrorNotice error={action.error}/><div className="form-actions"><button disabled={action.busy} onClick={() => setIgnoring(null)}>{text("cancel")}</button><button disabled={action.busy} onClick={() => void action.run(async () => {await write(`${base}/transactions/${ignoring.id}/review`, "POST", {version: ignoring.version, action: "ignore"}); setIgnoring(null); onChanged();})}>{text("ignore")}</button></div></Modal>}
  </div>;
}

function ReviewForm({row, base, onClose, onChanged}: {row: Transaction; base: string; onClose: () => void; onChanged: () => void}) {
  const text = useTranslations("mailReview");
  const {refresh, setYear} = useWorkspace();
  const [accountRevision, setAccountRevision] = useState(0);
  const accounts = useLoad<Account[]>(`${base}/accounts`, accountRevision);
  const [creating, setCreating] = useState(false);
  const [accountId, setAccountId] = useState(row.account_id ?? "");
  const [kind, setKind] = useState(row.candidate.kind === "refund" ? "refund" : "expense");
  const [currency, setCurrency] = useState(row.candidate.currency ?? "CNY");
  const action = useAction();
  const createAction = useAction();
  const matched = accounts.data?.find(account => account.enabled && account.currency === currency && account.card_tail === row.candidate.card_tail);
  const selected = accountId || matched?.id || "";
  const busy = action.busy || createAction.busy;
  return <Modal title={text("reviewTitle")} busy={busy} onClose={onClose}>
    <p className="muted">{text("confirmHelp")}</p>
    {creating && <form onSubmit={event => {event.preventDefault(); const data = new FormData(event.currentTarget); void createAction.run(async () => {const result = await write<{id: string}>(`${base}/accounts`, "POST", {name: data.get("name"), card_tail: data.get("tail"), currency}); setAccountId(result.id); setAccountRevision(value => value + 1); setCreating(false);});}}><h3>{text("addAccount")}</h3><label>{text("accountName")}<input name="name" required maxLength={120}/></label><label>{text("cardTail")}<input name="tail" required pattern="[0-9]{4}" maxLength={4} defaultValue={row.candidate.card_tail ?? ""}/></label><p>{text("accountCurrency", {currency})}</p><ErrorNotice error={createAction.error}/><div className="form-actions"><button type="button" disabled={busy} onClick={() => setCreating(false)}>{text("cancel")}</button><button className="primary" disabled={busy}>{text("saveAccount")}</button></div></form>}<form hidden={creating} onSubmit={event => {event.preventDefault(); const data = new FormData(event.currentTarget); void action.run(async () => {await write(`${base}/transactions/${row.id}/review`, "POST", {version: row.version, action: "confirm", account_id: selected, occurred_on: data.get("occurred"), amount: data.get("amount"), currency, kind, merchant: data.get("merchant"), ...(kind === "refund" ? {accounting_on: data.get("accounting")} : {}), accept_duplicate: data.get("duplicate") === "on"}); setYear(Number(String(kind === "refund" ? data.get("accounting") : data.get("occurred")).slice(0, 4))); onClose(); onChanged(); refresh();});}}>
      <div className="form-grid"><label>{text("date")}<input name="occurred" type="date" required defaultValue={row.candidate.occurred_on ?? ""}/></label><label>{text("type")}<select value={kind} onChange={event => setKind(event.target.value)}><option value="expense">{text("expense")}</option><option value="refund">{text("refund")}</option></select></label><label>{text("amount")}<input name="amount" type="number" min="0.0001" step="0.0001" required defaultValue={row.candidate.amount ?? ""}/></label><label>{text("currency")}<select value={currency} onChange={event => {setCurrency(event.target.value); setAccountId("");}}>{Array.from(new Set([...currencies, currency])).map(value => <option key={value}>{value}</option>)}</select></label></div>
      <label>{text("merchant")}<input name="merchant" maxLength={160} defaultValue={row.candidate.merchant ?? ""}/></label>
      {kind === "refund" && <label>{text("accountingDate")}<input name="accounting" type="date" required/><span className="muted">{text("refundHelp")}</span></label>}
      <label>{text("account")}<select required value={selected} onChange={event => setAccountId(event.target.value)}><option value="">{text("chooseAccount")}</option>{accounts.data?.filter(account => account.enabled && account.currency === currency).map(account => <option key={account.id} value={account.id}>{account.name} · •••• {account.card_tail} · {account.currency}</option>)}</select></label><button type="button" disabled={busy} onClick={() => setCreating(true)}>{text("addAccount")}</button>
      <label className="checkbox-label"><input name="duplicate" type="checkbox"/>{text("acceptDuplicate")}</label>{row.candidate.issues.includes("possible_duplicate") && <p className="review-issue"><Reason reason="possible_duplicate"/></p>}
      <ErrorNotice error={accounts.error || action.error}/><div className="form-actions"><button type="button" disabled={busy} onClick={onClose}>{text("cancel")}</button><button className="primary" disabled={busy || accounts.loading || !selected}><Check size={16}/>{action.busy ? text("saving") : text("confirm")}</button></div>
    </form>
  </Modal>;
}
