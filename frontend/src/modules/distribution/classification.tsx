"use client";
import {useId, useRef, useState, type ReactNode} from "react";
import {useLocale, useTranslations} from "next-intl";
import {ArrowDown, ArrowUp, ArrowUpDown, Download, Merge, Plus, Upload} from "lucide-react";
import {useWorkspace} from "@/shared/context";
import {useAction} from "@/shared/hooks";
import {api, write} from "@/shared/api";
import {Empty, ErrorNotice, Modal, Pager} from "@/shared/ui";
import type {Budget, SharedRoutingTarget, ClassificationConfig, Distribution, ExpenseTag, ExpenseTagGroupKey, MerchantTagRule} from "@/shared/types";

import {compareTagNames, expenseTagGroupColor, groupExpenseTags} from "./tag-order";
import {TagBadge} from "@/shared/tag-badge";
import {TagManager} from "./tag-manager";

function nextTagColor(tags: ExpenseTag[], order: readonly ExpenseTagGroupKey[] = []) {
    return groupExpenseTags(tags, "zh-CN", false, order)[0]?.tags[0]?.color ?? expenseTagGroupColor(0);
}

export type ClassificationDialog = {type: "tag"; tag?: ExpenseTag} | {type: "rule"; rule?: MerchantTagRule; merchant?: string} | {type: "labels"; rows: Distribution[]} | {type: "route"; target: SharedRoutingTarget};
type RuleImportResult = {tags_created: number; tags_reused: number; rules_created: number; rules_skipped: number};
type RuleMergePlan = {
    rules: Pick<MerchantTagRule, "id" | "version">[];
    groups: (Pick<MerchantTagRule, "tag_id" | "match" | "enabled" | "keyword"> & {rules: Pick<MerchantTagRule, "id" | "version" | "keyword">[]})[];
    before: number;
    after: number;
};
type RuleMergeResult = {before: number; after: number; groups: number; removed: number};

export function ExpenseTagBadge({tag}: {tag: ExpenseTag}) {
    return <TagBadge tag={tag}/>;
}

export function ClassificationPanel({stage, config, open, navigation}: {stage: "queue" | "rules" | "routing"; config: ClassificationConfig; budget?: Budget; open: (dialog: ClassificationDialog) => void; navigation?: ReactNode}) {
    const text = useTranslations("distribution");
    const {organization, refresh} = useWorkspace();
    const admin = organization.role === "admin";
    const locale = useLocale();
    const [ruleSort, setRuleSort] = useState<{key: "tag" | "match" | "keyword"; direction: "asc" | "desc"} | null>({key: "tag", direction: "asc"});
    const [ruleOffset, setRuleOffset] = useState(0);
    const [rulePageSize, setRulePageSize] = useState(30);
    const [importResult, setImportResult] = useState<RuleImportResult | null>(null);
    const [mergePlan, setMergePlan] = useState<RuleMergePlan | null>(null);
    const [mergeResult, setMergeResult] = useState<RuleMergeResult | null>(null);
    const transferAction = useAction();
    const fileInput = useRef<HTMLInputElement>(null);
    const tagNames = new Map(config.tags.map(tag => [tag.id, tag.name]));
    const compareNames = compareTagNames(locale);
    const rules = ruleSort ? [...config.rules].sort((left, right) => {
        let compared: number;
        if (ruleSort.key === "tag") {
            const leftName = tagNames.get(left.tag_id);
            const rightName = tagNames.get(right.tag_id);
            if (!leftName && rightName) return 1;
            if (leftName && !rightName) return -1;
            compared = compareNames(leftName ?? "", rightName ?? "");
        } else if (ruleSort.key === "match") {
            compared = compareNames(text(left.match === "equals" ? "merchantEquals" : "merchantContains"), text(right.match === "equals" ? "merchantEquals" : "merchantContains"));
        } else {
            compared = compareNames(left.keyword, right.keyword);
        }
        return (ruleSort.direction === "asc" ? compared : -compared) || compareNames(left.keyword, right.keyword) || left.id.localeCompare(right.id);
    }) : config.rules;
    const pageOffset = Math.min(ruleOffset, Math.max(0, Math.ceil(rules.length / rulePageSize) - 1) * rulePageSize);
    const pageRules = rules.slice(pageOffset, pageOffset + rulePageSize);
    async function exportRules() {
        await transferAction.run(async () => {
            const bundle = await api<unknown>(`/organizations/${organization.id}/distribution/classification/export`);
            const url = URL.createObjectURL(new Blob([JSON.stringify(bundle, null, 2)], {type: "application/json"}));
            const link = document.createElement("a");
            link.href = url;
            link.download = "merchant-rules.json";
            link.click();
            window.setTimeout(() => URL.revokeObjectURL(url), 0);
        });
    }
    function importRules(file: File) {
        void transferAction.run(async () => {
            setImportResult(null);
            const bundle: unknown = JSON.parse(await file.text());
            const result = await write<RuleImportResult>(`/organizations/${organization.id}/distribution/classification/import`, "POST", bundle);
            setImportResult(result);
            setRuleOffset(0);
            refresh();
        });
    }

    return <>
        <TagManager key={organization.id} id={`expense-tags-${organization.id}`} title={text("expenseTags")} description={text("expenseTagHelp")} addLabel={text("addExpenseTag")} emptyLabel={text("noExpenseTags")} tags={config.tags} groupOrder={config.group_order} canEdit={admin} onAdd={() => open({type: "tag"})} onEdit={tag => open({type: "tag", tag})} onMove={async (tag, group) => {await write(`/organizations/${organization.id}/distribution/tags/${tag.id}/group`, "PUT", {version: tag.version, group_key: group}); refresh();}} onReorder={async groups => {await write(`/organizations/${organization.id}/distribution/tag-groups/order`, "PUT", {version: config.group_order_version ?? 0, groups}); refresh();}} onReset={async items => {await write(`/organizations/${organization.id}/distribution/tags/colors`, "PUT", {items}); refresh();}}/>
        {navigation}
        {stage === "rules" && <section className="panel">
            <div className="section-heading">
                <div><h3>{text("merchantRules")}</h3><p>{text("merchantRuleHelp")}</p></div>
                {admin && <div className="merchant-rule-actions">
                    <button type="button" disabled={transferAction.busy} onClick={() => void transferAction.run(async () => {
                        setMergeResult(null);
                        setMergePlan(await api<RuleMergePlan>(`/organizations/${organization.id}/distribution/rules/merge-plan`));
                    })}><Merge size={15}/>{text("mergeMerchantRules")}</button>
                    <button type="button" disabled={transferAction.busy} onClick={() => void exportRules()}><Download size={15}/>{text("exportMerchantRules")}</button>
                    <button type="button" disabled={transferAction.busy} onClick={() => fileInput.current?.click()}><Upload size={15}/>{text("importMerchantRules")}</button>
                    <button className="primary" disabled={!config.tags.length} onClick={() => open({type: "rule"})}><Plus size={15}/>{text("addMerchantRule")}</button>
                    <input ref={fileInput} type="file" accept="application/json,.json" hidden onChange={event => {
                        const file = event.currentTarget.files?.[0];
                        event.currentTarget.value = "";
                        if (file) importRules(file);
                    }}/>
                </div>}
            </div>
            <ErrorNotice error={transferAction.error}/>
            {importResult && <p className="rule-transfer-result" role="status">{text("ruleImportResult", importResult)}</p>}
            {mergeResult && <p className="rule-transfer-result" role="status">{text("ruleMergeResult", mergeResult)}</p>}
            {config.rules.length ? <><div className="table-scroll"><table>
                <thead><tr>{([{key: "tag", label: "expenseTags"}, {key: "match", label: "matchMode"}, {key: "keyword", label: "merchantKeyword"}] as const).map(column => {
                    const direction = ruleSort?.key === column.key ? ruleSort.direction : null;
                    return <th key={column.key} scope="col" aria-sort={direction === "asc" ? "ascending" : direction === "desc" ? "descending" : "none"}>
                        <button type="button" className="budget-sort-button" aria-pressed={direction !== null} onClick={() => {setRuleOffset(0); setRuleSort(previous => ({key: column.key, direction: previous?.key === column.key && previous.direction === "asc" ? "desc" : "asc"}));}}>
                            {text(column.label)}{direction === "asc" ? <ArrowUp size={13} aria-hidden="true"/> : direction === "desc" ? <ArrowDown size={13} aria-hidden="true"/> : <ArrowUpDown size={13} aria-hidden="true"/>}
                        </button>
                    </th>;
                })}<th>{text("ruleStatus")}</th><th>{text("actions")}</th></tr></thead>
                <tbody>{pageRules.map(rule => {const tag = config.tags.find(value => value.id === rule.tag_id); return <tr key={rule.id}>
                    <td>{tag ? <ExpenseTagBadge tag={tag}/> : text("tagUnavailable")}</td><td>{text(rule.match === "equals" ? "merchantEquals" : "merchantContains")}</td><td><span className="merchant-rule-keyword" title={rule.keyword}>{rule.keyword}</span></td><td>{text(rule.enabled && tag ? "ruleEnabled" : "ruleDisabled")}</td><td>{admin && <button className="text-button" onClick={() => open({type: "rule", rule})}>{text("edit")}</button>}</td>
                </tr>;})}</tbody>
            </table></div><Pager offset={pageOffset} count={pageRules.length} total={rules.length} pageSize={rulePageSize} onChange={setRuleOffset} onPageSizeChange={setRulePageSize}/></> : <Empty title={text("noMerchantRules")}>{text("merchantExamples")}</Empty>}
        </section>}
        {mergePlan && <RuleMergeModal plan={mergePlan} tags={config.tags} close={() => setMergePlan(null)} saved={result => {setMergeResult(result); setMergePlan(null); setRuleOffset(0); refresh();}}/>}
        {stage === "routing" && <section className="panel"><div className="section-heading"><div><h3>{text("budgetTagRouting")}</h3><p>{text("routingHelp")}</p></div></div>{config.routing_targets?.length ? <div className="routing-project-list">{config.routing_targets.map(target => <article key={target.name}><div><strong>{target.name}</strong><small className="muted shared-route-years">{target.years.length ? text("routingYears", {years: target.years.join(" · ")}) : text("routingFutureYears")}</small><div className="budget-tag-list">{config.tags.filter(tag => target.tag_ids.includes(tag.id)).map(tag => <ExpenseTagBadge key={tag.id} tag={tag}/>)}{!config.tags.some(tag => target.tag_ids.includes(tag.id)) && <small className="muted">{text("noRoutingTags")}</small>}</div></div>{admin && <button disabled={!config.tags.length} onClick={() => open({type: "route", target})}>{text("configureRouting")}</button>}</article>)}</div> : <Empty title={text("noBudgetProjects")}/>}<p className="footnote">{text("routingDoesNotMove")}</p></section>}
    </>;
}

function RuleMergeModal({plan, tags, close, saved}: {plan: RuleMergePlan; tags: ExpenseTag[]; close: () => void; saved: (result: RuleMergeResult) => void}) {
    const text = useTranslations("distribution");
    const {organization} = useWorkspace();
    const action = useAction();
    return <Modal title={text("mergeMerchantRules")} onClose={close} busy={action.busy}>
        <form onSubmit={event => {event.preventDefault(); if (!plan.groups.length) return; void action.run(async () => {
            const result = await write<RuleMergeResult>(`/organizations/${organization.id}/distribution/rules/merge-auto`, "POST", {rules: plan.rules});
            saved(result);
        });}}>
            {plan.groups.length ? <>
                <p>{text("ruleMergePreview", {before: plan.before, after: plan.after, groups: plan.groups.length})}</p>
                {plan.groups.map(group => {const tag = tags.find(value => value.id === group.tag_id); return <div key={group.rules[0].id} className="rule-merge-preview">
                    {tag && <ExpenseTagBadge tag={tag}/>}
                    <p>{text(group.match === "equals" ? "merchantEquals" : "merchantContains")} · {text(group.enabled ? "ruleEnabled" : "ruleDisabled")}</p>
                    <ul>{group.rules.map(rule => <li key={rule.id}>{rule.keyword}</li>)}</ul>
                    <strong>{group.keyword}</strong>
                </div>;})}
            </> : <p role="status">{text("noMergeableRules")}</p>}
            <ErrorNotice error={action.error}/>
            <div className="form-actions"><button type="button" disabled={action.busy} onClick={close}>{text("cancel")}</button><button className="primary" disabled={action.busy || !plan.groups.length}><Merge size={15}/>{text("mergeMerchantRules")}</button></div>
        </form>
    </Modal>;
}

export function ClassificationModal({dialog, config, close, saved}: {dialog: ClassificationDialog; config: ClassificationConfig; budget?: Budget; close: () => void; saved: (removedTagId?: string) => void}) {
    const text = useTranslations("distribution");
    const {organization} = useWorkspace();
    const action = useAction();
    const base = `/organizations/${organization.id}/distribution`;
    const initialIds = dialog.type === "labels" ? dialog.rows[0]?.tags.filter(tag => dialog.rows.every(row => row.tags.some(value => value.id === tag.id))).map(tag => tag.id) ?? [] : dialog.type === "route" ? dialog.target.tag_ids : [];
    const [ids, setIds] = useState(initialIds.filter(id => config.tags.some(tag => tag.id === id)));
    const [useRules, setUseRules] = useState(false);
    const title = text(dialog.type === "tag" ? dialog.tag ? "editExpenseTag" : "addExpenseTag" : dialog.type === "rule" ? dialog.rule ? "editMerchantRule" : "addMerchantRule" : dialog.type === "route" ? "configureRouting" : "labelSelected");
    const remove = dialog.type === "tag" && dialog.tag ? {path: `${base}/tags/${dialog.tag.id}/delete`, version: dialog.tag.version} : dialog.type === "rule" && dialog.rule ? {path: `${base}/rules/${dialog.rule.id}/delete`, version: dialog.rule.version} : null;
    return <Modal title={title} onClose={close} busy={action.busy}><form onSubmit={event => {event.preventDefault(); const values = new FormData(event.currentTarget); void action.run(async () => {
        if (dialog.type === "tag") await write(dialog.tag ? `${base}/tags/${dialog.tag.id}` : `${base}/tags`, dialog.tag ? "PUT" : "POST", {name: values.get("name"), color: values.get("color"), ...(dialog.tag ? {version: dialog.tag.version} : {})});
        if (dialog.type === "rule") await write(dialog.rule ? `${base}/rules/${dialog.rule.id}` : `${base}/rules`, dialog.rule ? "PUT" : "POST", {keyword: values.get("keyword"), match: values.get("match"), tag_id: values.get("tag"), enabled: values.get("enabled") === "on", ...(dialog.rule ? {version: dialog.rule.version} : {})});
        if (dialog.type === "route") await write(`${base}/routing`, "PUT", {item_name: dialog.target.name, version: dialog.target.version, tag_ids: ids});
        if (dialog.type === "labels") await write(`${base}/labels`, "PUT", {items: dialog.rows.map(row => ({consumption_id: row.consumption.id, version: row.consumption.version, tag_ids: useRules ? [] : ids, use_rules: useRules}))});
        saved();
    });}}>{dialog.type === "tag" && <><label>{text("tagName")}<input name="name" required maxLength={120} defaultValue={dialog.tag?.name} autoFocus/></label><label>{text("tagColor")}<input name="color" className="color-input" type="color" defaultValue={dialog.tag?.color ?? nextTagColor(config.tags, config.group_order)}/></label><p className="muted">{text("deleteExpenseTagHelp")}</p></>}{dialog.type === "rule" && <><label>{text("merchantKeyword")}<textarea name="keyword" required rows={6} maxLength={4000} defaultValue={dialog.rule?.keyword ?? dialog.merchant} placeholder={text("merchantExample")} autoFocus/><small className="muted">{text("merchantKeywordHelp")}</small></label><label>{text("matchMode")}<select name="match" defaultValue={dialog.rule?.match ?? "contains"}><option value="contains">{text("merchantContains")}</option><option value="equals">{text("merchantEquals")}</option></select></label><ExpenseTagSelect tags={config.tags} initialId={dialog.rule?.tag_id ?? ""}/><label className="checkbox-label merchant-rule-enabled"><input name="enabled" type="checkbox" defaultChecked={dialog.rule?.enabled ?? true}/>{text("ruleEnabled")}</label><p className="muted">{text("merchantRuleHelp")}</p></>}{(dialog.type === "labels" || dialog.type === "route") && <><p>{dialog.type === "route" ? dialog.target.name : text("selectedCount", {count: dialog.rows.length})}</p><p className="muted">{text(dialog.type === "route" ? "routingHelp" : "manualTagHelp")}</p>{dialog.type === "labels" && <label className="checkbox-label"><input type="checkbox" checked={useRules} onChange={event => setUseRules(event.target.checked)}/>{text("restoreMerchantRules")}</label>}<fieldset className="budget-tag-options" disabled={useRules}><legend>{text("expenseTags")}</legend>{config.tags.map(tag => <label key={tag.id} className="checkbox-label"><input type="checkbox" checked={ids.includes(tag.id)} onChange={event => setIds(previous => event.target.checked ? [...previous, tag.id] : previous.filter(id => id !== tag.id))}/><ExpenseTagBadge tag={tag}/></label>)}</fieldset></>}<ErrorNotice error={action.error}/><div className="form-actions">{remove && <button type="button" className="danger-text" disabled={action.busy} onClick={() => void action.run(async () => {await write(remove.path, "POST", {version: remove.version}); saved(dialog.type === "tag" ? dialog.tag?.id : undefined);})}>{text("delete")}</button>}<button type="button" disabled={action.busy} onClick={close}>{text("cancel")}</button><button className="primary" disabled={action.busy}>{text("save")}</button></div></form></Modal>;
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
