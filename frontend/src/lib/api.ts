const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000/api/v1";

export interface ApiCategory { id: string; name: string; color: string; icon: string; status: string }
export interface ApiTransaction {
  id: string; transaction_at: string; merchant_name: string; description: string;
  amount: string; currency: string; transaction_type: string; category_id: string;
  budget_project_id: string | null; plan_item_id: string | null; expense_owner_type: string; status: string;
  source: string; version: number; category: ApiCategory;
}
export interface ApiBudgetItem { id: string; name: string; budget: string; actual: string; variance: string; usage_percent: string | null; status: string; color?: string | null }
export interface ApiOverview { month: string; total_spending: string; pending_count: number; monthly_budgets: ApiBudgetItem[]; projects: ApiBudgetItem[] }
export interface ApiAllocation { month: number; amount: string }
export interface ApiPlanItem { id:string; name:string; total_amount:string; parent_id:string|null; category_id:string|null; color:string; icon:string; description:string; sort_order:number; status:string; version:number; allocations:ApiAllocation[] }
export interface ApiPlan { id:string; year:number; name:string; currency:string; description:string; status:string; version:number; items:ApiPlanItem[] }
export interface ApiPlanExecutionItem { id:string; parent_id:string|null; name:string; total_amount:string; actual:string; variance:string; usage_percent:string|null; status:string; monthly_planned:string|null; monthly_actual:string; monthly_hint:string; color:string }
export interface ApiPlanOverview { plan_id:string; year:number; name:string; status:string; month:number; total_planned:string; total_actual:string; variance:string; pending_count:number; unassigned_count:number; items:ApiPlanExecutionItem[] }

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const organization = typeof window === 'undefined' ? '' : sessionStorage.getItem('organization') ?? '';
  const response = await fetch(`${API_URL}${path}`, { ...init, credentials: 'include', headers: { "Content-Type": "application/json", 'X-Organization-Id': organization, ...init?.headers } });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(typeof body?.detail === 'string' ? body.detail : `请求失败：${response.status}`);
  }
  return response.json() as Promise<T>;
}

export const api = {
  organizations: () => request<{id:string;name:string;role:string}[]>('/auth/organizations'),
  createOrganization: (name:string) => request<{id:string;name:string;role:string}>('/auth/organizations',{method:'POST',body:JSON.stringify({name})}),
  invite: (email:string) => request<{token:string}>('/auth/invitations',{method:'POST',body:JSON.stringify({email})}),
  acceptInvite: (token:string) => request('/auth/invitations/accept',{method:'POST',body:JSON.stringify({token})}),
  logout: () => request('/auth/logout',{method:'POST'}),
  me: () => request<{email:string;role:string}>('/auth/me'),
  authStatus: () => request<{needs_setup:boolean}>('/auth/status'),
  login: (email:string,password:string,setup:boolean) => request('/auth/'+(setup?'register':'login'),{method:'POST',body:JSON.stringify({email,password})}),
  projects: () => request<{id:string;name:string;amount:string;version:number}[]>('/budget-projects'),
  adjustProject: (id:string, amount:string, reason:string, version:number) => request(`/budget-projects/${id}/amount`,{method:'PUT',body:JSON.stringify({amount,reason,version})}),
  audit: () => request<{id:string;action:string;created_at:string;before_json:string;after_json:string}[]>('/audit-logs'),
  createCategory: (name:string) => request('/categories',{method:'POST',body:JSON.stringify({name})}),
  updateTransaction: (item: ApiTransaction) => request<ApiTransaction>(`/transactions/${item.id}`, {method:'PUT',body:JSON.stringify(item)}),
  deleteTransaction: (id: string, version: number) => request(`/transactions/${id}?version=${version}`, {method:'DELETE'}),
  createProject: (name: string, amount: string) => request('/budget-projects', {method: 'POST', body: JSON.stringify({name, amount})}),
  createMonthly: (category_id: string, base_amount: string, month: string) => request('/monthly-budgets', {method: 'POST', body: JSON.stringify({category_id, base_amount, effective_from_month: `${month}-01`})}),
  plans: () => request<ApiPlan[]>('/plans'),
  createPlan: (year:number, name:string) => request<ApiPlan>('/plans',{method:'POST',body:JSON.stringify({year,name,status:'active'})}),
  createPlanItem: (planId:string, payload:{name:string;total_amount:string;parent_id?:string|null;color?:string;allocations?:ApiAllocation[]}) => request<ApiPlanItem>(`/plans/${planId}/items`,{method:'POST',body:JSON.stringify(payload)}),
  updatePlanItem: (itemId:string, payload:{name:string;total_amount:string;parent_id:string|null;category_id:string|null;color:string;icon:string;description:string;sort_order:number;version:number;allocations?:ApiAllocation[]}) => request<ApiPlanItem>(`/plan-items/${itemId}`,{method:'PUT',body:JSON.stringify(payload)}),
  reorderPlanItems: (planId:string, groups:{parent_id:string;item_ids:string[]}[]) => request<ApiPlanItem[]>(`/plans/${planId}/items/reorder`,{method:'PUT',body:JSON.stringify({groups})}),
  deletePlanItem: (itemId:string, version:number) => request<{status:string}>(`/plan-items/${itemId}?version=${version}`,{method:'DELETE'}),
  setAllocations: (itemId:string, allocations:ApiAllocation[]) => request<ApiPlanItem>(`/plan-items/${itemId}/allocations`,{method:'PUT',body:JSON.stringify(allocations)}),
  planOverview: (month:string) => { const [year,value]=month.split('-'); return request<ApiPlanOverview>(`/plans/overview?year=${year}&month=${value}`); },
  categories: () => request<ApiCategory[]>("/categories"),
  transactions: () => request<ApiTransaction[]>("/transactions"),
  overview: (month: string) => {
    const [year, value] = month.split("-");
    return request<ApiOverview>(`/budget-execution/overview?year=${year}&month=${value}`);
  },
  createTransaction: (payload: { merchant_name: string; amount: string; category_id: string; transaction_at: string; plan_item_id?:string|null }) =>
    request<ApiTransaction>("/transactions", { method: "POST", body: JSON.stringify({ ...payload, description: "", currency: "CNY", transaction_type: "expense", expense_owner_type: "organization" }) }),
};
