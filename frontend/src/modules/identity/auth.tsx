"use client";
import {useTranslations} from "next-intl";
import { useEffect, useState } from "react";
import { ArrowRight, Layers3 } from "lucide-react";
import { api, ApiError, write } from "@/shared/api";
import { useAction } from "@/shared/hooks";
import { ErrorNotice, Loading } from "@/shared/ui";
import type { User } from "@/shared/types";
export function Auth({ children }: {
    children: (user: User, logout: () => void) => React.ReactNode;
}) {
    const text = useTranslations("auth");
    const [user, setUser] = useState<User | null>();
    const [connectionError, setConnectionError] = useState("");
    const [attempt, setAttempt] = useState(0);
    useEffect(() => {
        const controller = new AbortController();
        api<User>("/auth/me", { signal: controller.signal }).then(value => { setUser(value); setConnectionError(""); }).catch(error => {
            if (controller.signal.aborted)
                return;
            if (error instanceof ApiError && error.status === 401)
                setUser(null);
            else
                setConnectionError(error instanceof Error ? error.message : text("connectionFailed"));
        });
        const unauthorized = () => setUser(null);
        window.addEventListener("budget:unauthorized", unauthorized);
        return () => { controller.abort(); window.removeEventListener("budget:unauthorized", unauthorized); };
    }, [attempt, text]);
    if (connectionError)
        return <main className="auth-screen"><section className="auth-card"><h1>{text("unableToConnectToYourLedger")}</h1><ErrorNotice error={connectionError}/><button onClick={() => { setConnectionError(""); setAttempt(value => value + 1); }}>{text("reconnect")}</button></section></main>;
    if (user === undefined)
        return <main className="auth-screen"><Loading /></main>;
    if (user)
        return children(user, () => setUser(null));
    return <Login onSuccess={setUser}/>;
}
function Login({ onSuccess }: {
    onSuccess: (user: User) => void;
}) {
    const text = useTranslations("auth");
    const [register, setRegister] = useState(false);
    const action = useAction();
    return <main className="auth-screen"><div className="auth-decoration" aria-hidden="true">{text("y")}</div><section className="auth-card"><div className="brand"><span className="brand-symbol"><Layers3 size={21}/></span><b>{text("yusuan")}</b><small>YUSUAN</small></div><p className="eyebrow">A LITTLE CLARITY, EVERY DAY</p><h1>{register ? text("startWithYourFirstLedger") : text("makeRoomForAClearerDay")}</h1><p className="muted">{text("recordWhatHappenedPlanForWhatMatters")}<br />{text("keepYourPlansAndSpendingInView")}</p><form onSubmit={event => { event.preventDefault(); const data = new FormData(event.currentTarget); void action.run(async () => onSuccess(await write<User>(`/auth/${register ? "register" : "login"}`, "POST", { email: data.get("email"), password: data.get("password") }))); }}><label>{text("email")}<input name="email" type="email" autoComplete="username" required placeholder="you@example.com"/></label><label>{text("password")}<input name="password" type="password" minLength={12} maxLength={200} required autoComplete={register ? "new-password" : "current-password"} placeholder={text("atLeast12Characters")}/></label><ErrorNotice error={action.error}/><button className="primary wide" disabled={action.busy}>{action.busy ? text("connecting") : register ? text("createAccount") : text("openLedger")}<ArrowRight size={17}/></button></form><button className="text-button" disabled={action.busy} onClick={() => { setRegister(value => !value); action.clear(); }}>{register ? text("alreadyHaveAnAccountSignIn") : text("newHereCreateAnAccount")}</button><small className="auth-note">{text("oneAccountCanManageSeveralHouseholdsOrOrganizations")}</small></section></main>;
}
