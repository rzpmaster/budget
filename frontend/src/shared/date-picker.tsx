"use client";
import {useEffect, useId, useRef, useState} from "react";
import {useFormatter, useLocale, useTranslations} from "next-intl";
import {CalendarDays} from "lucide-react";
import {today} from "@/shared/money";
import {useWorkspace} from "./context";
import {PickerNavigation} from "./picker-navigation";

export function DatePicker({name, label, value, defaultYear, required = false, onChange}: {name: string; label: string; value: string; defaultYear?: number; required?: boolean; onChange: (value: string) => void}) {
  const text = useTranslations("datePicker");
  const format = useFormatter();
  const locale = useLocale();
  const {organization} = useWorkspace();
  const initial = value || (defaultYear ? `${defaultYear}-01-01` : today(organization.timezone));
  const [view, setView] = useState(initial.slice(0,7));
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const dismiss = (event: PointerEvent) => {if (!root.current?.contains(event.target as Node)) setOpen(false);};
    document.addEventListener("pointerdown", dismiss);
    return () => document.removeEventListener("pointerdown", dismiss);
  }, [open]);
  const id = useId();
  const year = Number(view.slice(0,4)), month = Number(view.slice(5));
  const first = new Date(Date.UTC(year, month - 1, 1));
  const offset = (first.getUTCDay() + 6) % 7;
  const days = new Date(Date.UTC(year, month, 0)).getUTCDate();
  const week = Array.from({length:7}, (_,index) => new Intl.DateTimeFormat(locale, {weekday:"short", timeZone:"UTC"}).format(new Date(Date.UTC(2024,0,index + 1))));
  function move(delta: number) {const next = new Date(Date.UTC(year, month - 1 + delta, 1)); if (next.getUTCFullYear() >= 2000 && next.getUTCFullYear() <= 2200) setView(`${next.getUTCFullYear()}-${String(next.getUTCMonth()+1).padStart(2,"0")}`);}
  return <div ref={root} className="month-picker" onBlur={event => {if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);}} onKeyDown={event => {if(event.key === "Escape") {event.stopPropagation(); setOpen(false); trigger.current?.focus({preventScroll:true});}}}>
    <input className="picker-validation" type="date" name={name} value={value} required={required} min="2000-01-01" max="2200-12-31" tabIndex={-1} aria-label={label} onChange={event => onChange(event.target.value)} onInvalid={event => {event.preventDefault(); setOpen(true); trigger.current?.focus({preventScroll:true});}}/><button ref={trigger} type="button" className="month-picker-trigger" aria-label={label} aria-haspopup="dialog" aria-expanded={open} aria-controls={id} onClick={() => {if(!open) setView((value || initial).slice(0,7)); setOpen(!open);}}><span>{value ? format.dateTime(new Date(`${value}T00:00:00Z`), {dateStyle:"medium",timeZone:"UTC"}) : text("placeholder")}</span><CalendarDays size={17}/></button>
    {open && <div className="month-picker-panel date-picker-panel" role="dialog" aria-label={text("title")} id={id}>
      <PickerNavigation year={year} month={month} onYear={next => setView(`${next}-${String(month).padStart(2,"0")}`)} onMonth={next => setView(`${year}-${String(next).padStart(2,"0")}`)} previous={() => move(-1)} next={() => move(1)} previousDisabled={view === "2000-01"} nextDisabled={view === "2200-12"} labels={{year:text("year"), month:text("month"), previous:text("previousMonth"), next:text("nextMonth")}}/>
      <div className="date-picker-grid">{week.map(day=><span className="date-picker-weekday" key={day}>{day}</span>)}{Array.from({length:42},(_,index)=>{const day=index-offset+1; if(day<1 || day>days) return <span key={index}/>; const candidate=`${view}-${String(day).padStart(2,"0")}`;return <button type="button" key={index} aria-label={candidate} aria-pressed={value===candidate} onClick={()=>{onChange(candidate);setOpen(false);trigger.current?.focus({preventScroll:true});}}>{day}</button>;})}</div>
    </div>}
  </div>;
}
