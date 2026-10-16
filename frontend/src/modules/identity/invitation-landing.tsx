"use client";
import {useTranslations} from "next-intl";
import {useAction} from "@/shared/hooks";
import {write} from "@/shared/api";
import {ErrorNotice} from "@/shared/ui";
export function InvitationLanding({token,email,onAccepted,onCancel}:{token:string;email:string;onAccepted:(id:string)=>void;onCancel:()=>void}) {
 const text=useTranslations("ledger");const action=useAction();
 return <main className="auth-screen"><section className="auth-card"><h2>{text("acceptTitle")}</h2><p>{text("acceptHelp",{email})}</p><ErrorNotice error={action.error}/><div className="form-actions"><button disabled={action.busy} onClick={onCancel}>{text("cancel")}</button><button className="primary" disabled={action.busy} onClick={()=>void action.run(async()=>{const result=await write<{organization_id:string}>("/invitations/accept","POST",{token});onAccepted(result.organization_id);})}>{text("accept")}</button></div></section></main>;
}
