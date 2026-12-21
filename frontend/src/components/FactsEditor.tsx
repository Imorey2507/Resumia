import { t } from "../i18n";
import { Plus, Trash2, Check } from "lucide-react";
import type { components } from "../api/generated";
type Fact = components["schemas"]["Fact"];
const labels: Record<string, string> = {
  title: "标题",
  institution: "学校",
  degree: "学位",
  major: "专业",
  gpa: "GPA",
  organization: "机构",
  start: "开始时间",
  end: "结束时间",
  task: "完成的工作",
  tool: "工具",
  outcome: "结果",
  metric: "量化结果",
  responsibility: "职责",
  work_authorized_us: "美国工作许可",
  sponsorship_now_required: "目前需要担保",
  sponsorship_future_required: "未来需要担保",
  earliest_start_date: "最早开始日期",
  available_weeks: "可用周数",
  graduation_date: "毕业日期",
};
export default function FactsEditor({
  facts,
  onChange,
  application = false,
}: {
  facts: Fact[];
  onChange: (facts: Fact[]) => void;
  application?: boolean;
}) {
  function update(index: number, patch: Partial<Fact>) {
    const next = structuredClone(facts);
    next[index] = { ...next[index], ...patch };
    onChange(next);
  }
  function add() {
    const field = application ? "work_authorized_us" : "task";
    onChange([
      ...facts,
      {
        id: crypto.randomUUID(),
        field,
        value: null,
        state: "pending",
        source: {
          kind: "user_input",
          artifact_id: null,
          locator: null,
          original_text: null,
        },
      },
    ]);
  }
  return (
    <div className="facts-editor">
      {facts.map((fact, index) => {
        const isBoolean = [
          "work_authorized_us",
          "sponsorship_now_required",
          "sponsorship_future_required",
        ].includes(fact.field);
        const value =
          typeof fact.value === "object" && fact.value !== null
            ? JSON.stringify(fact.value)
            : String(fact.value ?? "");
        return (
          <div className="fact-row" key={fact.id}>
            <div className="inline">
              <select
                aria-label={t("事实字段")}
                value={fact.field}
                onChange={(e) => update(index, { field: e.target.value })}
              >
                {!labels[fact.field] && (
                  <option value={fact.field}>{fact.field}</option>
                )}
                {Object.entries(labels).map(([field, label]) => (
                  <option key={field} value={field}>
                    {t(label)}
                  </option>
                ))}
              </select>
              <span
                className={
                  "badge " + (fact.state === "confirmed" ? "ready" : "pending")
                }
              >
                {fact.state === "confirmed" ? t("已确认") : t("待确认")}
              </span>
              <button
                aria-label={t("移除此事实")}
                onClick={() =>
                  onChange(facts.filter((_, position) => position !== index))
                }
              >
                <Trash2 size={13} />
              </button>
            </div>
            {isBoolean ? (
              <select
                aria-label={t("资格事实值")}
                value={fact.value === null ? "unknown" : String(fact.value)}
                onChange={(e) =>
                  update(index, {
                    value:
                      e.target.value === "unknown"
                        ? null
                        : e.target.value === "true",
                    state: "confirmed",
                  })
                }
              >
                <option value="unknown">{t("未知")}</option>
                <option value="true">{t("是")}</option>
                <option value="false">{t("否")}</option>
              </select>
            ) : (
              <textarea
                aria-label={t(labels[fact.field] || fact.field)}
                rows={2}
                value={value}
                onChange={(e) => {
                  let next: unknown = e.target.value || null;
                  if (fact.field === "available_weeks")
                    next = e.target.value ? Number(e.target.value) : null;
                  if (e.target.value.startsWith("{")) {
                    try {
                      next = JSON.parse(e.target.value);
                    } catch {
                      next = e.target.value;
                    }
                  }
                  update(index, { value: next, state: "pending" });
                }}
              />
            )}
            {fact.source.original_text && (
              <blockquote>
                {t("原文：")}
                {fact.source.original_text}
              </blockquote>
            )}
            <button
              className="text-button"
              onClick={() => update(index, { state: "confirmed" })}
            >
              <Check size={13} />
              {t("确认此事实")}
            </button>
          </div>
        );
      })}
      <button onClick={add}>
        <Plus size={14} />
        {application ? t("添加申请事实") : t("添加事实")}
      </button>
    </div>
  );
}
