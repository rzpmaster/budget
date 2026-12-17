"use client";
import {useEffect, useId, useRef, useState} from "react";
import {useTranslations} from "next-intl";
import {CalendarDays} from "lucide-react";
import {PickerNavigation} from "./picker-navigation";
import {useMonthName} from "@/i18n/months";

export function MonthPicker({name, label, value, defaultYear, onChange}: {name: string; label: string; value: string; defaultYear: number; onChange: (value: string) => void}) {
  const text = useTranslations("monthPicker");
  const monthName = useMonthName();
  const [open, setOpen] = useState(false);
  const [year, setYear] = useState(value ? Number(value.slice(0, 4)) : defaultYear);
  const trigger = useRef<HTMLButtonElement>(null);
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const dismiss = (event: PointerEvent) => {if (!root.current?.contains(event.target as Node)) setOpen(false);};
    document.addEventListener("pointerdown", dismiss);
    return () => document.removeEventListener("pointerdown", dismiss);
  }, [open]);
  const id = useId();
  return <div ref={root} className="month-picker" onBlur={event => {if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);}} onKeyDown={event => {if (event.key === "Escape") {event.stopPropagation(); setOpen(false); trigger.current?.focus({preventScroll:true});}}}>
    <input type="hidden" name={name} value={value}/>
    <button ref={trigger} type="button" className="month-picker-trigger" aria-label={label} aria-haspopup="dialog" aria-expanded={open} aria-controls={id} onClick={() => {if (!open) setYear(value ? Number(value.slice(0, 4)) : defaultYear); setOpen(!open);}}><span>{value ? text("selected", {year: Number(value.slice(0,4)), month: monthName(Number(value.slice(5)), "long")}) : text("placeholder")}</span><CalendarDays size={17}/></button>
    {open && <div className="month-picker-panel" role="dialog" aria-label={text("title")} id={id}>
      <PickerNavigation year={year} onYear={setYear} previous={() => setYear(year - 1)} next={() => setYear(year + 1)} previousDisabled={year <= 2000} nextDisabled={year >= 2200} labels={{year: text("year"), previous: text("previousYear"), next: text("nextYear")}}/>
      <div className="month-picker-grid">{Array.from({length:12}, (_,index) => {const month = index + 1; const candidate = `${year}-${String(month).padStart(2,"0")}`; return <button type="button" key={month} aria-pressed={value === candidate} onClick={() => {onChange(candidate); setOpen(false); trigger.current?.focus({preventScroll:true});}}>{monthName(month,"short")}</button>;})}</div>
    </div>}
  </div>;
}
