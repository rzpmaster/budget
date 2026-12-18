export interface User { id: string; email: string; is_super_admin: boolean }
export interface Organization { id: string; name: string; currency: string; timezone: string; role: "admin" | "member"; consumption_access: "read_only" | "edit" }
export interface Member { user_id: string; email: string; role: string; consumption_access: "read_only" | "edit" }
export interface Consumption { id: string; created_by: string; occurred_on: string; occurred_time?: string | null; accounting_on: string; amount: string; currency: string; kind: "expense" | "refund"; merchant: string; description: string; status: string; source: string; version: number; refunded_amount?: string; net_amount?: string | null; refund_status?: "none" | "partial" | "full" }
export interface DetailConsumption extends Consumption { refunds: Consumption[]; tags: ExpenseTag[] }
export interface Allocation { month: number; amount: string }
export interface BudgetTag { id: string; name: string; color: string; group_key?: ExpenseTagGroupKey | null }
export interface BudgetItem { tags: BudgetTag[]; id: string; parent_id: string | null; name: string; amount: string | null; effective_amount: string | null; color: string; icon: string; description: string; active: boolean; sort_order: number; allocations: Allocation[] }
export interface Budget { id: string; year: number; name: string; currency: string; description: string; status: "draft" | "locked"; version: number; locked_at: string | null; total: string | null; items: BudgetItem[]; tags: BudgetTag[]; group_order?: ExpenseTagGroupKey[] }
export type ExpenseTagGroupKey = string;
export interface ExpenseTag { id: string; name: string; color: string; version: number; group_key?: ExpenseTagGroupKey | null }
export interface MerchantTagRule { id: string; keyword: string; match: "contains" | "equals"; tag_id: string; enabled: boolean; version: number }
export interface SharedRoutingTarget { name: string; version: number; tag_ids: string[]; years: number[] }
export interface ClassificationConfig { routing_targets: SharedRoutingTarget[]; tags: ExpenseTag[]; rules: MerchantTagRule[]; routes: Record<string, string[]>; group_order?: ExpenseTagGroupKey[]; group_order_version?: number }
export interface Distribution { tags: ExpenseTag[]; tag_source: "manual" | "rule" | "none"; candidates: { item_id: string; name: string; tag_ids: string[] }[]; consumption: Consumption; state: "project" | "outside" | "unclassified"; budget_id: string | null; item_id: string | null; reason: string }
export interface Page<T> { items: T[]; total: number }
export interface Signal { code: string; label: string; icon: string }
export interface Totals { expenses: string; refunds: string; net: string; project_net: string; outside_net: string; unclassified_net: string; confirmed_count: number; pending_count: number; pending_net: string }
export interface MonthlyPoint { month: number; planned: string | null; totals: Totals }
export interface ExpenseTagSpending extends ExpenseTag { amount: string; count: number }
export interface ExecutionItem { expense_tags: ExpenseTagSpending[]; monthly_expense_tags: ExpenseTagSpending[]; tags: BudgetTag[]; id: string; parent_id: string | null; name: string; active: boolean; color: string; planned: string | null; actual: string | null; remaining: string | null; usage_percent: string | null; signal: Signal; monthly_planned: string | null; monthly_actual: string | null; monthly_variance: string | null; monthly_signal: Signal; months: MonthlyPoint[] }
export interface TagExecution extends ExecutionItem { item_count: number }
export interface Overview { tag_items: TagExecution[]; year: number; month: number; currency: string; annual: Totals; selected_month: Totals; budget: { id: string; name: string; status: string; planned: string | null; assigned_actual: string | null; remaining: string | null; usage_percent: string | null; over_count: number; warning_count: number } | null; items: ExecutionItem[]; months: MonthlyPoint[] }
