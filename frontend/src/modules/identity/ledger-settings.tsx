"use client";
import {useState} from "react";
import {useTranslations} from "next-intl";
import {useWorkspace} from "@/shared/context";
import {useAction} from "@/shared/hooks";
import {write} from "@/shared/api";
import {ErrorNotice} from "@/shared/ui";

export function LedgerSettings({children}: {children: React.ReactNode}) {
 const text=useTranslations("ledger");
 const {organization,refreshOrganizations,navigate}=useWorkspace();
 const [name,setName]=useState(organization.name);
 const [email,setEmail]=useState("");
 const [confirmation,setConfirmation]=useState("");
 const [link,setLink]=useState("");
 const rename=useAction(),invite=useAction(),remove=useAction();
 return <><section className="panel"><h3>{text("info")}</h3><form className="ledger-settings-form" onSubmit={event=>{event.preventDefault();void rename.run(async()=>{await write(`/organizations/${organization.id}`,"PUT",{name});refreshOrganizations();});}}><label>{text("name")}<input required maxLength={120} value={name} onChange={event=>setName(event.target.value)}/></label><ErrorNotice error={rename.error}/><button className="primary" disabled={rename.busy || !name.trim() || name===organization.name}>{text("save")}</button></form></section>
 <section className="panel"><h3>{text("invite")}</h3><p className="muted">{text("inviteHelp")}</p><form className="ledger-settings-form" onSubmit={event=>{event.preventDefault();void invite.run(async()=>{const result=await write<{token:string}>(`/organizations/${organization.id}/invitations`,"POST",{email});setLink(`${window.location.origin}/?invite=${encodeURIComponent(result.token)}`);});}}><label>{text("email")}<input type="email" required value={email} onChange={event=>{setEmail(event.target.value);setLink("");}}/></label><ErrorNotice error={invite.error}/><button disabled={invite.busy}>{text("createInvite")}</button></form>{link && <label className="ledger-invite-link">{text("link")}<input readOnly value={link} onFocus={event=>event.target.select()}/><small>{text("copyHelp")}</small></label>}</section>
 {children}<section className="panel ledger-danger"><h3>{text("delete")}</h3><p>{text("deleteHelp",{name:organization.name})}</p><form className="ledger-settings-form" onSubmit={event=>{event.preventDefault();void remove.run(async()=>{await write(`/organizations/${organization.id}`,"DELETE",{confirmation});navigate("analysis");refreshOrganizations();});}}><label>{text("confirmation")}<input autoComplete="off" value={confirmation} onChange={event=>setConfirmation(event.target.value)}/></label><ErrorNotice error={remove.error}/><button className="danger" disabled={remove.busy || confirmation!==organization.name}>{text("delete")}</button></form></section></>;
}
