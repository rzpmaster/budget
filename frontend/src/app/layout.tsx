import messages from "../../messages/zh-CN.json";
import type { Metadata } from "next";
import "./globals.css";
import "./responsive.css";
export const metadata: Metadata = { title: messages.metadata.title, description: messages.metadata.description };
export default function Layout({children}: {children: React.ReactNode}) { return <html lang="zh-CN"><body>{children}</body></html>; }
