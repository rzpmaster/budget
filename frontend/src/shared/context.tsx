"use client";
import { createContext, useContext } from "react";
import type { Organization, User } from "./types";
export type Tab = "analysis" | "consumption" | "automatic" | "budget" | "distribution" | "identity" | "settings";
export interface WorkspaceContext { organization: Organization; user: User; year: number; setYear: (year: number) => void; revision: number; refresh: () => void; refreshOrganizations: () => void; navigate: (tab: Tab) => void }
export const Workspace = createContext<WorkspaceContext | null>(null);
export function useWorkspace() { const value = useContext(Workspace); if (!value) throw new Error("Missing workspace"); return value; }
