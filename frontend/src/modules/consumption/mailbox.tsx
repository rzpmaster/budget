"use client";
import {useFormatter, useTranslations} from "next-intl";
import {Mail, ShieldCheck, PlugZap} from "lucide-react";
import {catalogs} from "@/i18n/catalogs";
import {useWorkspace} from "@/shared/context";
import {useAction, useLoad} from "@/shared/hooks";
import {write} from "@/shared/api";
import {ErrorNotice, Loading} from "@/shared/ui";
import {useRef, useState} from "react";

interface Mailbox {
  email: string; configured: boolean; version: number; polling_enabled: boolean;
  interval_minutes: number; senders: string[]; since: string;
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
  const form = useRef<HTMLFormElement>(null);
  const [enabled, setEnabled] = useState(mailbox.polling_enabled);
  const [testResult, setTestResult] = useState<TestResult | null>(null);
  const [testedAt, setTestedAt] = useState<string | null>(null);
  const busy = saveAction.busy || testAction.busy;
  const resultLabel = (result: string) => resultText.has(result as keyof typeof catalogs["zh-CN"]["mailResults"]) ? resultText(result as keyof typeof catalogs["zh-CN"]["mailResults"]) : resultText("connection_failed");
  const dateLabel = (value: string | null) => value ? format.dateTime(new Date(value), {dateStyle: "medium", timeStyle: "short", timeZone: organization.timezone}) : text("notYet");
  function credentials(data: FormData) {
    const code = String(data.get("authorization_code") ?? "").trim();
    return {email: data.get("email"), version: mailbox.version, ...(code ? {authorization_code: code} : {})};
  }
  return <section className="panel mailbox-panel"><div className="section-heading"><div><span className="eyebrow">MAILBOX CONNECTION</span><h3><Mail size={19}/>{text("qqMailboxSettings")}</h3><p>{text("managedByOrganizationAdministratorsUseASeparateAuthorizationCode")}</p></div><span className={`pill ${(testResult ? testResult.ok : mailbox.verification_result === "connected") ? "green" : ""}`}>{testResult ? resultLabel(testResult.result) : mailbox.configured ? resultLabel(mailbox.verification_result) : text("notConfigured")}</span></div>
    <form ref={form} onSubmit={event => {
      event.preventDefault(); const data = new FormData(event.currentTarget);
      void saveAction.run(async () => {
        await write(path, "PUT", {...credentials(data), polling_enabled: enabled,
          interval_minutes: Number(data.get("interval_minutes")), since: data.get("since"),
          senders: String(data.get("senders") ?? "").split(/[\n,;]+/).map(value => value.trim()).filter(Boolean)});
        onSaved();
      });
    }}>
      <div className="form-grid"><label>{text("qqEmailAddress")}<input name="email" type="email" required maxLength={254} defaultValue={mailbox.email} placeholder={text("yourAddressQqCom")} autoComplete="off"/></label><label>{text("imapAuthorizationCode")}<input name="authorization_code" type="password" required={!mailbox.configured} minLength={8} maxLength={256} placeholder={mailbox.configured ? text("encryptedCodeSavedLeaveBlankToKeepIt") : text("enableIMAPInQQMailSettingsToObtainA")} autoComplete="new-password"/></label></div>
      <p className="muted">{text("serverImapQqCom993TLSANewAddress")}</p>
      <div className="sync-settings"><h4>{text("pollingSettings")}</h4><label className="checkbox-label"><input type="checkbox" checked={enabled} disabled={busy} onChange={event => setEnabled(event.target.checked)}/>{text("enablePolling")}</label>
        <div className="form-grid"><label>{text("pollingInterval")}<input name="interval_minutes" type="number" min={5} max={1440} required defaultValue={mailbox.interval_minutes}/></label><label>{text("startDate")}<input name="since" type="date" required defaultValue={mailbox.since}/></label></div>
        <label>{text("senderFilter")}<textarea name="senders" rows={3} maxLength={13000} required={enabled} defaultValue={mailbox.senders.join("\n")} placeholder={text("senderPlaceholder")}/></label><p className="muted">{text("senderHelp")}</p>
      </div>
      <div className="notice"><ShieldCheck size={18}/><span>{text("pollingHelp")}</span></div>
      <dl className="sync-status"><div><dt>{text("verifiedAt")}</dt><dd>{dateLabel(testResult ? testResult.ok ? testedAt : null : mailbox.verified_at)}</dd></div><div><dt>{text("lastPull")}</dt><dd>{dateLabel(mailbox.last_run_at)}</dd></div><div><dt>{text("nextPull")}</dt><dd>{enabled ? dateLabel(mailbox.next_run_at) : text("pollingOff")}</dd></div><div><dt>{text("lastResult")}</dt><dd>{resultLabel(mailbox.last_result)}</dd></div><div><dt>{text("pendingParsing")}</dt><dd>{text("messageCount", {count: mailbox.pending_messages})}</dd></div></dl>
      {testResult && <p className={`notice ${testResult.ok ? "" : "error"}`} role="status">{resultLabel(testResult.result)}</p>}
      {saved && <p role="status">{text("mailboxSettingsSaved")}</p>}<ErrorNotice error={saveAction.error || testAction.error}/>
      <div className="form-actions"><button type="button" disabled={busy} onClick={() => {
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
