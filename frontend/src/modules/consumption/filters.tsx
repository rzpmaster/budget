"use client";
import {useState} from "react";
import {useTranslations} from "next-intl";
import {DatePicker} from "@/shared/date-picker";
import {MonthPicker} from "@/shared/month-picker";
import {today} from "@/shared/money";
import {useWorkspace} from "@/shared/context";
import {Filter, Plus, Trash2} from "lucide-react";
const fields = ["occurred_on", "merchant", "description", "source", "amount", "currency", "kind", "status"] as const;
type Field = typeof fields[number];
type Operator = "month_eq" | "eq" | "ne" | "contains" | "not_contains" | "gt" | "gte" | "lt" | "lte" | "empty" | "not_empty";
interface Clause {connector?: "and" | "or"; field: Field; operator: Operator; value: string}
export interface ConsumptionFilters {mode: "all" | "any"; clauses: Clause[]}
function operators(field: Field): Operator[] {
  if (field === "merchant" || field === "description") return ["contains", "not_contains", "eq", "ne", "empty", "not_empty"];
  if (field === "occurred_on") return ["lt", "gt", "month_eq"];
  if (field === "amount") return ["eq", "ne", "gte", "lte", "gt", "lt"];
  return ["eq", "ne"];
}
const choices: Partial<Record<Field, string[]>> = {source: ["manual", "mail"], kind: ["expense", "refund", "has_refund"], status: ["confirmed", "ignored"], currency: ["CNY", "USD", "JPY", "HKD", "EUR"]};
export function ConsumptionFilterEditor({onApply}: {onApply: (filters: ConsumptionFilters) => void}) {
  const text = useTranslations("consumptionFilters");
  const {year, organization} = useWorkspace();
  const [invalid, setInvalid] = useState<{index: number; field: Field} | null>(null);
  const [draft, setDraft] = useState<ConsumptionFilters>({mode: "all", clauses: []});
  const [applied, setApplied] = useState("");
  const dirty = applied !== JSON.stringify(draft) && (applied !== "" || draft.clauses.length > 0);
  function update(index: number, change: Partial<Clause>) {setInvalid(null); setDraft(value => ({...value, clauses: value.clauses.map((row, i) => i === index ? {...row, ...change} : row)}));}
  return <form className="consumption-filters" onSubmit={event => {event.preventDefault(); const data = new FormData(event.currentTarget); const filters = {...draft, clauses: draft.clauses.map((row, index) => ({...row, value: String(data.get(`clause-${index}`) ?? row.value)}))}; const missing = filters.clauses.findIndex(row => !["empty", "not_empty"].includes(row.operator) && !row.value.trim()); if (missing >= 0) {setInvalid({index: missing, field: filters.clauses[missing].field}); return;} setInvalid(null); setDraft(filters); onApply(filters); setApplied(JSON.stringify(filters));}}>
    <div className="filter-heading"><h4><Filter size={16}/>{text("title")}</h4></div>
    <p className="muted filter-help">{text("help")}</p>
    {draft.clauses.length > 0 && <div className="filter-column-head" aria-hidden="true"><span/ ><span>{text("field")}</span><span>{text("operator")}</span><span>{text("value")}</span><span/></div>}
    {draft.clauses.map((row, index) => <div className="filter-clause" key={index}>
      {index === 0 ? <span className="filter-first-connector"/> : <select aria-label={text("connectorNumber", {number: index + 1})} value={row.connector ?? "and"} onChange={event => update(index, {connector: event.target.value as "and" | "or"})}><option value="and">AND</option><option value="or">OR</option></select>}
      <select aria-label={text("fieldNumber", {number: index + 1})} value={row.field} onChange={event => {const field = event.target.value as Field; update(index, {field, operator: operators(field)[0], value: field === "occurred_on" ? today(organization.timezone) : ""});}}>{fields.map(field => <option key={field} value={field}>{text(field)}</option>)}</select>
      <select aria-label={text("operatorNumber", {number: index + 1})} value={row.operator} onChange={event => {const operator = event.target.value as Operator; update(index, {operator, value: row.field === "occurred_on" ? operator === "month_eq" ? today(organization.timezone).slice(0,7) : today(organization.timezone) : ""});}}>{operators(row.field).map(operator => <option key={operator} value={operator}>{text(row.field.endsWith("_on") && ["eq", "ne", "gt", "lt"].includes(operator) ? `date_${operator}` as "date_eq" | "date_ne" | "date_gt" | "date_lt" : operator)}</option>)}</select>
      {row.operator === "month_eq" ? <MonthPicker name={`clause-${index}`} label={text("valueNumber", {number: index + 1})} value={row.value} defaultYear={year} onChange={value => {setInvalid(null); update(index, {value});}}/> : row.field === "occurred_on" ? <DatePicker name={`clause-${index}`} label={text("valueNumber", {number: index + 1})} value={row.value} defaultYear={year} onChange={value => {setInvalid(null); update(index, {value});}}/> : row.operator === "empty" || row.operator === "not_empty" ? <span className="filter-no-value">{text("noValue")}</span> : choices[row.field] ? <select name={`clause-${index}`} required aria-label={text("valueNumber", {number: index + 1})} value={row.value} onChange={event => update(index, {value: event.target.value})}><option value="">{text("choose")}</option>{choices[row.field]!.map(value => <option key={value} value={value}>{row.field === "currency" ? value : text(value as "manual" | "mail" | "expense" | "refund" | "has_refund" | "confirmed" | "pending" | "ignored")}</option>)}</select> : <input name={`clause-${index}`} required aria-label={text("valueNumber", {number: index + 1})} type={row.field === "amount" ? "number" : "text"} step={row.field === "amount" ? "0.0001" : undefined} maxLength={400} value={row.value} onChange={event => update(index, {value: event.target.value})}/>}
      <button type="button" className="icon-button danger-text" aria-label={text("removeNumber", {number: index + 1})} onClick={() => {setInvalid(null); setDraft({...draft, clauses: draft.clauses.filter((_, i) => i !== index)});}}><Trash2 size={16}/></button>
    </div>)}
    {invalid && <p className="review-issue" role="alert">{text("missingConditionValue", {number: invalid.index + 1, field: text(invalid.field)})}</p>}
    <div className="filter-actions"><button type="button" disabled={draft.clauses.length >= 20} onClick={() => setDraft({...draft, clauses: [...draft.clauses, {connector: "and", field: "occurred_on", operator: "lt", value: today(organization.timezone)}]})}><Plus size={16}/>{text("add")}</button><span className="muted" role="status">{dirty ? text("unapplied") : text("applied", {count: draft.clauses.length})}</span><div className="button-row"><button type="button" onClick={() => {const empty: ConsumptionFilters = {mode:"all", clauses:[]}; setInvalid(null); setDraft(empty); onApply(empty); setApplied(JSON.stringify(empty));}}>{text("clear")}</button><button className="primary">{text("apply")}</button></div></div>
  </form>;
}
