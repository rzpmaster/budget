"use client";

import { createContext, useContext, useEffect, useRef, useState } from 'react';
import { Building2, Check, ChevronUp, LogOut, Plus, UserRound, Users } from 'lucide-react';

type Organization = {id:string;name:string;role:string};
export const OrganizationContext = createContext<{
  items:Organization[];selected:string;busy:boolean;choose:(id:string)=>void;
  manage:()=>void;logout:()=>void;
} | null>(null);

export function OrganizationMenu(){
  const context=useContext(OrganizationContext);
  const [open,setOpen]=useState<'organization'|'account'|null>(null);
  const root=useRef<HTMLDivElement>(null);
  useEffect(()=>{
    function close(event:PointerEvent){if(!root.current?.contains(event.target as Node))setOpen(null);}
    function escape(event:KeyboardEvent){if(event.key==='Escape'){setOpen(null);root.current?.querySelector<HTMLButtonElement>('[aria-expanded="true"]')?.focus();}}
    document.addEventListener('pointerdown',close);document.addEventListener('keydown',escape);
    return()=>{document.removeEventListener('pointerdown',close);document.removeEventListener('keydown',escape);};
  },[]);
  if(!context)return null;
  const current=context.items.find(item=>item.id===context.selected);
  return <div className="organization-control" ref={root}>
    <button className="organization-trigger" aria-expanded={open==='organization'} onClick={()=>setOpen(open==='organization'?null:'organization')}>
      <span className="organization-symbol"><Building2 size={18}/></span><span className="organization-label"><strong>{current?.name??'选择账本'}</strong><small>{current?.role==='admin'?'管理员':'成员'} · 家庭 / 组织</small></span><ChevronUp size={14}/>
    </button>
    {open==='organization'&&<div className="organization-popover" aria-label="组织切换"><p>切换账本</p><div className="organization-options">{context.items.map(item=><button key={item.id} disabled={context.busy} onClick={()=>{context.choose(item.id);setOpen(null);}}><span>{item.name}</span>{item.id===context.selected&&<Check size={15}/>}</button>)}</div><div className="organization-menu-actions"><button onClick={()=>{context.manage();setOpen(null);}}><Plus size={15}/>创建或加入组织</button>{current?.role==='admin'&&<button onClick={()=>{context.manage();setOpen(null);}}><Users size={15}/>邀请成员</button>}</div></div>}
    <button className="account-trigger" aria-expanded={open==='account'} onClick={()=>setOpen(open==='account'?null:'account')}><UserRound size={15}/><span>我的账号</span><span>···</span></button>
    {open==='account'&&<div className="organization-popover account-popover"><p>账号</p><button disabled={context.busy} onClick={context.logout}><LogOut size={15}/>退出登录</button></div>}
  </div>;
}
