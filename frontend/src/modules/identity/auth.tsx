"use client";
import { useEffect, useState } from "react";
import { ArrowRight, Layers3 } from "lucide-react";
import { api, ApiError, write } from "@/shared/api";
import { useAction } from "@/shared/hooks";
import { ErrorNotice, Loading } from "@/shared/ui";
import type { User } from "@/shared/types";

export function Auth({children}: {children: (user: User, logout: () => void) => React.ReactNode}) {
  const [user, setUser] = useState<User | null>();
  const [connectionError, setConnectionError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    api<User>("/auth/me", {signal: controller.signal}).then(value => { setUser(value); setConnectionError(""); }).catch(error => {
      if (controller.signal.aborted) return;
      if (error instanceof ApiError && error.status === 401) setUser(null);
      else setConnectionError(error instanceof Error ? error.message : "连接失败");
    });
    const unauthorized = () => setUser(null);
    window.addEventListener("budget:unauthorized", unauthorized);
    return () => { controller.abort(); window.removeEventListener("budget:unauthorized", unauthorized); };
  }, [attempt]);
  if (connectionError) return <main className="auth-screen"><section className="auth-card"><h1>暂时无法连接账本</h1><ErrorNotice error={connectionError}/><button onClick={() => { setConnectionError(""); setAttempt(value => value + 1); }}>重新连接</button></section></main>;
  if (user === undefined) return <main className="auth-screen"><Loading/></main>;
  if (user) return children(user, () => setUser(null));
  return <Login onSuccess={setUser}/>;
}

function Login({onSuccess}: {onSuccess: (user: User) => void}) {
  const [register, setRegister] = useState(false);
  const action = useAction();
  return <main className="auth-screen"><div className="auth-decoration" aria-hidden="true">予</div><section className="auth-card"><div className="brand"><span className="brand-symbol"><Layers3 size={21}/></span><b>予算</b><small>YUSUAN</small></div><p className="eyebrow">A LITTLE CLARITY, EVERY DAY</p><h1>{register ? "从你的第一本账开始。" : "把日子，过得有数。"}</h1><p className="muted">记录已经发生的，安排值得投入的。<br/>你的预算与消费，各有清楚的去处。</p><form onSubmit={event => { event.preventDefault(); const data = new FormData(event.currentTarget); void action.run(async () => onSuccess(await write<User>(`/auth/${register ? "register" : "login"}`, "POST", {email: data.get("email"), password: data.get("password")}))); }}><label>邮箱<input name="email" type="email" autoComplete="username" required placeholder="you@example.com"/></label><label>密码<input name="password" type="password" minLength={12} maxLength={200} required autoComplete={register ? "new-password" : "current-password"} placeholder="至少 12 个字符"/></label><ErrorNotice error={action.error}/><button className="primary wide" disabled={action.busy}>{action.busy ? "正在连接…" : register ? "创建账号" : "进入账本"}<ArrowRight size={17}/></button></form><button className="text-button" disabled={action.busy} onClick={() => { setRegister(value => !value); action.clear(); }}>{register ? "已有账号？登录" : "第一次来？创建账号"}</button><small className="auth-note">一个账号，可以管理多个家庭或组织。</small></section></main>;
}
