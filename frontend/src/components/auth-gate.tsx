"use client";

import { useEffect, useState } from 'react';
import { api } from '@/lib/api';
import { OrganizationGate } from './organization-gate';
import './auth.css';
import { useI18n } from '@/i18n';

export function AuthGate({children}:{children:React.ReactNode}) {
  const {t}=useI18n();
  const [ready,setReady]=useState(false);
  const [loading,setLoading]=useState(true);
  const [setup,setSetup]=useState(false);
  const [email,setEmail]=useState('');
  const [password,setPassword]=useState('');
  const [error,setError]=useState('');
  const [saving,setSaving]=useState(false);
  useEffect(()=>{api.me().then(()=>setReady(true)).catch(()=>{}).finally(()=>setLoading(false));},[]);
  async function submit(event:React.FormEvent){event.preventDefault();setSaving(true);setError('');try{await api.login(email,password,setup);setReady(true);}catch(e){setError(e instanceof Error?e.message:t('auth.loginError'));}finally{setSaving(false);}}
  if(loading)return <main className="account-screen">{t("auth.connecting")}</main>;
  if(ready)return <OrganizationGate onLogout={()=>setReady(false)}>{children}</OrganizationGate>;
  return <main className="account-screen"><form className="modal account-card" onSubmit={submit}><p className="eyebrow">{t("auth.product")}</p><h1>{t(setup?'auth.create':'auth.welcome')}</h1><p>{t("auth.intro")}</p><label>{t("auth.email")}<input required autoComplete="username" type="email" value={email} onChange={e=>setEmail(e.target.value)}/></label><label>{t("auth.password")}<input required minLength={12} maxLength={200} type="password" autoComplete={setup?'new-password':'current-password'} value={password} onChange={e=>setPassword(e.target.value)}/></label>{error&&<p role="alert">{error}</p>}<button className="primary-button" disabled={saving}>{t(saving?'auth.submitting':setup?'auth.register':'auth.login')}</button><button className="account-link" type="button" disabled={saving} onClick={()=>{setSetup(!setup);setError('');}}>{t(setup?'auth.hasAccount':'auth.noAccount')}</button></form></main>;
}
