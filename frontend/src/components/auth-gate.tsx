"use client";

import { useEffect, useState } from 'react';
import { api } from '@/lib/api';
import { OrganizationGate } from './organization-gate';
import './auth.css';

export function AuthGate({children}:{children:React.ReactNode}) {
  const [ready,setReady]=useState(false);
  const [loading,setLoading]=useState(true);
  const [setup,setSetup]=useState(false);
  const [email,setEmail]=useState('');
  const [password,setPassword]=useState('');
  const [error,setError]=useState('');
  const [saving,setSaving]=useState(false);
  useEffect(()=>{api.me().then(()=>setReady(true)).catch(()=>{}).finally(()=>setLoading(false));},[]);
  async function submit(event:React.FormEvent){event.preventDefault();setSaving(true);setError('');try{await api.login(email,password,setup);setReady(true);}catch(e){setError(e instanceof Error?e.message:'登录失败');}finally{setSaving(false);}}
  if(loading)return <main className="account-screen">正在连接账本…</main>;
  if(ready)return <OrganizationGate onLogout={()=>setReady(false)}>{children}</OrganizationGate>;
  return <main className="account-screen"><form className="modal account-card" onSubmit={submit}><p className="eyebrow">予算 · 家庭预算工作台</p><h1>{setup?'创建网站账号':'欢迎回来'}</h1><p>一个账号，管理你的家庭与组织账本。</p><label>登录邮箱<input required autoComplete="username" type="email" value={email} onChange={e=>setEmail(e.target.value)}/></label><label>密码（至少 12 位）<input required minLength={12} maxLength={200} type="password" autoComplete={setup?'new-password':'current-password'} value={password} onChange={e=>setPassword(e.target.value)}/></label>{error&&<p role="alert">{error}</p>}<button className="primary-button" disabled={saving}>{saving?'提交中…':setup?'注册账号':'登录'}</button><button className="account-link" type="button" disabled={saving} onClick={()=>{setSetup(!setup);setError('');}}>{setup?'已有账号？去登录':'还没有账号？注册'}</button></form></main>;
}
