"use client";
import type {CSSProperties} from "react";

type TagKind = "budget" | "expense";
export function tagSurfaceStyle(color: string, kind: TagKind = "expense"): CSSProperties {
    if (kind === "expense") return {background: "var(--surface-soft)", border: `1px solid ${color}`};
    return {background: `color-mix(in srgb, ${color} 9%, var(--surface))`, boxShadow: kind === "budget" ? `inset 2px 0 0 ${color}` : undefined};
}
export function TagBadge({tag, kind = "expense"}: {tag: {name: string; color: string}; kind?: TagKind}) {
    return <span className={`budget-tag tag-badge tag-badge-${kind}`} title={tag.name} style={tagSurfaceStyle(tag.color, kind)}>{kind === "expense" && <i style={{background: tag.color}}/>}{tag.name}</span>;
}
