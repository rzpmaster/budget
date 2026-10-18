import zh from "../../messages/zh-CN.json";
import en from "../../messages/en-US.json";

export const catalogs = {"zh-CN": zh, "en-US": en satisfies typeof zh};
export type Locale = keyof typeof catalogs;
export const locales = Object.keys(catalogs) as Locale[];
export function isLocale(value: string | null): value is Locale {
  return value !== null && Object.prototype.hasOwnProperty.call(catalogs, value);
}

declare module "next-intl" {
  interface AppConfig {
    Locale: Locale;
    Messages: typeof zh;
  }
}
