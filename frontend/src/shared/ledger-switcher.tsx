"use client";
import {useRef} from "react";
import {useTranslations} from "next-intl";
import {Check, ChevronDown, Pencil} from "lucide-react";
import type {Organization} from "./types";
export function LedgerSwitcher({organizations,current,onSelect,onEdit}:{organizations:Organization[];current:Organization;onSelect:(id:string)=>void;onEdit:(id:string)=>void}) {
 const text=useTranslations("ledger");
 const ref=useRef<HTMLDetailsElement>(null);
 function close(){if(ref.current) ref.current.open=false;}
 return <details ref={ref} className="ledger-dropdown" onBlur={event=>{if(!event.currentTarget.contains(event.relatedTarget)) close();}} onKeyDown={event=>{if(event.key==='Escape'){close();ref.current?.querySelector('summary')?.focus({preventScroll:true});}}}>
 <summary aria-label={text("switch")}><span>{current.name}</span><ChevronDown size={15}/>{current.role==='admin' && <button type="button" className="icon-button" aria-label={text("editNamed",{name:current.name})} onClick={event=>{event.preventDefault();event.stopPropagation();onEdit(current.id);close();}}><Pencil size={15}/></button>}</summary><div className="ledger-dropdown-menu">{organizations.map(organization=><div className="ledger-dropdown-row" key={organization.id}><button type="button" className="ledger-dropdown-choice" aria-pressed={current.id===organization.id} onClick={()=>{onSelect(organization.id);close();}}><span>{organization.name}</span>{current.id===organization.id && <Check size={14}/>}</button></div>)}</div></details>;
}
