// Monetary arithmetic uses integer ten-thousandths. Number is used only for chart geometry.
export function units(value: string): bigint {
  const negative = value.startsWith("-");
  const [whole = "0", fraction = ""] = value.replace(/^-/, "").split(".");
  if (!/^\d+$/.test(whole || "0") || !/^\d{0,4}$/.test(fraction)) return 0n;
  const result = BigInt(whole || "0") * 10000n + BigInt(fraction.padEnd(4, "0"));
  return negative ? -result : result;
}
export function decimal(value: bigint): string {
  const sign = value < 0n ? "-" : "";
  const absolute = value < 0n ? -value : value;
  return `${sign}${absolute / 10000n}.${String(absolute % 10000n).padStart(4, "0")}`;
}
export function money(value: string | null, currency = "CNY", locale = "zh-CN"): string {
  if (value === null) return "待填写";
  const parsed = units(value); const absolute = parsed < 0n ? -parsed : parsed;
  const minimum = currency === "JPY" ? 0 : 2;
  const fraction = String(absolute % 10000n).padStart(4, "0").replace(/0+$/, "").padEnd(minimum, "0");
  return `${parsed < 0n ? "−" : ""}${currency} ${new Intl.NumberFormat(locale).format(absolute / 10000n)}${fraction ? `.${fraction}` : ""}`;
}
export function today(timezone: string) { return new Intl.DateTimeFormat("sv-SE", { timeZone: timezone, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date()); }
