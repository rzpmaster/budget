"use client";
import {useState} from "react";
import {closestCenter, DndContext, DragOverlay, KeyboardSensor, PointerSensor, pointerWithin, useDraggable, useDroppable, useSensor, useSensors} from "@dnd-kit/core";
import {useLocale, useTranslations} from "next-intl";
import {ArrowUpDown, ChevronDown, GripVertical, Pencil, Plus, RotateCcw} from "lucide-react";
import {useAction} from "@/shared/hooks";
import {ErrorNotice} from "@/shared/ui";
import type {ExpenseTag, ExpenseTagGroupKey} from "@/shared/types";
import {EXPENSE_TAG_GROUP_LIMIT, expenseTagGroupColor, groupedTagColors, groupExpenseTags, nextExpenseTagGroupKey, reorderExpenseTagGroups} from "./tag-order";

type TagGroup = ReturnType<typeof groupExpenseTags>[number];

function DraggableTag({tag, canEdit, busy, count, edit}: {tag: ExpenseTag; canEdit: boolean; busy: boolean; count?: number; edit: () => void}) {
    const text = useTranslations("distribution");
    const {attributes, listeners, setNodeRef, setActivatorNodeRef, isDragging} = useDraggable({id: tag.id, disabled: !canEdit || busy});
    return <div ref={setNodeRef} className="budget-tag-card expense-tag-draggable" style={{borderLeftColor: tag.color}} data-dragging={isDragging || undefined}>
        {canEdit && <button ref={setActivatorNodeRef} type="button" className="icon-button expense-tag-drag-handle" disabled={busy} {...attributes} {...listeners} aria-label={text("dragExpenseTag", {name: tag.name})} title={text("dragExpenseTag", {name: tag.name})}><GripVertical size={15}/></button>}
        <button type="button" className="expense-tag-edit" disabled={!canEdit || busy} onClick={edit}><span className="budget-tag-swatch" style={{background: tag.color}}/><span className="budget-tag-card-name">{tag.name}</span>{count !== undefined && <span className="budget-tag-count">{count}</span>}{canEdit && <Pencil size={12}/>}</button>
    </div>;
}

function TagGroupDropZone({group, number, canEdit, busy, counts, edit}: {group: TagGroup; number: number; canEdit: boolean; busy: boolean; counts?: Readonly<Record<string, number>>; edit: (tag: ExpenseTag) => void}) {
    const text = useTranslations("distribution");
    const {setNodeRef: setDropRef, isOver} = useDroppable({id: group.key, disabled: !canEdit || busy, data: {reorderable: group.tags.length > 0}});
    const {attributes, listeners, setNodeRef: setDragRef, setActivatorNodeRef, isDragging} = useDraggable({id: `tag-group:${group.key}`, data: {type: "group", groupKey: group.key}, disabled: !canEdit || busy || !group.tags.length});
    return <div ref={node => {setDropRef(node); setDragRef(node);}} className="expense-tag-group" role="group" aria-label={text("expenseTagGroupNumber", {number})} data-drop-active={isOver || undefined} data-reorderable={canEdit && group.tags.length > 0 || undefined} data-group-dragging={isDragging || undefined}>
        {canEdit && group.tags.length > 0 && <button ref={setActivatorNodeRef} type="button" className="icon-button expense-tag-group-handle" disabled={busy} {...attributes} {...listeners} aria-label={text("dragExpenseTagGroup", {number})} title={text("dragExpenseTagGroup", {number})}><ArrowUpDown size={15}/></button>}
        <div className="budget-tag-cards expense-tag-group-content">{group.tags.map(tag => <DraggableTag key={tag.id} tag={tag} canEdit={canEdit} busy={busy} count={counts?.[tag.id]} edit={() => edit(tag)}/>)}{!group.tags.length && <Plus size={18} aria-hidden="true"/>}</div>
    </div>;
}

export function TagManager({id, title, description, addLabel, emptyLabel, tags, groupOrder, canEdit, counts, onAdd, onEdit, onMove, onReorder, onReset}: {
    id: string;
    title: string;
    description: string;
    addLabel: string;
    emptyLabel: string;
    tags: ExpenseTag[];
    groupOrder?: ExpenseTagGroupKey[];
    canEdit: boolean;
    counts?: Readonly<Record<string, number>>;
    onAdd: () => void;
    onEdit: (tag: ExpenseTag) => void;
    onMove: (tag: ExpenseTag, group: ExpenseTagGroupKey) => Promise<void>;
    onReorder: (groups: ExpenseTagGroupKey[]) => Promise<void>;
    onReset: (items: ReturnType<typeof groupedTagColors>) => Promise<void>;
}) {
    const text = useTranslations("distribution");
    const locale = useLocale();
    const action = useAction();
    const sensors = useSensors(useSensor(PointerSensor, {activationConstraint: {distance: 6}}), useSensor(KeyboardSensor));
    const [activeTagId, setActiveTagId] = useState<string | null>(null);
    const [activeGroupKey, setActiveGroupKey] = useState<ExpenseTagGroupKey | null>(null);
    const [newGroupKey, setNewGroupKey] = useState<ExpenseTagGroupKey | null>(null);
    const [status, setStatus] = useState("");
    const groups = groupExpenseTags(tags, locale, false, groupOrder);
    const activeTag = tags.find(tag => tag.id === activeTagId);
    const activeGroup = groups.find(group => group.key === activeGroupKey);
    const emptyGroup = activeTag && newGroupKey && groups.length < EXPENSE_TAG_GROUP_LIMIT ? {key: newGroupKey, color: expenseTagGroupColor(groups.length), tags: [] as ExpenseTag[]} : undefined;
    const displayedGroups = emptyGroup ? [...groups, emptyGroup] : groups;
    const dragging = !!activeTag || !!activeGroup;
    function stopDragging() {setActiveTagId(null); setActiveGroupKey(null); setNewGroupKey(null);}

    return <details className="panel expense-tag-manager">
        <summary className="expense-tag-expander-summary">
            <h3>{title}</h3>
            {canEdit && <button type="button" className="expense-tag-add" disabled={action.busy || dragging} onClick={event => {event.preventDefault(); event.stopPropagation(); onAdd();}}><Plus size={15}/>{addLabel}</button>}
            <ChevronDown size={18}/>
            {tags.length > 0 && <div className="expense-tag-preview">{groups.flatMap(group => group.tags).map(tag => <span key={tag.id} className="budget-tag" title={tag.name} style={{borderColor: tag.color}}><i style={{background: tag.color}}/><span className="expense-tag-preview-name">{tag.name}</span></span>)}</div>}
        </summary>
        <div className="expense-tag-expander-body">
            <div className="section-heading"><div><p>{description}</p></div>{canEdit && <button type="button" disabled={action.busy || dragging || !tags.length || groups.length > EXPENSE_TAG_GROUP_LIMIT} onClick={() => void action.run(async () => {setStatus(""); await onReset(groupedTagColors(groups)); setStatus(text("resetTagColorsResult", {count: tags.length}));})}><RotateCcw size={15}/>{text("resetTagColors")}</button>}</div>
            <ErrorNotice error={action.error}/>
            {groups.length >= EXPENSE_TAG_GROUP_LIMIT && <p className="muted" role="status">{text("expenseTagGroupLimit", {count: EXPENSE_TAG_GROUP_LIMIT})}</p>}
            {status && <p className="rule-transfer-result" role="status">{status}</p>}
            <DndContext id={id} sensors={sensors} collisionDetection={args => {
                const droppableContainers = args.active.data.current?.type === "group" ? args.droppableContainers.filter(container => container.data.current?.reorderable) : args.droppableContainers;
                const candidates = {...args, droppableContainers};
                return args.pointerCoordinates ? pointerWithin(candidates) : closestCenter(candidates);
            }} accessibility={{screenReaderInstructions: {draggable: text("dragExpenseTagInstructions")}}} onDragStart={({active}) => {
                if (active.data.current?.type === "group") setActiveGroupKey(active.data.current.groupKey);
                else {setActiveTagId(String(active.id)); setNewGroupKey(nextExpenseTagGroupKey(tags, groupOrder));}
                setStatus(""); action.clear();
            }} onDragCancel={stopDragging} onDragEnd={({active, over}) => {
                stopDragging();
                if (!canEdit || action.busy || !over) return;
                if (active.data.current?.type === "group") {
                    const source = active.data.current.groupKey as ExpenseTagGroupKey;
                    const target = groups.find(group => group.key === over.id);
                    if (!target || source === target.key) return;
                    void action.run(async () => {await onReorder(reorderExpenseTagGroups(groups.map(group => group.key), source, target.key)); setStatus(text("expenseTagGroupsReordered"));});
                    return;
                }
                const tag = tags.find(value => value.id === active.id);
                const target = displayedGroups.find(group => group.key === over.id);
                if (!tag || !target || target.tags.some(value => value.id === tag.id)) return;
                void action.run(async () => {await onMove(tag, target.key); setStatus(text("expenseTagMoved", {name: tag.name}));});
            }}>
                <div className="expense-tag-groups">{displayedGroups.map((group, index) => <TagGroupDropZone key={group.key} group={group} number={index + 1} canEdit={canEdit} busy={action.busy} counts={counts} edit={onEdit}/>)}</div>
                <DragOverlay>{activeTag ? <div className="budget-tag-card expense-tag-drag-overlay" style={{borderLeftColor: activeTag.color}}><span className="budget-tag-swatch" style={{background: activeTag.color}}/><span className="budget-tag-card-name">{activeTag.name}</span></div> : activeGroup ? <div className="expense-tag-group-overlay" aria-hidden="true">{activeGroup.tags.map(tag => <span key={tag.id} className="budget-tag" style={{borderColor: tag.color}}><i style={{background: tag.color}}/>{tag.name}</span>)}</div> : null}</DragOverlay>
            </DndContext>
            {!tags.length && <p className="muted">{emptyLabel}</p>}
        </div>
    </details>;
}