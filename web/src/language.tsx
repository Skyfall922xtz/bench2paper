import { createContext, useContext, useEffect, useState } from "react";
import type { ReactNode } from "react";

import { zhCN } from "./zh-CN";

type Language = "en" | "zh-CN";
const preferenceKey = "bench2paper.language";

export type Translate = (key: string, fields?: Record<string, string | number>) => string;

const LanguageContext = createContext<{ language: Language; setLanguage: (language: Language) => void; t: Translate } | null>(null);

function savedLanguage(): Language {
  try {
    return localStorage.getItem(preferenceKey) === "zh-CN" ? "zh-CN" : "en";
  } catch {
    return "en";
  }
}

export function LanguageProvider({ children }: { children: ReactNode }) {
  const [language, setLanguage] = useState<Language>(savedLanguage);

  useEffect(() => {
    document.documentElement.lang = language;
    document.title = language === "zh-CN" ? "Bench2Paper | 分析工作区" : "Bench2Paper | Analysis workspace";
    try {
      localStorage.setItem(preferenceKey, language);
    } catch {
      // The language still applies to the current page when storage is blocked.
    }
  }, [language]);

  const t: Translate = (key, fields) => {
    const text = language === "zh-CN" && Object.hasOwn(zhCN, key) ? zhCN[key] ?? key : key;
    return fields ? text.replace(/\{(\w+)\}/g, (placeholder, field: string) => String(fields[field] ?? placeholder)) : text;
  };

  return <LanguageContext.Provider value={{ language, setLanguage, t }}>{children}</LanguageContext.Provider>;
}

export function useLanguage() {
  const context = useContext(LanguageContext);
  if (!context) throw new Error("LanguageProvider is required.");
  return context;
}

export function LanguageSelect() {
  const { language, setLanguage } = useLanguage();
  return (
    <select
      className="language-select"
      aria-label={language === "zh-CN" ? "界面语言" : "Interface language"}
      value={language}
      onChange={event => setLanguage(event.target.value === "zh-CN" ? "zh-CN" : "en")}
    >
      <option value="en" lang="en">English</option>
      <option value="zh-CN" lang="zh-CN">简体中文</option>
    </select>
  );
}
