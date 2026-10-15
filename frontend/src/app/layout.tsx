import type { Metadata } from "next";
import "./globals.css";
import "./responsive.css";
export const metadata: Metadata = { title: "予算 · 把计划变成日常", description: "独立记录消费，认真安排预算。" };
export default function Layout({children}: {children: React.ReactNode}) { return <html lang="zh-CN"><body>{children}</body></html>; }
