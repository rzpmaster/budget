"use client";
import {useTranslations} from "next-intl";
import {catalogs, locales} from "@/i18n/catalogs";
import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowDownUp, BarChart3, BookOpen, ChevronLeft, ChevronRight, Layers3, LogOut, Mail, Plus, Receipt, Settings } from "lucide-react";
import { Auth } from "@/modules/identity/auth";
import {LedgerSwitcher} from "@/shared/ledger-switcher";
import {InvitationLanding} from "@/modules/identity/invitation-landing";
import { IdentityView } from "@/modules/identity/view";
import {AutomaticView} from "@/modules/consumption/automatic-view";
import { ConsumptionView } from "@/modules/consumption/view";
import { BudgetView } from "@/modules/budget/view";
import { DistributionView } from "@/modules/distribution/view";
import { AnalysisView } from "@/modules/analysis/view";
import { Preferences, usePreferences } from "@/shared/preferences";
import {TimezoneSettings} from "@/shared/timezone-settings";
import {UpdateCheck} from "@/shared/update-check";
import { Workspace, type Tab } from "@/shared/context";
import { useAction, useLoad } from "@/shared/hooks";
import { ErrorNotice, Loading, Modal } from "@/shared/ui";
import { write } from "@/shared/api";
import type { Organization, User } from "@/shared/types";
const navigation = [{ id: "analysis", icon: BarChart3, number: "01" }, { id: "consumption", icon: Receipt, number: "02" }, { id: "budget", icon: BookOpen, number: "03" }, { id: "distribution", icon: ArrowDownUp, number: "04" }, { id: "automatic", icon: Mail, number: "05" }] as const;
export function Application() { return <Preferences><Auth>{(user, logout) => <SignedIn key={user.id} user={user} logout={logout}/>}</Auth></Preferences>; }
function savedWorkspace(userId: string): {tab?: Tab; organizationId?: string; year?: number} {
    if (typeof window === "undefined") return {};
    try {
        const saved = JSON.parse(sessionStorage.getItem(`budget:workspace:${userId}`) ?? "{}");
        const tabs: string[] = [...navigation.map(item => item.id), "identity", "settings"];
        return {tab: tabs.includes(saved.tab) ? saved.tab : undefined,
            organizationId: typeof saved.organizationId === "string" ? saved.organizationId : undefined,
            year: Number.isInteger(saved.year) && saved.year >= 2000 && saved.year <= 2200 ? saved.year : undefined};
    } catch { return {}; }
}
function SignedIn({ user, logout }: {
    user: User;
    logout: () => void;
}) {
    const text = useTranslations("application");
    const [organizationRevision, setOrganizationRevision] = useState(0);
    const organizations = useLoad<Organization[]>("/organizations", organizationRevision);
    const [selectedId, setSelectedId] = useState(() => savedWorkspace(user.id).organizationId ?? "");
    const [creating, setCreating] = useState(false);
    const [invitation, setInvitation] = useState(() => typeof window === "undefined" ? null : new URLSearchParams(window.location.search).get("invite"));
    const [tab, setTab] = useState<Tab>(() => savedWorkspace(user.id).tab ?? "analysis");
    const [year, setYear] = useState(() => savedWorkspace(user.id).year ?? new Date().getFullYear());
    const [revision, setRevision] = useState(0);
    const action = useAction();
    const { t } = usePreferences();
    const organization = organizations.data?.find(item => item.id === selectedId) ?? organizations.data?.[0];
    useEffect(() => {
        if (!organization) return;
        try {sessionStorage.setItem(`budget:workspace:${user.id}`, JSON.stringify({tab, organizationId: organization.id, year}));} catch { /* Storage may be unavailable in private browsing. */ }
    }, [user.id, organization, tab, year]);
    const signOut = () => void action.run(async () => { await write("/auth/logout", "POST"); logout(); });
    const createForm = <form onSubmit={event => { event.preventDefault(); const name = new FormData(event.currentTarget).get("name"); void action.run(async () => { const created = await write<Organization>("/organizations", "POST", { name }); setSelectedId(created.id); setOrganizationRevision(value => value + 1); setCreating(false); }); }}><label>{text("householdOrOrganizationName")}<input name="name" required maxLength={120} placeholder={text("forExampleOurHome")} autoFocus/></label><p className="muted">{text("youWillBeTheAdministratorEachOrganizationHasIts")}</p><ErrorNotice error={action.error}/><button className="primary wide" disabled={action.busy}>{action.busy ? text("creating") : text("createLedger")}<Plus size={17}/></button></form>;
    const clearInvitation = () => {const url=new URL(window.location.href);url.searchParams.delete("invite");window.history.replaceState(null,"",url);setInvitation(null);};
    if (invitation) return <InvitationLanding token={invitation} email={user.email} onCancel={clearInvitation} onAccepted={id=>{clearInvitation();setSelectedId(id);setTab("analysis");setOrganizationRevision(value=>value+1);}}/>;
    if (organizations.loading)
        return <main className="auth-screen"><Loading /></main>;
    if (organizations.error)
        return <main className="auth-screen"><section className="auth-card"><ErrorNotice error={organizations.error}/><button onClick={() => setOrganizationRevision(value => value + 1)}>{text("retry")}</button><button onClick={signOut}>{text("signOut")}</button></section></main>;
    if (!organization)
        return <main className="auth-screen"><section className="auth-card"><p className="eyebrow">YOUR FIRST SHARED SPACE</p><h1>{text("aLittleSpaceForYourFinances")}</h1>{createForm}<button className="text-button" onClick={signOut}>{text("signOut")}</button></section></main>;
    return <Workspace.Provider value={{ organization, user, year, setYear, revision, refreshOrganizations: () => {setOrganizationRevision(value => value + 1); setRevision(value => value + 1);}, refresh: () => setRevision(value => value + 1), navigate: setTab }}><div className="app-shell"><aside className="sidebar"><Link className="brand" href="/" aria-label={text("yusuanHome")}><span className="brand-symbol"><Layers3 size={21}/></span><div><b>{text("yusuan")}</b><small>MAKE ROOM FOR LIFE</small></div></Link><div className="organization-switch"><span className="eyebrow">CURRENT LEDGER</span><LedgerSwitcher organizations={organizations.data ?? []} current={organization} onSelect={id=>{setSelectedId(id);setTab("analysis");}} onEdit={id=>{setSelectedId(id);setTab("identity");}}/><button className="text-button" onClick={() => { action.clear(); setCreating(true); }}><Plus size={14}/>{text("newLedger")}</button></div><nav aria-label={text("mainNavigation")}>{navigation.filter(item => item.id !== "automatic" || organization.role === "admin").map(item => <button key={item.id} className={`nav-link ${tab === item.id ? "active" : ""}`} aria-current={tab === item.id ? "page" : undefined} onClick={() => setTab(item.id)}><item.icon size={18}/><span>{t(item.id)}</span><small>{item.number}</small></button>)}</nav><div className="sidebar-foot"><button className={`nav-link ${tab === "settings" ? "active" : ""}`} onClick={() => setTab("settings")}><Settings size={18}/><span>{t("settings")}</span></button><div className="account"><span className="avatar">{user.email[0].toUpperCase()}</span><div><b>{user.email.split("@")[0]}</b><small>{organization.role === "admin" ? text("administrator") : text("member")}</small></div><button className="icon-button" onClick={signOut} disabled={action.busy} aria-label={t("logout")}><LogOut size={17}/></button></div></div></aside><div className="workspace"><header className="workspace-header"><div><span className="eyebrow">A YEAR, WELL CONSIDERED / {year}</span><h1>{t(tab)}</h1></div>{tab !== "settings" && tab !== "identity" && tab !== "automatic" && <div className="year-switch"><button disabled={year <= 2000} aria-label={text("previousYear")} onClick={() => setYear(year - 1)}><ChevronLeft size={17}/></button><strong>{year}</strong><button disabled={year >= 2200} aria-label={text("nextYear")} onClick={() => setYear(year + 1)}><ChevronRight size={17}/></button></div>}</header><main className="content" key={`${organization.id}:${tab === "automatic" ? "all-years" : year}:${tab}`}><ErrorNotice error={action.error}/>{tab === "analysis" ? <AnalysisView /> : tab === "consumption" ? <ConsumptionView /> : tab === "automatic" ? (organization.role === "admin" ? <AutomaticView/> : <ConsumptionView/>) : tab === "budget" ? <BudgetView /> : tab === "distribution" ? <DistributionView /> : tab === "identity" ? (organization.role === "admin" ? <IdentityView /> : <AnalysisView />) : <PreferenceView />}</main><footer className="workspace-footer"><span>{text("yusuanALittlePlanningALittleMoreEase")}</span><span>{organization.name} · {organization.currency}</span></footer></div></div>{creating && <Modal title={text("createANewLedger")} onClose={() => setCreating(false)} busy={action.busy}>{createForm}</Modal>}</Workspace.Provider>;
}
function PreferenceView() {
    const text = useTranslations("application");
    const { language, theme, setLanguage, setTheme, t } = usePreferences();
    return <><div className="section-intro"><p>PERSONAL PREFERENCES</p><h2>{t("settings")}</h2><span>{t("local")}</span></div><section className="panel preference-panel"><h3>{t("theme")}</h3><div className="choice-grid">{(["light", "dark", "system"] as const).map(value => <button key={value} aria-pressed={theme === value} className={theme === value ? "chosen" : ""} onClick={() => setTheme(value)}><span className={`theme-preview ${value}`}/><b>{t(value)}</b></button>)}</div><h3>{t("language")}</h3><div className="segmented">{locales.map(locale => <button key={locale} aria-pressed={language === locale} onClick={() => setLanguage(locale)}>{catalogs[locale].languageName}</button>)}</div><p className="muted">{text("chooseTheLanguageUsedThroughoutTheInterface")}</p><TimezoneSettings/><UpdateCheck/></section></>;
}
