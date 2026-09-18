import type { Metadata } from "next";
import "./globals.css";
import "./plan.css";
import "./settings.css";

export const metadata: Metadata = {
  title: "予算 · 家庭预算工作台",
  description: "让每一笔计划与消费都有清楚的去处",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}
