"use client";
import {useTranslations} from "next-intl";
import { useEffect, useState } from "react";
import { Mail, Pencil, Plus, Trash2 } from "lucide-react";
import { useWorkspace } from "@/shared/context";
import { useAction, useLoad } from "@/shared/hooks";
import { write } from "@/shared/api";
import {today} from "@/shared/money";
import {useMoney} from "@/i18n/money";
import { Empty, ErrorNotice, Loading, Modal, Pager } from "@/shared/ui";
import type { Consumption, Page } from "@/shared/types";
import { MailboxSettings } from "./mailbox";
import {MailReview} from "./mail-review";
export function ConsumptionView() {
    const money = useMoney();
    const text = useTranslations("consumption");
    const context = useWorkspace();
    const { organization, year, revision, refresh, user } = context;
    const [mailRevision, setMailRevision] = useState(0);
    useEffect(() => {
        const update = () => setMailRevision(value => value + 1);
        window.addEventListener("budget:mail-updated", update);
        return () => window.removeEventListener("budget:mail-updated", update);
    }, []);
    const [mailboxOpen, setMailboxOpen] = useState(false);
    const [offset, setOffset] = useState(0);
    const [query, setQuery] = useState("");
    const [search, setSearch] = useState("");
    const [editing, setEditing] = useState<Consumption | "new" | null>(null);
    const [deleting, setDeleting] = useState<Consumption | null>(null);
    const action = useAction();
    const base = `/organizations/${organization.id}/consumptions`;
    const records = useLoad<Page<Consumption>>(`${base}?paginated=true&year=${year}&offset=${offset}&limit=30&search=${encodeURIComponent(search)}`, revision + mailRevision);
    const canEdit = (item: Consumption) => (!item.refund_status || item.refund_status === "none") && (organization.role === "admin" || item.created_by === user.id || organization.consumption_access === "edit");
    return <><div className="section-intro with-action"><div><p>THE FACTS OF EVERYDAY LIFE</p><h2>{text("recordItNowPlanItInYourOwnTime")}</h2><span>{text("anAmountIsEnoughToStartTransactionsAreStored")}</span></div><div className="button-row">{organization.role === "admin" && <button aria-expanded={mailboxOpen} onClick={() => setMailboxOpen(value => !value)}><Mail size={17}/>{mailboxOpen ? text("hideMailboxSettings") : text("mailboxSettings")}</button>}<button className="primary" onClick={() => setEditing("new")}><Plus size={17}/>{text("addTransaction")}</button></div></div>{mailboxOpen && organization.role === "admin" && <MailboxSettings />}<MailReview/><ErrorNotice error={action.error}/><section className="panel"><div className="section-heading"><div><h3>{year}{text("transactions")}</h3><p>{text("filteredByAccountingYearActualTransactionDatesArePreserved")}</p></div><form className="search-form" onSubmit={event => { event.preventDefault(); setOffset(0); setSearch(query); }}><input aria-label={text("searchTransactions")} placeholder={text("searchMerchantOrDescription")} value={query} onChange={event => setQuery(event.target.value)}/><button>{text("search")}</button></form></div><ErrorNotice error={records.error}/>{records.loading ? <Loading /> : records.error ? <button onClick={refresh}>{text("reload")}</button> : records.data?.items.length ? <><div className="table-scroll"><table><thead><tr><th>{text("transactionDate")}</th><th>{text("merchantDescription")}</th><th>{text("type")}</th><th className="numeric">{text("amount")}</th><th>{text("source")}</th><th>{text("actions")}</th></tr></thead><tbody>{records.data.items.map(item => <tr key={item.id}><td className="date-cell">{item.occurred_on}{item.accounting_on !== item.occurred_on && <small>{text("accountingDate")}{item.accounting_on}</small>}</td><td><b>{item.merchant || item.description || text("noDescription")}</b>{item.merchant && item.description && <small>{item.description}</small>}{item.refund_status && item.refund_status !== "none" && <small>{text(item.refund_status === "full" ? "fullyRefunded" : "partiallyRefunded", {amount: money(item.refunded_amount ?? "0", item.currency)})}</small>}{item.status !== "confirmed" && <small>{item.status === "pending" ? text("pendingReview") : text("ignored")}</small>}</td><td><span className={`pill ${item.kind === "refund" ? "green" : ""}`}>{item.kind === "refund" ? text("refund") : text("expense")}</span></td><td className={`numeric amount ${item.kind === "refund" ? "refund" : ""}`}>{item.kind === "refund" ? "−" : ""}{money(item.net_amount ?? item.amount, item.currency)}{item.refund_status && item.refund_status !== "none" && <small>{text("originalAmount", {amount: money(item.amount, item.currency)})}</small>}</td><td className="muted">{item.source === "manual" ? text("manual") : text("email")}</td><td><div className="row-actions">{canEdit(item) ? <><button aria-label={text("editTransaction")} onClick={() => setEditing(item)}><Pencil size={15}/></button><button className="danger-text" aria-label={text("deleteTransaction")} onClick={() => { action.clear(); setDeleting(item); }}><Trash2 size={15}/></button></> : <small className="muted">{text("readOnly")}</small>}</div></td></tr>)}</tbody></table></div><Pager offset={offset} count={records.data.items.length} total={records.data.total} onChange={setOffset}/></> : <Empty title={search ? text("noMatchingTransactions") : text("noTransactionsThisYear")}>{text("addATransactionToBeginYouCanAllocateIt")}</Empty>}</section><p className="footnote">{organization.role === "admin" ? text("configureYourQQMailboxUsingMailboxSettingsAboveMail") : text("mailboxConnectionsAreManagedByAdministratorsMailSyncAnd")}</p>{editing && <ConsumptionForm item={editing === "new" ? null : editing} onClose={() => setEditing(null)}/>} {deleting && <Modal title={text("deleteThisTransaction")} onClose={() => setDeleting(null)} busy={action.busy}><p>{text("deleteTransactionExplanation", {amount: money(deleting.amount, deleting.currency), type: deleting.kind === "refund" ? text("refund") : text("expense")})}</p><ErrorNotice error={action.error}/><div className="form-actions"><button disabled={action.busy} onClick={() => setDeleting(null)}>{text("keep")}</button><button className="danger" disabled={action.busy} onClick={() => void action.run(async () => { await write(`${base}/${deleting.id}?version=${deleting.version}`, "DELETE"); setDeleting(null); refresh(); })}>{text("confirmDeletion")}</button></div></Modal>}</>;
}
function ConsumptionForm({ item, onClose }: {
    item: Consumption | null;
    onClose: () => void;
}) {
    const text = useTranslations("consumption");
    const { organization, refresh, year, setYear } = useWorkspace();
    const action = useAction();
    const [date, setDate] = useState(item?.occurred_on ?? today(organization.timezone));
    return <Modal title={item ? text("editTransaction2") : text("recordAnActualTransaction")} onClose={onClose} busy={action.busy}><form onSubmit={event => { event.preventDefault(); const data = new FormData(event.currentTarget); const payload = { amount: data.get("amount"), occurred_on: date, currency: data.get("currency"), kind: data.get("kind"), merchant: data.get("merchant"), description: data.get("description"), ...(item ? { version: item.version } : {}) }; void action.run(async () => { await write(`/organizations/${organization.id}/consumptions${item ? `/${item.id}` : ""}`, item ? "PUT" : "POST", payload); if (Number(date.slice(0, 4)) !== year)
        setYear(Number(date.slice(0, 4))); refresh(); onClose(); }); }}><div className="form-grid"><label>{text("amount")}<input name="amount" type="number" min="0.0001" step="0.0001" required autoFocus defaultValue={item?.amount} placeholder="0.00"/></label><label>{text("currency")}<select name="currency" defaultValue={item?.currency ?? organization.currency}>{["CNY", "USD", "JPY", "HKD", "EUR"].map(value => <option key={value}>{value}</option>)}</select></label><label>{text("actualTransactionDate")}<input type="date" required min="2000-01-01" max="2200-12-31" value={date} onChange={event => setDate(event.target.value)}/></label><label>{text("type")}<select name="kind" defaultValue={item?.kind ?? "expense"}><option value="expense">{text("expense")}</option><option value="refund">{text("refund")}</option></select></label></div><label>{text("merchantOptional")}<input name="merchant" maxLength={160} defaultValue={item?.merchant}/></label><label>{text("descriptionOptional")}<textarea name="description" maxLength={4000} defaultValue={item?.description} rows={2}/></label><p className="muted">{text("savingDoesNotAllocateATransactionToADraft")}</p><ErrorNotice error={action.error}/><div className="form-actions"><button type="button" disabled={action.busy} onClick={onClose}>{text("cancel")}</button><button className="primary" disabled={action.busy}>{action.busy ? text("saving") : text("saveTransaction")}</button></div></form></Modal>;
}
