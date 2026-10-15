"use client";
import {useState} from "react";
import {useTranslations} from "next-intl";
import {Mail, Plus, Settings} from "lucide-react";
import {useWorkspace} from "@/shared/context";
import {useLoad} from "@/shared/hooks";
import {Empty, ErrorNotice, Loading, Modal} from "@/shared/ui";
import {MailboxForm, type Mailbox, type AutomaticOptions} from "./mailbox";
import {MailReview} from "./mail-review";

export function AutomaticView() {
  const text = useTranslations("automatic");
  const {organization, revision, refresh} = useWorkspace();
  const path = `/organizations/${organization.id}/automatic-bookkeeping`;
  const items = useLoad<Mailbox[]>(path, revision);
  const options = useLoad<AutomaticOptions>(`${path}/options`, revision);
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState<Mailbox | "new" | null>(null);
  const empty: Mailbox = {email: "", configured: false, version: 0, provider: "", bank: "",
    polling_enabled: false, cron: options.data?.cron ?? "0 0 1 * *", queued: false, running: false,
    senders: [], verification_result: "unverified", verified_at: null, last_run_at: null,
    next_run_at: null, last_result: "never", last_imported: 0, pending_messages: 0};
  return <><div className="section-intro with-action"><div><p>AUTOMATIC BOOKKEEPING</p><h2>{text("heading")}</h2><span>{text("intro")}</span></div><button className="primary" disabled={!options.data} onClick={() => setEditing("new")}><Plus size={17}/>{text("add")}</button></div>
    <ErrorNotice error={items.error || options.error}/>{(items.error || options.error) && <button onClick={refresh}>{text("retry")}</button>}
    <section className="panel automatic-items"><div className="section-heading"><div><h3>{text("items")}</h3><p>{text("driversHelp")}</p></div></div>
      {items.loading ? <Loading/> : items.data?.length ? <div className="automatic-item-grid">{items.data.map(item => <article key={item.id} className="automatic-item"><div className="section-heading"><Mail size={20}/><span className={`pill ${item.polling_enabled ? "green" : ""}`}>{text(item.polling_enabled ? "enabled" : "manual")}</span></div><h4>{item.email}</h4><p>{text("itemTypes")}</p><p className="muted">{text("schedule", {cron: item.cron})}</p><button onClick={() => setEditing(item)}><Settings size={16}/>{text("configure")}</button></article>)}</div> : !items.error && <Empty title={text("empty")}>{text("emptyHelp")}</Empty>}
    </section>
    <MailReview/>
    {editing && options.data && <Modal title={text(editing === "new" ? "add" : "configure")} busy={busy} onClose={() => {setEditing(null); refresh();}}>
      <MailboxForm key={editing === "new" ? "new" : `${editing.id}:${editing.version}`} mailbox={editing === "new" ? empty : editing} path={editing === "new" ? path : `${path}/${editing.id}`} onBusyChange={setBusy} creating={editing === "new"} options={options.data} saved={false} onSaved={() => {setEditing(null); refresh();}}/>
    </Modal>}
  </>;
}
