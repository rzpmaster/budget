"use client";
import {useEffect, useLayoutEffect, useRef} from "react";

export type AnalysisSession = {
    month: number;
    scope: "year" | "month";
    viewMode: "item" | "tag";
    currency: string;
    hideSmallItems: boolean;
    minimumBudget: string;
    scrollX: number;
    scrollY: number;
    contentHeight: number;
};

export function readAnalysisSession(key: string, month: number, currency: string): AnalysisSession {
    const defaults: AnalysisSession = {month, currency, scope: "year", viewMode: "item", hideSmallItems: false, minimumBudget: "200", scrollX: 0, scrollY: 0, contentHeight: 0};
    if (typeof window === "undefined") return defaults;
    try {
        const value = JSON.parse(sessionStorage.getItem(key) ?? "{}");
        const position = (input: unknown) => typeof input === "number" && Number.isFinite(input) && input >= 0 && input <= 10_000_000 ? input : 0;
        return {
            month: Number.isInteger(value.month) && value.month >= 1 && value.month <= 12 ? value.month : month,
            currency: ["CNY", "USD", "JPY", "HKD", "EUR"].includes(value.currency) ? value.currency : currency,
            hideSmallItems: value.hideSmallItems === true,
            minimumBudget: typeof value.minimumBudget === "string" && /^\d+(\.\d{0,2})?$/.test(value.minimumBudget) && Number.isFinite(Number(value.minimumBudget)) ? value.minimumBudget : "200",
            scope: value.scope === "month" ? "month" : "year",
            viewMode: value.viewMode === "tag" ? "tag" : "item",
            scrollX: position(value.scrollX), scrollY: position(value.scrollY), contentHeight: position(value.contentHeight),
        };
    } catch { return defaults; }
}

export function writeAnalysisSession(key: string, values: Partial<AnalysisSession>) {
    try {
        const previous = JSON.parse(sessionStorage.getItem(key) ?? "{}");
        sessionStorage.setItem(key, JSON.stringify({...previous, ...values}));
    } catch { /* Keep the page usable when browser storage is unavailable. */ }
}

export function useAnalysisScroll(key: string, ready: boolean, initial: AnalysisSession) {
    const restored = useRef(false);
    const fontPositionRestored = useRef(false);
    useLayoutEffect(() => {
        const previous = history.scrollRestoration;
        history.scrollRestoration = "manual";
        return () => { history.scrollRestoration = previous; };
    }, []);
    useLayoutEffect(() => {
        if (!ready || restored.current) return;
        restored.current = true;
        window.scrollTo({left: initial.scrollX, top: initial.scrollY, behavior: "instant"});
    }, [ready, initial]);
    useEffect(() => {
        if (!ready) return;
        const restoreFontPosition = !fontPositionRestored.current;
        let frame = 0;
        let active = true;
        let interacted = false;
        const interactedWithPage = () => {interacted = true;};
        const save = () => {
            frame = 0;
            writeAnalysisSession(key, {
                scrollX: window.scrollX, scrollY: window.scrollY,
                contentHeight: document.querySelector("main.content")?.getBoundingClientRect().height ?? 0,
            });
        };
        const scroll = () => {if (!frame) frame = requestAnimationFrame(save);};
        window.addEventListener("scroll", scroll, {passive: true});
        window.addEventListener("pagehide", save);
        window.addEventListener("wheel", interactedWithPage, {passive: true});
        window.addEventListener("touchstart", interactedWithPage, {passive: true});
        window.addEventListener("keydown", interactedWithPage);
        // Web fonts can change the height after data has rendered.
        void document.fonts.ready.then(() => {
            if (!active) return;
            if (restoreFontPosition && !fontPositionRestored.current && !interacted) window.scrollTo({left: initial.scrollX, top: initial.scrollY, behavior: "instant"});
            fontPositionRestored.current = true;
        });
        return () => {
            active = false;
            cancelAnimationFrame(frame);
            window.removeEventListener("scroll", scroll);
            window.removeEventListener("pagehide", save);
            window.removeEventListener("wheel", interactedWithPage);
            window.removeEventListener("touchstart", interactedWithPage);
            window.removeEventListener("keydown", interactedWithPage);
        };
    }, [key, ready, initial]);
}
