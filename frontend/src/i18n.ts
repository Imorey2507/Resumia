import { english } from "./translations";

export type Language = "en" | "zh";
const storageKey = "applyforintern-language";

// English is the default for a browser that has not chosen a language.
function initialLanguage(): Language {
  try {
    return localStorage.getItem(storageKey) === "zh" ? "zh" : "en";
  } catch {
    return "en";
  }
}

let language = initialLanguage();

export function getLanguage(): Language {
  return language;
}

export function setLanguage(next: Language) {
  language = next;
  try {
    localStorage.setItem(storageKey, next);
  } catch {
    // The selection still works for this session if storage is unavailable.
  }
  updateDocumentLanguage();
}

export function t(message: string): string {
  if (language === "zh") return message;
  if (Object.hasOwn(english, message)) return english[message];
  return message;
}

export function dateLocale(): string {
  return language === "zh" ? "zh-CN" : "en-US";
}

function updateDocumentLanguage() {
  document.documentElement.lang = dateLocale();
  document.title = "Resumia · " + t("实习申请工作台");
}

updateDocumentLanguage();
