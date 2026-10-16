"use client";
import {useEffect, useState} from "react";
import {useFormatter, useTranslations} from "next-intl";
import {Mail, Plus, Settings, RefreshCw, Clock, Trash2} from "lucide-react";
import {useWorkspace} from "@/shared/context";
import {useAction, useLoad} from "@/shared/hooks";
import {Empty, ErrorNotice, Loading, Modal} from "@/shared/ui";
import {MailboxForm, type Mailbox, type AutomaticOptions} from "./mailbox";
import {api, write} from "@/shared/api";
import {catalogs} from "@/i18n/catalogs";
import {MailReview} from "./mail-review";

export function AutomaticView() {
  const text = useTranslations("automatic");
  const {organization, revision, refresh} = useWorkspace();
  const path = `/organizations/${organization.id}/automatic-bookkeeping`;
  const items = useLoad<Mailbox[]>(path, revision, true);
  const options = useLoad<AutomaticOptions>(`${path}/options`, revision, true);
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState<Mailbox | "new" | null>(null);
  const empty: Mailbox = {email: "", configured: false, version: 0, provider: "", bank: "",
    polling_enabled: false, cron: options.data?.cron ?? "0 0 1 * *", queued: false, running: false,
    senders: [], verification_result: "unverified", verified_at: null, last_run_at: null,
    next_run_at: null, last_result: "never", last_imported: 0, pending_messages: 0};
  return <><div className="section-intro with-action"><div><p>AUTOMATIC BOOKKEEPING</p><h2>{text("heading")}</h2><span>{text("intro")}</span></div><button className="primary" disabled={!options.data} onClick={() => setEditing("new")}><Plus size={17}/>{text("add")}</button></div>
    <ErrorNotice error={items.error || options.error}/>{(items.error || options.error) && <button onClick={refresh}>{text("retry")}</button>}
    <section className="panel automatic-items"><div className="section-heading"><div><h3>{text("items")}</h3><p>{text("driversHelp")}</p></div></div>
      {items.loading ? <Loading/> : items.data?.length ? <div className="automatic-item-grid">{items.data.map(item => <AutomaticCard key={`${organization.id}:${item.id}`} item={item} path={`${path}/${item.id}`} configure={setEditing}/>)}</div> : !items.error && <Empty title={text("empty")}>{text("emptyHelp")}</Empty>}
    </section>
    <MailReview/>
    {editing && options.data && <Modal title={text(editing === "new" ? "add" : "configure")} busy={busy} onClose={() => {setEditing(null); refresh();}}>
      <MailboxForm key={editing === "new" ? "new" : `${editing.id}:${editing.version}`} mailbox={editing === "new" ? empty : editing} path={editing === "new" ? path : `${path}/${editing.id}`} onBusyChange={setBusy} creating={editing === "new"} options={options.data} saved={false} onSaved={() => {setEditing(null); refresh();}}/>
    </Modal>}
  </>;
}

function AutomaticCard({item, path, configure}: {item: Mailbox; path: string; configure: (item: Mailbox) => void}) {
  const text = useTranslations("automatic");
  const mailbox = useTranslations("mailbox");
  const results = useTranslations("mailResults");
  const format = useFormatter();
  const {organization, refresh} = useWorkspace();
  const [deleting, setDeleting] = useState(false);
  const [latest, setLatest] = useState<Mailbox | null>(null);
  const status = latest && latest.version >= item.version ? latest : item;
  const action = useAction();
  const active = action.busy || status.queued || status.running;
  useEffect(() => {
    let alive = true;
    let previous = item;
    const timer = setInterval(() => {
      void api<Mailbox>(path).then(value => {
        if (!alive) return;
        setLatest(value);
        if ((previous.queued || previous.running) && !value.queued && !value.running || previous.last_run_at !== value.last_run_at) {
          window.dispatchEvent(new Event("budget:mail-updated"));
        }
        previous = value;
      }).catch(() => {});
    }, 2000);
    return () => {alive = false; clearInterval(timer);};
  }, [path, item]);
  const date = (value: string | null) => value ? format.dateTime(new Date(value), {dateStyle: "medium", timeStyle: "short", timeZone: organization.timezone}) : mailbox("notYet");
  const result = status.last_result as keyof typeof catalogs["zh-CN"]["mailResults"];
  return <article className="automatic-item">
    <header className="automatic-card-header"><div className="automatic-card-identity"><div className="automatic-mail-icon"><Mail size={22}/></div><div><h4>{status.email}</h4><p>{text("itemTypes")}</p></div></div><button className="icon-button danger-text" aria-label={text("delete")} onClick={() => setDeleting(true)}><Trash2 size={16}/></button></header>
    <div className="automatic-card-configure"><span className={`pill ${status.polling_enabled ? "green" : ""}`}>{text(status.polling_enabled ? "enabled" : "manual")}</span></div>
    <div className="automatic-stats"><div><span>{text("retrievedMessages")}</span><strong>{format.number(status.total_messages ?? 0)}</strong><small>{text("mailboxTotal")}</small><div className="automatic-parse-counts"><small>{text("unparsedMessages", {count: status.pending_messages})}</small><small>{text("parsedMessages", {count: status.parsed_messages ?? 0})}</small><small>{text("failedMessages", {count: status.failed_messages ?? 0})}</small></div></div><div><span><Clock size={14}/>{text("nextRetrieval")}</span><strong className="automatic-date">{status.polling_enabled ? date(status.next_run_at) : text("manual")}</strong><small>{organization.timezone} · {text("schedule", {cron: status.cron})}</small></div></div>
    <div className="automatic-history"><span>{text("lastRetrieval")}: {date(status.last_run_at)}</span><span>{results.has(result) ? results(result) : results("connection_failed")} · {text("newMessages", {count: status.last_imported})}</span></div>
    <footer className="automatic-card-footer"><button onClick={() => configure(status)}><Settings size={16}/>{text("configure")}</button><button disabled={active} onClick={() => {void action.run(async () => {setLatest(await write<Mailbox>(`${path}/pull`, "POST", {version: status.version})); window.dispatchEvent(new Event("budget:mail-updated"));});}}><RefreshCw size={16} className={active ? "automatic-spinning" : ""}/>{active ? text("retrieving") : mailbox("pullNow")}</button></footer>
    <ErrorNotice error={action.error}/>
    {deleting && <Modal title={text("delete")} busy={action.busy} onClose={() => setDeleting(false)}><p>{text("deleteHelp")}</p><ErrorNotice error={action.error}/><div className="form-actions"><button disabled={action.busy} onClick={() => setDeleting(false)}>{text("cancel")}</button><button className="danger" disabled={action.busy} onClick={() => void action.run(async () => {await write(`${path}?version=${status.version}`, "DELETE"); setDeleting(false); refresh(); window.dispatchEvent(new Event("budget:mail-updated"));})}>{text("delete")}</button></div></Modal>}
  </article>;
}
