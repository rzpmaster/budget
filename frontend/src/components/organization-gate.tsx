"use client";
import {useEffect,useState} from 'react';
import {api} from '@/lib/api';
import { OrganizationContext } from './organization-menu';
import './organization-menu.css';

export function OrganizationGate({children,onLogout}:{children:React.ReactNode;onLogout:()=>void}){
  const [items,setItems]=useState<Awaited<ReturnType<typeof api.organizations>>>([]);
  const [selected,setSelected]=useState('');
  const [loading,setLoading]=useState(true);
  const [manage,setManage]=useState(false);
  const [name,setName]=useState('');
  const [token,setToken]=useState('');
  const [email,setEmail]=useState('');
  const [issued,setIssued]=useState('');
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  function choose(id:string){sessionStorage.setItem('organization',id);setSelected(id);setIssued('');}
  async function load(){const orgs=await api.organizations();setItems(orgs);const stored=sessionStorage.getItem('organization');choose(orgs.find(o=>o.id===stored)?.id??orgs[0]?.id??'');}
  useEffect(()=>{let active=true;api.organizations().then(orgs=>{if(!active)return;setItems(orgs);const stored=sessionStorage.getItem('organization');choose(orgs.find(o=>o.id===stored)?.id??orgs[0]?.id??'');}).catch(()=>{if(active)setError('组织读取失败，请刷新重试');}).finally(()=>{if(active)setLoading(false);});return()=>{active=false;};},[]);
  async function run(action:()=>Promise<void>){setBusy(true);setError('');try{await action();}catch(e){setError(e instanceof Error?e.message:'操作失败');}finally{setBusy(false);}}
  if(loading)return <main className="account-screen">正在加载组织…</main>;
  const current=items.find(o=>o.id===selected);
  return <OrganizationContext.Provider value={{items,selected,busy,choose,manage:()=>setManage(true),logout:()=>void run(async()=>{await api.logout();sessionStorage.removeItem('organization');onLogout();})}}>{error&&<p className="organization-error" role="alert">{error}</p>}{!selected||manage?<main className="account-screen"><section className="modal account-card">{selected?<button className="organization-back" onClick={()=>setManage(false)}>← 返回账本</button>:<button className="organization-back" disabled={busy} onClick={()=>void run(async()=>{await api.logout();onLogout();})}>退出登录</button>}<p className="eyebrow">YOUR SHARED SPACE</p><h1>{selected?'家庭与组织':'创建你的第一个账本'}</h1><p>创建者是该组织管理员。你也可以接受邀请加入。</p><form onSubmit={e=>{e.preventDefault();void run(async()=>{const org=await api.createOrganization(name);await load();choose(org.id);setManage(false);setName('');});}}><label>家庭或组织名称<input required maxLength={120} value={name} onChange={e=>setName(e.target.value)}/></label><button className="primary-button" disabled={busy}>创建家庭 / 组织</button></form><hr/><form onSubmit={e=>{e.preventDefault();void run(async()=>{await api.acceptInvite(token);await load();setManage(false);setToken('');});}}><label>邀请码<input required value={token} onChange={e=>setToken(e.target.value)} placeholder="粘贴管理员提供的邀请码"/></label><button disabled={busy}>接受邀请</button></form>{current?.role==='admin'&&<form onSubmit={e=>{e.preventDefault();void run(async()=>{setIssued((await api.invite(email)).token);});}}><hr/><label>邀请成员加入「{current.name}」<input required type="email" value={email} onChange={e=>setEmail(e.target.value)} placeholder="受邀人的注册邮箱"/></label><button disabled={busy}>生成邀请码</button>{issued&&<p>请私下发给受邀人，7 天内有效：<code className="invitation-code">{issued}</code></p>}</form>}</section></main>:<div key={selected}>{children}</div>}</OrganizationContext.Provider>;
}
