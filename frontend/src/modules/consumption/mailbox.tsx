"use client";
import {useFormatter, useTranslations} from "next-intl";
import {Mail, ShieldCheck, PlugZap} from "lucide-react";
import {catalogs} from "@/i18n/catalogs";
import {useWorkspace} from "@/shared/context";
import {useAction, useLoad} from "@/shared/hooks";
import {api, write} from "@/shared/api";
import {ErrorNotice, Loading} from "@/shared/ui";
import {useEffect, useRef, useState} from "react";

interface Mailbox {
  email: string; configured: boolean; version: number; polling_enabled: boolean;
  cron: string; queued: boolean; running: boolean; senders: {address: string; note: string}[]; since: string;
  verification_result: string; verified_at: string | null;
  last_run_at: string | null; next_run_at: string | null;
  last_result: string; last_imported: number; pending_messages: number;
}
type TestResult = {ok: boolean; result: string};
export function MailboxSettings() {
  const text = useTranslations("mailbox");
  const {organization, revision, refresh} = useWorkspace();
  const path = `/organizations/${organization.id}/mailbox`;
  const response = useLoad<Mailbox>(path, revision);
  const [saved, setSaved] = useState(false);
  if (organization.role !== "admin") return null;
  if (response.loading) return <section className="panel"><Loading/></section>;
  if (response.error || !response.data) return <section className="panel"><ErrorNotice error={response.error}/><button onClick={refresh}>{text("reloadMailboxSettings")}</button></section>;
  return <MailboxForm key={response.data.version} mailbox={response.data} path={path} saved={saved} onSaved={() => {setSaved(true); refresh();}}/>;
}
function MailboxForm({mailbox, path, saved, onSaved}: {mailbox: Mailbox; path: string; saved: boolean; onSaved: () => void}) {
  const text = useTranslations("mailbox");
  const resultText = useTranslations("mailResults");
  const format = useFormatter();
  const {organization} = useWorkspace();
  const saveAction = useAction();
  const testAction = useAction();
  const pullAction = useAction();
  const [status, setStatus] = useState(mailbox);
  const [dirty, setDirty] = useState(false);
  const [senders, setSenders] = useState(mailbox.senders);
  const form = useRef<HTMLFormElement>(null);
  const [enabled, setEnabled] = useState(mailbox.polling_enabled);
  const [testResult, setTestResult] = useState<TestResult | null>(null);
  const [testedAt, setTestedAt] = useState<string | null>(null);
  const busy = saveAction.busy || testAction.busy || pullAction.busy;
  useEffect(() => {
    if (!status.queued && !status.running) return;
    let active = true;
    const timer = setInterval(() => {void api<Mailbox>(path).then(value => {if (active) {setStatus(value); if (!value.queued && !value.running) window.dispatchEvent(new Event("budget:mail-updated"));}}).catch(() => {});}, 3000);
    return () => {active = false; clearInterval(timer);};
  }, [path, status.queued, status.running]);
  const resultLabel = (result: string) => resultText.has(result as keyof typeof catalogs["zh-CN"]["mailResults"]) ? resultText(result as keyof typeof catalogs["zh-CN"]["mailResults"]) : resultText("connection_failed");
  const dateLabel = (value: string | null) => value ? format.dateTime(new Date(value), {dateStyle: "medium", timeStyle: "short", timeZone: organization.timezone}) : text("notYet");
  function credentials(data: FormData) {
    const code = String(data.get("authorization_code") ?? "").trim();
    return {email: data.get("email"), version: mailbox.version, ...(code ? {authorization_code: code} : {})};
  }
  return <section className="panel mailbox-panel"><div className="section-heading"><div><span className="eyebrow">MAILBOX CONNECTION</span><h3><Mail size={19}/>{text("qqMailboxSettings")}</h3><p>{text("managedByOrganizationAdministratorsUseASeparateAuthorizationCode")}</p></div><span className={`pill ${(testResult ? testResult.ok : mailbox.verification_result === "connected") ? "green" : ""}`}>{testResult ? resultLabel(testResult.result) : mailbox.configured ? resultLabel(mailbox.verification_result) : text("notConfigured")}</span></div>
    <form ref={form} onChange={() => setDirty(true)} onSubmit={event => {
      event.preventDefault(); const data = new FormData(event.currentTarget);
      void saveAction.run(async () => {
        await write(path, "PUT", {...credentials(data), polling_enabled: enabled,
          cron: data.get("cron"), since: data.get("since"),
          senders: senders.filter(value => value.address.trim() || value.note.trim())});
        onSaved();
      });
    }}>
      <div className="form-grid"><label>{text("qqEmailAddress")}<input name="email" type="email" required maxLength={254} defaultValue={mailbox.email} placeholder={text("yourAddressQqCom")} autoComplete="off"/></label><label>{text("imapAuthorizationCode")}<input name="authorization_code" type="password" required={!mailbox.configured} minLength={8} maxLength={256} placeholder={mailbox.configured ? text("encryptedCodeSavedLeaveBlankToKeepIt") : text("enableIMAPInQQMailSettingsToObtainA")} autoComplete="new-password"/></label></div>
      <p className="muted">{text("serverImapQqCom993TLSANewAddress")}</p>
      <div className="sync-settings"><h4>{text("pollingSettings")}</h4><label className="checkbox-label"><input type="checkbox" checked={enabled} disabled={busy} onChange={event => setEnabled(event.target.checked)}/>{text("enablePolling")}</label>
        <div className="form-grid"><label>{text("cronExpression")}<input name="cron" required maxLength={120} defaultValue={mailbox.cron} spellCheck={false}/><span className="muted">{text("cronHelp", {timezone: organization.timezone})}</span></label><label>{text("startDate")}<input name="since" type="date" required defaultValue={mailbox.since}/></label></div>
        <h4>{text("senderFilter")}</h4>
        {senders.map((sender, index) => <div className="sender-rule" key={index}>
          <label>{text("senderAddress")}<input type="email" required maxLength={254} value={sender.address} onChange={event => setSenders(values => values.map((item, position) => position === index ? {...item, address: event.target.value} : item))}/></label>
          <label>{text("senderNote")}<input maxLength={200} value={sender.note} onChange={event => setSenders(values => values.map((item, position) => position === index ? {...item, note: event.target.value} : item))}/></label>
          <button type="button" disabled={busy} aria-label={text("removeSender")} onClick={() => {setSenders(values => values.filter((_, position) => position !== index)); setDirty(true);}}>{text("removeSender")}</button>
        </div>)}
        <button type="button" disabled={busy || senders.length >= 50} onClick={() => {setSenders(values => [...values, {address: "", note: ""}]); setDirty(true);}}>{text("addSender")}</button><p className="muted">{text("senderHelp")}</p>
      </div>
      <div className="notice"><ShieldCheck size={18}/><span>{text("pollingHelp")}</span></div>
      <dl className="sync-status"><div><dt>{text("verifiedAt")}</dt><dd>{dateLabel(testResult ? testResult.ok ? testedAt : null : mailbox.verified_at)}</dd></div><div><dt>{text("lastPull")}</dt><dd>{dateLabel(status.last_run_at)}</dd></div><div><dt>{text("nextPull")}</dt><dd>{enabled ? dateLabel(status.next_run_at) : text("pollingOff")}</dd></div><div><dt>{text("lastResult")}</dt><dd>{resultLabel(status.last_result)}</dd></div><div><dt>{text("pendingParsing")}</dt><dd>{text("messageCount", {count: status.pending_messages})}</dd></div></dl>
      <p className="muted">{text("pullHelp")}</p>
      {(status.queued || status.running) && <p role="status">{text(status.running ? "pullRunning" : "pullQueued")}</p>}
      {testResult && <p className={`notice ${testResult.ok ? "" : "error"}`} role="status">{resultLabel(testResult.result)}</p>}
      {saved && <p role="status">{text("mailboxSettingsSaved")}</p>}<ErrorNotice error={saveAction.error || testAction.error || pullAction.error}/>
      <div className="form-actions"><button type="button" disabled={busy || dirty || !mailbox.configured || !mailbox.senders.length || status.queued || status.running} onClick={() => {
        void pullAction.run(async () => {setStatus(await write<Mailbox>(`${path}/pull`, "POST", {version: mailbox.version}));});
      }}>{text("pullNow")}</button><button type="button" disabled={busy} onClick={() => {
        const node = form.current!;
        const email = node.elements.namedItem("email") as HTMLInputElement;
        const code = node.elements.namedItem("authorization_code") as HTMLInputElement;
        if (!email.reportValidity() || !code.reportValidity()) return;
        setTestResult(null);
        void testAction.run(async () => {
          const result = await write<TestResult>(`${path}/test`, "POST", credentials(new FormData(node)));
          setTestResult(result); setTestedAt(result.ok ? new Date().toISOString() : null);
        });
      }}><PlugZap size={16}/>{testAction.busy ? text("testingConnection") : text("testConnection")}</button><button className="primary" disabled={busy}>{saveAction.busy ? text("saving") : text("saveMailboxSettings")}</button></div>
    </form></section>;
}
