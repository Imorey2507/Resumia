import { t } from "../i18n";
import type { RecordData } from "./shared";

export function splitValues(value: string): string[] {
  const result: string[] = [];
  for (const part of value.split(/[,，;；\n]/)) {
    const text = part.trim();
    if (text) result.push(text);
  }
  return result;
}

export function displayValue(value: unknown): string {
  if (Array.isArray(value)) return value.join(", ");
  if (value !== null && typeof value === "object") return JSON.stringify(value);
  return String(value ?? "");
}

function integer(value: unknown, label: string): number {
  const text = String(value).trim();
  if (!/^\d+$/.test(text) || Number(text) < 1)
    throw new Error(label + t("必须为正整数"));
  return Number(text);
}

export function serializeCriteria(criteria: RecordData): RecordData {
  const result = structuredClone(criteria);
  result.max_items = integer(result.max_items ?? 50, t("搜索条目上限"));
  result.target_qualified = integer(result.target_qualified, t("目标合格数"));
  result.max_rounds = integer(result.max_rounds, t("最多搜索轮数"));
  if (result.max_items > 200) throw new Error(t("搜索条目上限不能超过 200"));
  if (result.max_rounds > 10) throw new Error(t("最多支持 10 轮搜索"));
  if (result.target_qualified > result.max_items)
    throw new Error(t("目标合格数不能超过搜索条目上限"));
  for (const rule of result.rules) {
    if (
      rule.field === "duration_weeks" &&
      !["at_least", "equals"].includes(rule.operator)
    )
      rule.operator = "equals";
    if (rule.field === "start_date") rule.operator = "on_or_after";
    if (rule.field === "end_date") rule.operator = "on_or_before";
    if (typeof rule.value !== "string") continue;
    const value = rule.value.trim();
    if (!value) throw new Error(t("请填写条件值或删除空条件"));
    if (rule.field === "duration_weeks") {
      if (
        !/^\d+(\.\d+)?$/.test(value) ||
        !Number.isFinite(Number(value)) ||
        Number(value) <= 0
      )
        throw new Error(t("实习周数必须为正数，请勿混入字母"));
      rule.value = Number(value);
    } else if (
      ["role", "industry", "location", "company_exclusion"].includes(
        rule.field,
      ) ||
      rule.operator === "range" ||
      ["any_of", "none_of"].includes(rule.operator)
    ) {
      rule.value = splitValues(value);
    } else if (
      ["pay", "work_authorization", "sponsorship"].includes(rule.field)
    ) {
      try {
        rule.value = JSON.parse(value);
      } catch {
        throw new Error(
          t("薪酬请填写金额对象，工作资格或担保请填写 true / false"),
        );
      }
    }
  }
  const earliest = result.rules.find(
    (rule: RecordData) => rule.field === "start_date",
  )?.value;
  const latest = result.rules.find(
    (rule: RecordData) => rule.field === "end_date",
  )?.value;
  if (earliest && latest && latest < earliest)
    throw new Error(t("最晚结束日期不能早于最早可入职日期"));
  return result;
}
