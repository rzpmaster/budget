"use client";
import {useEffect, useId, useRef, useState} from "react";
import {useTranslations} from "next-intl";
import {X} from "lucide-react";
import {useWorkspace} from "@/shared/context";
import {useLoad} from "@/shared/hooks";
import {ErrorNotice} from "@/shared/ui";
import {useMoney} from "@/i18n/money";
import type {Consumption} from "@/shared/types";

export function OriginalExpensePicker({currency, occurredOn, selected, onSelect}: {currency: string; occurredOn: string; selected: Consumption | null; onSelect: (item: Consumption | null) => void}) {
  const text = useTranslations("mailReview");
  const money = useMoney();
  const {organization} = useWorkspace();
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  useEffect(() => {
    const timer = setTimeout(() => setSearch(query.trim()), 200);
    return () => clearTimeout(timer);
  }, [query]);
  const result = useLoad<Consumption[]>(/^\d{4}-\d{2}-\d{2}$/.test(occurredOn) ? `/organizations/${organization.id}/consumptions/refund-options?currency=${currency}&occurred_on=${encodeURIComponent(occurredOn)}&search=${encodeURIComponent(search)}` : null);
  const loading = result.loading || query.trim() !== search;
  const options = loading ? [] : result.data ?? [];
  const label = (item: Consumption) => `${item.occurred_on} · ${item.merchant || item.description || text("missing")} · ${money(item.net_amount ?? item.amount, item.currency)}`;
  function choose(item: Consumption) {onSelect(item); setQuery(""); setOpen(false); setActive(-1);}
  return <div className="original-expense-combobox" onBlur={event => {if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);}}>
    <label htmlFor={id}>{text("originalExpense")}</label>
    <div className="combobox-input"><input ref={input} id={id} role="combobox" aria-autocomplete="list" aria-expanded={open} aria-controls={`${id}-options`} aria-activedescendant={open && active >= 0 && options[active] ? `${id}-option-${active}` : undefined} autoComplete="off" maxLength={160} placeholder={text("searchOriginal")} value={open ? query : selected ? label(selected) : query} onFocus={() => {setOpen(true); setActive(-1);}} onChange={event => {setQuery(event.target.value); onSelect(null); setActive(-1); setOpen(true);}} onKeyDown={event => {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault(); setOpen(true);
        const next = options.length ? event.key === "ArrowDown" ? Math.min(active + 1, options.length - 1) : Math.max(active - 1, 0) : -1;
        setActive(next); document.getElementById(`${id}-option-${next}`)?.scrollIntoView({block: "nearest"});
      } else if (event.key === "Enter") {event.preventDefault(); if (open && options[active]) choose(options[active]);}
      else if (event.key === "Escape" && open) {event.preventDefault(); event.stopPropagation(); setOpen(false);}
    }}/>{selected && <button type="button" className="icon-button" aria-label={text("clearOriginal")} onClick={() => {onSelect(null); setQuery(""); setOpen(true); input.current?.focus();}}><X size={16}/></button>}</div>
    {open && <div className="combobox-dropdown"><div id={`${id}-options`} role="listbox" aria-label={text("originalExpense")} aria-busy={loading}>{options.map((item, index) => <button type="button" tabIndex={-1} role="option" aria-selected={selected?.id === item.id} id={`${id}-option-${index}`} key={item.id} className={active === index ? "active" : ""} onMouseDown={event => event.preventDefault()} onClick={() => choose(item)}><span>{item.merchant || item.description || text("missing")}</span><small>{item.occurred_on} · {money(item.net_amount ?? item.amount, item.currency)}</small></button>)}</div>{loading ? <p role="status">{text("searching")}</p> : !options.length && <p role="status">{text("noOriginalMatches")}</p>}</div>}
    <ErrorNotice error={result.error}/>
  </div>;
}
