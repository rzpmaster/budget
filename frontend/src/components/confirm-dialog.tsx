"use client";

import { useEffect, useRef } from "react";
import "./confirm-dialog.css";
import { useI18n } from "@/i18n";

export function ConfirmDialog({
  open, eyebrow, title, description, confirmLabel,
  busy = false, onCancel, onConfirm,
}: {
  open: boolean; eyebrow?: string; title: string; description: string;
  confirmLabel?: string; busy?: boolean; onCancel: () => void; onConfirm: () => void | Promise<void>;
}) {
  const {t}=useI18n();
  const cancelRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    cancelRef.current?.focus();
    const close = (event: KeyboardEvent) => { if (event.key === "Escape" && !busy) onCancel(); };
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [open, busy, onCancel]);
  if (!open) return null;
  return <div className="confirm-layer" role="presentation" onMouseDown={event=>{if(event.target===event.currentTarget&&!busy)onCancel();}}>
    <section className="confirm-sheet" role="alertdialog" aria-modal="true" aria-labelledby="confirm-title" aria-describedby="confirm-description">
      <div className="confirm-stamp" aria-hidden="true">!</div>
      <p className="eyebrow">{eyebrow??t("confirm.eyebrow")}</p>
      <h2 id="confirm-title">{title}</h2>
      <p id="confirm-description" className="confirm-copy">{description}</p>
      <div className="confirm-rule"><span>{t("confirm.explicit")}</span></div>
      <div className="confirm-actions">
        <button ref={cancelRef} className="confirm-cancel" type="button" disabled={busy} onClick={onCancel}>{t("confirm.keep")}</button>
        <button className="confirm-danger" type="button" disabled={busy} onClick={onConfirm}>{busy?t("confirm.processing"):confirmLabel??t("confirm.delete")}</button>
      </div>
    </section>
  </div>;
}
