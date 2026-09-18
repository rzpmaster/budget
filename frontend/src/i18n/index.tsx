"use client";
import { createContext, useContext, useEffect, useState } from "react";
import zh from "./zh-CN";
import en from "./en-US";

export type Language = "zh-CN" | "en-US";
const messages: Record<Language, unknown> = { "zh-CN": zh, "en-US": en };
const I18nContext = createContext<{language:Language;setLanguage:(value:Language)=>void;t:(key:string,params?:Record<string,string|number>)=>string}|null>(null);

export function I18nProvider({children}:{children:React.ReactNode}) {
  const [language,setLanguageState]=useState<Language>("zh-CN");
  useEffect(()=>{const frame=requestAnimationFrame(()=>{const saved=localStorage.getItem("yusuan-language");if(saved==="zh-CN"||saved==="en-US")setLanguageState(saved);});return()=>cancelAnimationFrame(frame);},[]);
  function setLanguage(value:Language){setLanguageState(value);localStorage.setItem("yusuan-language",value);document.documentElement.lang=value;}
  function t(key:string,params:Record<string,string|number>={}){let value:unknown=messages[language];for(const part of key.split("."))value=(value as Record<string,unknown>)?.[part];return (typeof value==="string"?value:key).replace(/\{(\w+)\}/g,(_,name)=>String(params[name]??`{${name}}`));}
  return <I18nContext.Provider value={{language,setLanguage,t}}>{children}</I18nContext.Provider>;
}
export function useI18n(){const value=useContext(I18nContext);if(!value)throw new Error("useI18n must be used inside I18nProvider");return value;}
