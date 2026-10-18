"use client";
import {useId, useState} from "react";
import {useLocale, useTranslations} from "next-intl";
import {ArrowDown, ArrowUp, ArrowUpDown, Pencil, Plus} from "lucide-react";
import {useWorkspace} from "@/shared/context";
import {useAction} from "@/shared/hooks";
import {write} from "@/shared/api";
import {Empty, ErrorNotice, Modal} from "@/shared/ui";
import type {Budget, BudgetItem, ClassificationConfig, Distribution, ExpenseTag, MerchantTagRule} from "@/shared/types";

import {compareTagNames} from "./tag-order";

const tagPalette = ["#416d5c", "#b56248", "#697994", "#a0803d", "#89637a", "#66734f", "#3f8490", "#b27965", "#8276a7", "#789557", "#bd8a3e", "#ae6488"];
function nextTagColor(tags: ExpenseTag[]) {
    const counts = new Map<string, number>();
    for (const tag of tags) counts.set(tag.color.toLowerCase(), (counts.get(tag.color.toLowerCase()) ?? 0) + 1);
    return tagPalette.reduce((best, color) => (counts.get(color) ?? 0) < (counts.get(best) ?? 0) ? color : best);
}

export type ClassificationDialog = {type: "tag"; tag?: ExpenseTag} | {type: "rule"; rule?: MerchantTagRule; merchant?: string} | {type: "labels"; rows: Distribution[]} | {type: "route"; item: BudgetItem};

export function ExpenseTagBadge({tag}: {tag: ExpenseTag}) {
    return <span className="budget-tag" style={{borderColor: tag.color}}><i style={{background: tag.color}}/>{tag.name}</span>;
}

export function ClassificationPanel({stage, config, budget, open}: {stage: "queue" | "rules" | "routing"; config: ClassificationConfig; budget?: Budget; open: (dialog: ClassificationDialog) => void}) {
    const text = useTranslations("distribution");
    const {organization} = useWorkspace();
    const admin = organization.role === "admin";
    const locale = useLocale();
    const [tagSort, setTagSort] = useState<"asc" | "desc" | null>(null);
    const tagNames = new Map(config.tags.map(tag => [tag.id, tag.name]));
    const compareNames = compareTagNames(locale);
    const rules = tagSort ? [...config.rules].sort((left, right) => {
        const leftName = tagNames.get(left.tag_id);
        const rightName = tagNames.get(right.tag_id);
        if (!leftName && rightName) return 1;
        if (leftName && !rightName) return -1;
        const compared = compareNames(leftName ?? "", rightName ?? "");
        return (tagSort === "asc" ? compared : -compared) || compareNames(left.keyword, right.keyword) || left.id.localeCompare(right.id);
    }) : config.rules;
    return <><section className="panel expense-tag-manager"><div className="section-heading"><div><h3>{text("expenseTags")}</h3><p>{text("expenseTagHelp")}</p></div>{admin && <button onClick={() => open({type: "tag"})}><Plus size={15}/>{text("addExpenseTag")}</button>}</div><div className="budget-tag-cards">{config.tags.map(tag => <button key={tag.id} className="budget-tag-card" style={{borderLeftColor: tag.color}} disabled={!admin} onClick={() => open({type: "tag", tag})}><span className="budget-tag-swatch" style={{background: tag.color}}/><span>{tag.name}</span>{admin && <Pencil size={12}/>}</button>)}</div>{!config.tags.length && <p className="muted">{text("noExpenseTags")}</p>}</section>{stage === "rules" && <section className="panel"><div className="section-heading"><div><h3>{text("merchantRules")}</h3><p>{text("merchantRuleHelp")}</p></div>{admin && <button className="primary" disabled={!config.tags.length} onClick={() => open({type: "rule"})}><Plus size={15}/>{text("addMerchantRule")}</button>}</div>{config.rules.length ? <div className="table-scroll"><table><thead><tr><th>{text("merchantKeyword")}</th><th>{text("matchMode")}</th><th aria-sort={tagSort === "asc" ? "ascending" : tagSort === "desc" ? "descending" : "none"}><button type="button" className="budget-sort-button" aria-pressed={tagSort !== null} onClick={() => setTagSort(previous => previous === "asc" ? "desc" : "asc")}>{text("expenseTags")}{tagSort === "asc" ? <ArrowUp size={13} aria-hidden="true"/> : tagSort === "desc" ? <ArrowDown size={13} aria-hidden="true"/> : <ArrowUpDown size={13} aria-hidden="true"/>}</button></th><th>{text("ruleStatus")}</th><th>{text("actions")}</th></tr></thead><tbody>{rules.map(rule => {const tag = config.tags.find(value => value.id === rule.tag_id); return <tr key={rule.id}><td>{rule.keyword}</td><td>{text(rule.match === "equals" ? "merchantEquals" : "merchantContains")}</td><td>{tag ? <ExpenseTagBadge tag={tag}/> : text("tagUnavailable")}</td><td>{text(rule.enabled && tag ? "ruleEnabled" : "ruleDisabled")}</td><td>{admin && <button className="text-button" onClick={() => open({type: "rule", rule})}>{text("edit")}</button>}</td></tr>;})}</tbody></table></div> : <Empty title={text("noMerchantRules")}>{text("merchantExamples")}</Empty>}</section>}{stage === "routing" && <section className="panel"><div className="section-heading"><div><h3>{text("budgetTagRouting")}</h3><p>{text("routingHelp")}</p></div></div>{budget?.items.length ? <div className="routing-project-list">{budget.items.map(item => <article key={item.id}><div><strong>{item.name}</strong><div className="budget-tag-list">{config.tags.filter(tag => config.routes[item.id]?.includes(tag.id)).map(tag => <ExpenseTagBadge key={tag.id} tag={tag}/>)}{!config.tags.some(tag => config.routes[item.id]?.includes(tag.id)) && <small className="muted">{text("noRoutingTags")}</small>}</div></div>{admin && <button disabled={!item.active || !config.tags.length} onClick={() => open({type: "route", item})}>{text("configureRouting")}</button>}</article>)}</div> : <Empty title={text("noBudgetProjects")}/>}<p className="footnote">{text("routingDoesNotMove")}</p></section>}</>;
}

export function ClassificationModal({dialog, config, budget, close, saved}: {dialog: ClassificationDialog; config: ClassificationConfig; budget?: Budget; close: () => void; saved: (removedTagId?: string) => void}) {
    const text = useTranslations("distribution");
    const {organization} = useWorkspace();
    const action = useAction();
    const base = `/organizations/${organization.id}/distribution`;
    const initialIds = dialog.type === "labels" ? dialog.rows[0]?.tags.filter(tag => dialog.rows.every(row => row.tags.some(value => value.id === tag.id))).map(tag => tag.id) ?? [] : dialog.type === "route" ? config.routes[dialog.item.id] ?? [] : [];
    const [ids, setIds] = useState(initialIds.filter(id => config.tags.some(tag => tag.id === id)));
    const [useRules, setUseRules] = useState(false);
    const title = text(dialog.type === "tag" ? dialog.tag ? "editExpenseTag" : "addExpenseTag" : dialog.type === "rule" ? dialog.rule ? "editMerchantRule" : "addMerchantRule" : dialog.type === "route" ? "configureRouting" : "labelSelected");
    const remove = dialog.type === "tag" && dialog.tag ? {path: `${base}/tags/${dialog.tag.id}/delete`, version: dialog.tag.version} : dialog.type === "rule" && dialog.rule ? {path: `${base}/rules/${dialog.rule.id}/delete`, version: dialog.rule.version} : null;
    return <Modal title={title} onClose={close} busy={action.busy}><form onSubmit={event => {event.preventDefault(); const values = new FormData(event.currentTarget); void action.run(async () => {
        if (dialog.type === "tag") await write(dialog.tag ? `${base}/tags/${dialog.tag.id}` : `${base}/tags`, dialog.tag ? "PUT" : "POST", {name: values.get("name"), color: values.get("color"), ...(dialog.tag ? {version: dialog.tag.version} : {})});
        if (dialog.type === "rule") await write(dialog.rule ? `${base}/rules/${dialog.rule.id}` : `${base}/rules`, dialog.rule ? "PUT" : "POST", {keyword: values.get("keyword"), match: values.get("match"), tag_id: values.get("tag"), enabled: values.get("enabled") === "on", ...(dialog.rule ? {version: dialog.rule.version} : {})});
        if (dialog.type === "route") await write(`${base}/routing/${dialog.item.id}`, "PUT", {budget_version: budget?.version, tag_ids: ids});
        if (dialog.type === "labels") await write(`${base}/labels`, "PUT", {items: dialog.rows.map(row => ({consumption_id: row.consumption.id, version: row.consumption.version, tag_ids: useRules ? [] : ids, use_rules: useRules}))});
        saved();
    });}}>{dialog.type === "tag" && <><label>{text("tagName")}<input name="name" required maxLength={120} defaultValue={dialog.tag?.name} autoFocus/></label><label>{text("tagColor")}<input name="color" className="color-input" type="color" defaultValue={dialog.tag?.color ?? nextTagColor(config.tags)}/></label><p className="muted">{text("deleteExpenseTagHelp")}</p></>}{dialog.type === "rule" && <><label>{text("merchantKeyword")}<input name="keyword" required maxLength={160} defaultValue={dialog.rule?.keyword ?? dialog.merchant} placeholder={text("merchantExample")} autoFocus/><small className="muted">{text("merchantKeywordHelp")}</small></label><label>{text("matchMode")}<select name="match" defaultValue={dialog.rule?.match ?? "contains"}><option value="contains">{text("merchantContains")}</option><option value="equals">{text("merchantEquals")}</option></select></label><ExpenseTagSelect tags={config.tags} initialId={dialog.rule?.tag_id ?? ""}/><label className="checkbox-label merchant-rule-enabled"><input name="enabled" type="checkbox" defaultChecked={dialog.rule?.enabled ?? true}/>{text("ruleEnabled")}</label><p className="muted">{text("merchantRuleHelp")}</p></>}{(dialog.type === "labels" || dialog.type === "route") && <><p>{dialog.type === "route" ? dialog.item.name : text("selectedCount", {count: dialog.rows.length})}</p><p className="muted">{text(dialog.type === "route" ? "routingHelp" : "manualTagHelp")}</p>{dialog.type === "labels" && <label className="checkbox-label"><input type="checkbox" checked={useRules} onChange={event => setUseRules(event.target.checked)}/>{text("restoreMerchantRules")}</label>}<fieldset className="budget-tag-options" disabled={useRules}><legend>{text("expenseTags")}</legend>{config.tags.map(tag => <label key={tag.id} className="checkbox-label"><input type="checkbox" checked={ids.includes(tag.id)} onChange={event => setIds(previous => event.target.checked ? [...previous, tag.id] : previous.filter(id => id !== tag.id))}/><ExpenseTagBadge tag={tag}/></label>)}</fieldset></>}<ErrorNotice error={action.error}/><div className="form-actions">{remove && <button type="button" className="danger-text" disabled={action.busy} onClick={() => void action.run(async () => {await write(remove.path, "POST", {version: remove.version}); saved(dialog.type === "tag" ? dialog.tag?.id : undefined);})}>{text("delete")}</button>}<button type="button" disabled={action.busy} onClick={close}>{text("cancel")}</button><button className="primary" disabled={action.busy}>{text("save")}</button></div></form></Modal>;
}

function ExpenseTagSelect({tags, initialId}: {tags: ExpenseTag[]; initialId: string}) {
    const text = useTranslations("distribution");
    const id = useId();
    const locale = useLocale();
    const compareNames = compareTagNames(locale);
    const [selectedId, setSelectedId] = useState(initialId);
    const selected = tags.find(tag => tag.id === selectedId);
    const [query, setQuery] = useState(selected?.name ?? "");
    const [open, setOpen] = useState(false);
    const [active, setActive] = useState(-1);
    const matches = tags.filter(tag => tag.name.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase())).sort((left, right) => compareNames(left.name, right.name) || left.id.localeCompare(right.id));
    function choose(tag: ExpenseTag) {setSelectedId(tag.id); setQuery(tag.name); setOpen(false); setActive(-1);}
    return <div className="timezone-combobox" onBlur={event => {if (!event.currentTarget.contains(event.relatedTarget)) {setOpen(false); setQuery(selected?.name ?? "");}}}>
        <label htmlFor={id}>{text("expenseTags")}</label>
        <input type="hidden" name="tag" value={selectedId}/>
        <input id={id} role="combobox" aria-autocomplete="list" aria-expanded={open} aria-controls={`${id}-list`} aria-activedescendant={open && matches[active] ? `${id}-${active}` : undefined} autoComplete="off" required pattern={selectedId ? undefined : "(?!)"} value={query} placeholder={text("chooseTag")} onFocus={() => {setQuery(""); setOpen(true); setActive(-1);}} onChange={event => {setQuery(event.target.value); setSelectedId(""); setOpen(true); setActive(-1);}} onKeyDown={event => {
            if (event.key === "ArrowDown" || event.key === "ArrowUp") {event.preventDefault(); setOpen(true); setActive(value => event.key === "ArrowDown" ? Math.min(value + 1, matches.length - 1) : Math.max(0, value - 1));}
            else if (event.key === "Enter") {if (open) {event.preventDefault(); const tag = matches[active] ?? matches[0]; if (tag) choose(tag);} }
            else if (event.key === "Escape" && open) {event.preventDefault(); event.stopPropagation(); setOpen(false); setQuery(selected?.name ?? "");}
        }}/>
        {open && <div id={`${id}-list`} role="listbox" aria-label={text("expenseTags")} className="timezone-options">{matches.map((tag, index) => <button type="button" key={tag.id} id={`${id}-${index}`} role="option" aria-selected={tag.id === selectedId} className={active === index ? "active" : ""} onMouseDown={event => event.preventDefault()} onClick={() => choose(tag)}><ExpenseTagBadge tag={tag}/></button>)}{!matches.length && <p role="status">{text("noMatchingTags")}</p>}</div>}
    </div>;
}
