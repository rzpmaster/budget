import type { BudgetItem, TransactionItem } from "./types";

export const monthlyBudgets: BudgetItem[] = [
  { id: "food", name: "餐饮", budget: 2400, actual: 1986, color: "#d65a3a", status: "warning" },
  { id: "home", name: "房租水电", budget: 5200, actual: 4860, color: "#d5a33f", status: "warning" },
  { id: "fun", name: "娱乐", budget: 800, actual: 428, color: "#395f6b", status: "normal" },
  { id: "traffic", name: "交通", budget: 600, actual: 672, color: "#75826a", status: "over" },
];

export const projectBudgets: BudgetItem[] = [
  {
    id: "trip",
    name: "秋日川西",
    budget: 12000,
    actual: 7840,
    color: "#d65a3a",
    status: "normal",
    meta: "10月 · 2人",
  },
  {
    id: "study",
    name: "书房焕新",
    budget: 6500,
    actual: 5980,
    color: "#395f6b",
    status: "warning",
    meta: "跨月项目",
  },
];

export const transactions: TransactionItem[] = [
  { id: "1", merchant: "山野小馆", category: "餐饮", date: "今天 12:36", amount: 168, color: "#d65a3a", project: "秋日川西" },
  { id: "2", merchant: "地铁出行", category: "交通", date: "今天 08:12", amount: 6, color: "#75826a" },
  { id: "3", merchant: "城市电力", category: "房租水电", date: "昨天", amount: 326, color: "#d5a33f" },
  { id: "4", merchant: "银幕电影", category: "娱乐", date: "9月15日", amount: 98, color: "#395f6b" },
];

