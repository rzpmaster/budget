"use client";
import {useTranslations} from "next-intl";
import { Mail, ShieldCheck } from "lucide-react";
import { useWorkspace } from "@/shared/context";
import { useAction, useLoad } from "@/shared/hooks";
import { write } from "@/shared/api";
import { ErrorNotice, Loading } from "@/shared/ui";
import { useState } from "react";
interface Mailbox {
    email: string;
    configured: boolean;
    version: number;
    host: string;
    port: number;
}
export function MailboxSettings() {
    const text = useTranslations("mailbox");
    const { organization, revision, refresh } = useWorkspace();
    const path = `/organizations/${organization.id}/mailbox`;
    const response = useLoad<Mailbox>(path, revision);
    const action = useAction();
    const [saved, setSaved] = useState(false);
    if (organization.role !== "admin")
        return null;
    if (response.loading)
        return <section className="panel"><Loading /></section>;
    if (response.error || !response.data)
        return <section className="panel"><ErrorNotice error={response.error}/><button onClick={refresh}>{text("reloadMailboxSettings")}</button></section>;
    const mailbox = response.data;
    return <section className="panel mailbox-panel"><div className="section-heading"><div><span className="eyebrow">MAILBOX CONNECTION</span><h3><Mail size={19}/>{text("qqMailboxSettings")}</h3><p>{text("managedByOrganizationAdministratorsUseASeparateAuthorizationCode")}</p></div><span className="pill">{mailbox.configured ? text("savedConnectionNotVerified") : text("notConfigured")}</span></div><form key={mailbox.version} onSubmit={event => {
            event.preventDefault();
            const form = event.currentTarget;
            const data = new FormData(form);
            const code = String(data.get("authorization_code") ?? "").trim();
            void action.run(async () => { await write(path, "PUT", { email: data.get("email"), version: mailbox.version, ...(code ? { authorization_code: code } : {}) }); form.reset(); setSaved(true); refresh(); });
        }}><div className="form-grid"><label>{text("qqEmailAddress")}<input name="email" type="email" required maxLength={254} defaultValue={mailbox.email} placeholder={text("yourAddressQqCom")} autoComplete="off"/></label><label>{text("imapAuthorizationCode")}<input name="authorization_code" type="password" required={!mailbox.configured} minLength={8} maxLength={256} placeholder={mailbox.configured ? text("encryptedCodeSavedLeaveBlankToKeepIt") : text("enableIMAPInQQMailSettingsToObtainA")} autoComplete="new-password"/></label></div><p className="muted">{text("serverImapQqCom993TLSANewAddress")}</p><div className="notice"><ShieldCheck size={18}/><span>{text("settingsAreSavedWithEncryptionConnectionTestingMailSync")}</span></div>{saved && <p role="status">{text("mailboxSettingsSaved")}</p>}<ErrorNotice error={action.error}/><div className="form-actions"><button className="primary" disabled={action.busy}>{action.busy ? text("saving") : text("saveMailboxSettings")}</button></div></form></section>;
}
