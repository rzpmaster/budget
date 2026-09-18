"use client";
import { useEffect, useRef, useState } from "react";
import { CalendarDays, Check, ChevronDown, ChevronLeft, ChevronRight } from "lucide-react";
import "./form-controls.css";

export type SelectOption={value:string;label:string;hint?:string;color?:string};

export function LedgerInput({label,value,onChange,required=false,placeholder=""}:{label:string;value:string;onChange:(value:string)=>void;required?:boolean;placeholder?:string}){
  return <label className="ledger-field"><span>{label}</span><input required={required} placeholder={placeholder} value={value} onChange={event=>onChange(event.target.value)}/></label>;
}

export function MoneyInput({label,value,onChange}:{label:string;value:string;onChange:(value:string)=>void}){
  return <label className="ledger-field money-field"><span>{label}</span><div><b>¥</b><input required inputMode="decimal" placeholder="0.00" value={value} onChange={event=>{const next=event.target.value;if(/^\d*(\.\d{0,2})?$/.test(next))onChange(next);}}/></div></label>;
}

export function LedgerSelect({label,value,options,onChange,placeholder}:{label:string;value:string;options:SelectOption[];onChange:(value:string)=>void;placeholder:string}){
  const [open,setOpen]=useState(false);const root=useRef<HTMLDivElement>(null);const selected=options.find(option=>option.value===value);
  useEffect(()=>{const close=(event:MouseEvent)=>{if(!root.current?.contains(event.target as Node))setOpen(false)};document.addEventListener("click",close);return()=>document.removeEventListener("click",close)},[]);
  return <div className="ledger-field ledger-select" ref={root}><span>{label}</span><button type="button" className={open?"is-open":""} aria-haspopup="listbox" aria-expanded={open} onClick={()=>setOpen(!open)}><span>{selected?.color&&<i style={{background:selected.color}}/>}{selected?.label??placeholder}</span><ChevronDown size={16}/></button>{open&&<div className="ledger-options" role="listbox">{options.map(option=><button type="button" role="option" aria-selected={option.value===value} key={option.value} onClick={()=>{onChange(option.value);setOpen(false)}}><span>{option.color&&<i style={{background:option.color}}/>}<b>{option.label}</b>{option.hint&&<small>{option.hint}</small>}</span>{option.value===value&&<Check size={15}/>}</button>)}</div>}</div>;
}

export function LedgerDatePicker({label,value,onChange}:{label:string;value:string;onChange:(value:string)=>void}){
  const initial=new Date(`${value}T00:00:00`);const [open,setOpen]=useState(false);const [cursor,setCursor]=useState(new Date(initial.getFullYear(),initial.getMonth(),1));const root=useRef<HTMLDivElement>(null);
  useEffect(()=>{const close=(event:MouseEvent)=>{if(!root.current?.contains(event.target as Node))setOpen(false)};document.addEventListener("click",close);return()=>document.removeEventListener("click",close)},[]);
  const year=cursor.getFullYear(),month=cursor.getMonth(),offset=new Date(year,month,1).getDay(),days=new Date(year,month+1,0).getDate();
  const pick=(day:number)=>{const next=`${year}-${String(month+1).padStart(2,"0")}-${String(day).padStart(2,"0")}`;onChange(next);setOpen(false)};
  return <div className="ledger-field date-picker" ref={root}><span>{label}</span><button type="button" aria-haspopup="dialog" aria-expanded={open} onClick={()=>setOpen(!open)}><CalendarDays size={17}/><b>{value}</b><ChevronDown size={15}/></button>{open&&<div className="ledger-calendar" role="dialog" aria-label={label}><header><button type="button" aria-label="上个月" onClick={()=>setCursor(new Date(year,month-1,1))}><ChevronLeft size={16}/></button><b>{year} · {String(month+1).padStart(2,"0")}</b><button type="button" aria-label="下个月" onClick={()=>setCursor(new Date(year,month+1,1))}><ChevronRight size={16}/></button></header><div className="calendar-week">{["日","一","二","三","四","五","六"].map(day=><span key={day}>{day}</span>)}</div><div className="calendar-days">{Array.from({length:offset},(_,index)=><i key={`blank-${index}`}/>)}{Array.from({length:days},(_,index)=>index+1).map(day=>{const date=`${year}-${String(month+1).padStart(2,"0")}-${String(day).padStart(2,"0")}`;return <button type="button" className={date===value?"selected":""} key={day} onClick={()=>pick(day)}>{day}</button>})}</div></div>}</div>;
}
