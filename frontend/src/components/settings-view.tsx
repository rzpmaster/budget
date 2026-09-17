"use client";
import { useEffect, useState } from 'react';
import { api, type ApiCategory } from '@/lib/api';

export function SettingsView(){
  const [categories,setCategories]=useState<ApiCategory[]>([]);
  const [logs,setLogs]=useState<Awaited<ReturnType<typeof api.audit>>>([]);
  const [name,setName]=useState('');
  const [error,setError]=useState('');
  const [saving,setSaving]=useState(false);
  useEffect(()=>{Promise.all([api.categories(),api.audit()]).then(([cats,events])=>{setCategories(cats);setLogs(events);}).catch(()=>setError('设置读取失败'));},[]);
  async function add(event:React.FormEvent){event.preventDefault();setSaving(true);try{await api.createCategory(name.trim());setCategories(await api.categories());setName('');setError('');}catch(e){setError(e instanceof Error?e.message:'保存失败');}finally{setSaving(false);}}
  return <main className="main"><header className="topbar"><div><p className="eyebrow">SETTINGS</p><h1>分类与变更记录</h1></div></header>{error&&<p role="alert">{error}</p>}<section className="section-block"><h2>消费分类</h2><p>{categories.map(c=>c.name).join(' · ')}</p><form onSubmit={add}><label>新分类 <input required maxLength={80} value={name} onChange={e=>setName(e.target.value)}/></label><button disabled={saving}>添加分类</button></form></section><section className="section-block"><h2>最近变更记录</h2>{logs.length===0?<p>暂无变更记录。</p>:logs.map(log=><details key={log.id}><summary>{new Date(log.created_at+'Z').toLocaleString('zh-CN')} · {log.action}</summary><p>修改前</p><pre style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{log.before_json}</pre><p>修改后</p><pre style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{log.after_json}</pre></details>)}</section></main>;
}
