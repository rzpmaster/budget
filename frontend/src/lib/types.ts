export type BudgetStatus = "normal" | "warning" | "over" | "idle";

export interface BudgetItem {
  id: string;
  name: string;
  budget: number;
  actual: number;
  color: string;
  status: BudgetStatus;
  meta?: string;
}

export interface TransactionItem {
  id: string;
  merchant: string;
  category: string;
  date: string;
  amount: number;
  color: string;
  project?: string;
}

