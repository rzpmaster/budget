"use client";
import {useFormatter} from "next-intl";

/** Calendar month names, never a numeric duration such as "1 month". */
export function useMonthName() {
  const formatter = useFormatter();
  return (month: number, width: "long" | "short" = "long") => formatter.dateTime(
    new Date(Date.UTC(2000, month - 1, 1)), {month: width, timeZone: "UTC"},
  );
}
