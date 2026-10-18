"use client";
import {useLocale, useTranslations} from "next-intl";
import {money} from "@/shared/money";

export function useMoney() {
  const locale = useLocale();
  const text = useTranslations("common");
  return (value: string | null, currency = "CNY") => value === null ? text("unset") : money(value, currency, locale);
}
