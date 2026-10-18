"use client";
import {useEffect, useId, useRef, useState} from "react";
import {useTranslations} from "next-intl";
import {useWorkspace} from "./context";
import {useAction, useLoad} from "./hooks";
import {write} from "./api";
import {ErrorNotice} from "./ui";

export function TimezoneSettings() {
  const {organization, user} = useWorkspace();
  return <TimezoneForm key={`${user.id}:${organization.id}`}/>;
}
function TimezoneForm() {
  const text = useTranslations("timezone");
  const {organization, refreshOrganizations} = useWorkspace();
  const [zone, setZone] = useState(organization.timezone || "Asia/Shanghai");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [saved, setSaved] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const id = useId();
  const action = useAction();
  const options = useLoad<string[]>(organization.role === "admin" ? `/organizations/${organization.id}/timezones` : null);
  const zones = Array.from(new Set([organization.timezone, "Asia/Shanghai", ...(options.data ?? [])]));
  const matches = zones.filter(value => value.toLowerCase().includes(zone.trim().toLowerCase()));
  useEffect(() => () => {if (timer.current) clearTimeout(timer.current);}, []);
  function save(value: string) {
    if (timer.current) clearTimeout(timer.current);
    if (!zones.includes(value) || value === organization.timezone || action.busy) return;
    void action.run(async () => {
      await write(`/organizations/${organization.id}/timezone`, "PUT", {timezone: value});
      setSaved(true); refreshOrganizations();
    });
  }
  function choose(value: string) {setZone(value); setOpen(false); setActive(-1); save(value);}
  return <section className="timezone-settings"><h3>{text("title")}</h3><p className="muted">{text("help")}</p>{organization.role === "admin" ? <>
    <div className="timezone-combobox" onBlur={event => {if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);}}>
      <label htmlFor={id}>{text("label")}</label><input id={id} role="combobox" aria-autocomplete="list" aria-expanded={open} aria-controls={`${id}-list`} aria-activedescendant={open && active >= 0 && matches[active] ? `${id}-option-${active}` : undefined} autoComplete="off" spellCheck={false} value={zone} disabled={action.busy} placeholder={text("search")} onFocus={() => {setOpen(true); setActive(-1);}} onChange={event => {
        const value = event.target.value; setZone(value); setOpen(true); setActive(-1); setSaved(false);
        if (timer.current) clearTimeout(timer.current);
        if (zones.includes(value.trim())) timer.current = setTimeout(() => {setZone(value.trim()); setOpen(false); save(value.trim());}, 500);
      }} onKeyDown={event => {
        if (event.key === "ArrowDown" || event.key === "ArrowUp") {event.preventDefault(); setOpen(true); setActive(value => event.key === "ArrowDown" ? Math.min(value + 1, matches.length - 1) : Math.max(0, value - 1));}
        else if (event.key === "Enter") {event.preventDefault(); if (matches[active]) choose(matches[active]); else if (zones.includes(zone.trim())) choose(zone.trim());}
        else if (event.key === "Escape") {setOpen(false); setActive(-1);}
      }}/>
      {open && <div id={`${id}-list`} role="listbox" aria-label={text("label")} className="timezone-options">{matches.map((value, index) => <button type="button" id={`${id}-option-${index}`} key={value} role="option" aria-selected={value === organization.timezone} className={index === active ? "active" : ""} onMouseDown={event => event.preventDefault()} onClick={() => choose(value)}>{value}</button>)}{!matches.length && <p>{text("noMatches")}</p>}</div>}
    </div><ErrorNotice error={options.error || action.error}/><p className="timezone-save-status" role="status">{action.busy ? text("saving") : saved ? text("saved") : text("autoSave")}</p>
    </> : <p>{organization.timezone} · {text("adminOnly")}</p>}</section>;
}
