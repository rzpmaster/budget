"use client";
import { useWorkspace } from "@/shared/context";
import { useAction, useLoad } from "@/shared/hooks";
import { ErrorNotice, Loading } from "@/shared/ui";
import { write } from "@/shared/api";
import type { Member } from "@/shared/types";

export function IdentityView() {
  const {organization} = useWorkspace();
  return <><div className="section-intro"><p>ORGANIZATION & ACCESS</p><h2>一起记账，各有权限。</h2><span>预算与消费统一归属「{organization.name}」，不按成员拆分金额。</span></div>{organization.role === "admin" ? <Members/> : <section className="panel"><h3>你的组织权限</h3><p>你可以记录并维护自己的消费、添加归类规则。对其他成员的消费：<b>{organization.consumption_access === "edit" ? "可修改（包括软删除）" : "只读"}</b>。</p><p className="muted">预算维护、恢复删除记录及组织设置由管理员负责。</p></section>}<div className="notice"><span>邮件邀请与规则管理仍在开发中，当前不提供这些操作入口。</span></div></>;
}
function Members() {
  const {organization, revision, refresh} = useWorkspace();
  const members = useLoad<Member[]>(`/organizations/${organization.id}/members`, revision);
  const action = useAction();
  return <section className="panel"><div className="section-heading"><div><h3>成员与消费权限</h3><p>新成员对他人消费默认只读，管理员可逐人开放修改权限。</p></div></div><ErrorNotice error={members.error || action.error}/>{members.loading ? <Loading/> : <div className="table-scroll"><table><thead><tr><th>成员</th><th>角色</th><th>他人消费权限</th></tr></thead><tbody>{members.data?.map(member => <tr key={member.user_id}><td>{member.email}</td><td>{member.role === "admin" ? "管理员" : "成员"}</td><td>{member.role === "admin" ? <span className="muted">完整权限</span> : <select aria-label={`${member.email} 的消费权限`} value={member.consumption_access} disabled={action.busy} onChange={event => { const access = event.target.value; void action.run(async () => { await write(`/organizations/${organization.id}/members/${member.user_id}/consumption-access`, "PUT", {consumption_access: access}); refresh(); }); }}><option value="read_only">只读</option><option value="edit">可修改（含软删除）</option></select>}</td></tr>)}</tbody></table></div>}</section>;
}
