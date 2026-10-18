import type {ExpenseTag, ExpenseTagGroupKey} from "@/shared/types";

export function compareTagNames(locale: string) {
    return new Intl.Collator(locale, {numeric: true, sensitivity: "base"}).compare;
}

const expenseTagPalette = ["#b42222", "#b49f22", "#4cb422", "#22b476", "#2276b4", "#4c22b4", "#b4229f"];
export const EXPENSE_TAG_GROUP_LIMIT = expenseTagPalette.length;

export function expenseTagGroupColor(position: number) {
    return expenseTagPalette[position % expenseTagPalette.length];
}

export function nextExpenseTagGroupKey(tags: ExpenseTag[], order: readonly ExpenseTagGroupKey[] = []) {
    const keys = [...order, ...tags.map(tag => tag.group_key ?? "group-1")];
    const maximum = keys.reduce((current, key) => {
        const match = /^group-(\d+)$/.exec(key);
        const value = match ? Number(match[1]) : 0;
        return Number.isSafeInteger(value) ? Math.max(current, value) : current;
    }, 0);
    return `group-${maximum + 1}`;
}

export function groupExpenseTags(tags: ExpenseTag[], locale: string, includeEmpty = false, order: readonly ExpenseTagGroupKey[] = []) {
    const compare = compareTagNames(locale);
    const explicitKeys = [...new Set(tags.flatMap(tag => tag.group_key ? [tag.group_key] : []))];
    const firstKey = order.find(key => explicitKeys.includes(key)) ?? explicitKeys[0] ?? order[0] ?? "group-1";
    const grouped = new Map<ExpenseTagGroupKey, ExpenseTag[]>();
    for (const tag of tags) {
        const key = tag.group_key ?? firstKey;
        const items = grouped.get(key) ?? [];
        items.push(tag);
        grouped.set(key, items);
    }
    const keys = [...new Set([...order.filter(key => includeEmpty || grouped.has(key)), ...grouped.keys()])];
    return keys.map((key, index) => ({key, color: expenseTagGroupColor(index),
        tags: (grouped.get(key) ?? []).sort((left, right) => compare(left.name, right.name) || left.id.localeCompare(right.id)),
    }));
}

export function reorderExpenseTagGroups(groups: readonly ExpenseTagGroupKey[], source: ExpenseTagGroupKey, target: ExpenseTagGroupKey) {
    const next = [...groups];
    const sourceIndex = next.indexOf(source);
    const targetIndex = next.indexOf(target);
    if (sourceIndex < 0 || targetIndex < 0 || sourceIndex === targetIndex) return next;
    next.splice(targetIndex, 0, ...next.splice(sourceIndex, 1));
    return next;
}

export function groupedTagColors(groups: ReturnType<typeof groupExpenseTags>) {
    return groups.flatMap((group, groupIndex) => group.tags.map((tag, index) => {
        const baseColor = expenseTagGroupColor(groupIndex);
        const shade = group.tags.length < 2 ? 0 : -0.18 + index / (group.tags.length - 1) * 0.54;
        const color = "#" + [1, 3, 5].map(offset => {
            const channel = Number.parseInt(baseColor.slice(offset, offset + 2), 16);
            const target = shade < 0 ? 0 : 255;
            return Math.round(channel + (target - channel) * Math.abs(shade)).toString(16).padStart(2, "0");
        }).join("");
        return {id: tag.id, version: tag.version, color};
    }));
}
