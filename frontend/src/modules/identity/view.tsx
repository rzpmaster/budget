"use client";
import {useTranslations} from "next-intl";
import { useWorkspace } from "@/shared/context";
import { useAction, useLoad } from "@/shared/hooks";
import { ErrorNotice, Loading } from "@/shared/ui";
import { write } from "@/shared/api";
import type { Member } from "@/shared/types";
export function IdentityView() {
    const text = useTranslations("identity");
    const { organization } = useWorkspace();
    return <><div className="section-intro"><p>ORGANIZATION & ACCESS</p><h2>{text("aSharedLedgerClearPermissions")}</h2><span>{text("budgetsAndTransactionsBelongTo")}{organization.name}{text("andAreNotDividedByMember")}</span></div>{organization.role === "admin" ? <Members /> : <section className="panel"><h3>{text("yourOrganizationPermissions")}</h3><p>{text("youCanManageYourOwnTransactionsAndAddClassification")}<b>{organization.consumption_access === "edit" ? text("editableIncludingSoftDeletion") : text("readOnly")}</b>。</p><p className="muted">{text("administratorsManageBudgetsRestoreDeletedRecordsAndMaintainOrganization")}</p></section>}<div className="notice"><span>{text("emailInvitationsAndRuleManagementAreStillInDevelopment")}</span></div></>;
}
function Members() {
    const text = useTranslations("identity");
    const { organization, revision, refresh } = useWorkspace();
    const members = useLoad<Member[]>(`/organizations/${organization.id}/members`, revision);
    const action = useAction();
    return <section className="panel"><div className="section-heading"><div><h3>{text("membersAndTransactionPermissions")}</h3><p>{text("newMembersCanOnlyReadOthersTransactionsAdministratorsCan")}</p></div></div><ErrorNotice error={members.error || action.error}/>{members.loading ? <Loading /> : <div className="table-scroll"><table><thead><tr><th>{text("member")}</th><th>{text("role")}</th><th>{text("otherMembersTransactions")}</th></tr></thead><tbody>{members.data?.map(member => <tr key={member.user_id}><td>{member.email}</td><td>{member.role === "admin" ? text("administrator") : text("member")}</td><td>{member.role === "admin" ? <span className="muted">{text("fullAccess")}</span> : <select aria-label={text("transactionAccessForValue", { v0: member.email })} value={member.consumption_access} disabled={action.busy} onChange={event => { const access = event.target.value; void action.run(async () => { await write(`/organizations/${organization.id}/members/${member.user_id}/consumption-access`, "PUT", { consumption_access: access }); refresh(); }); }}><option value="read_only">{text("readOnly")}</option><option value="edit">{text("canEditAndSoftDelete")}</option></select>}</td></tr>)}</tbody></table></div>}</section>;
}
