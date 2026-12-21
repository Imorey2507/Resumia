import { t } from "../i18n";
import { Plus, Trash2 } from "lucide-react";
import type { ProfilePayload } from "../api/v2types";

type Group = "education" | "experiences" | "skills";
type Entry = NonNullable<ProfilePayload["experiences"]>[number];
type Skill = NonNullable<ProfilePayload["skills"]>[number];

export function displayDate(value: string) {
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    const parts = value.split("-");
    return parts[1] + "/" + parts[2] + "/" + parts[0];
  }
  if (/^\d{4}-\d{2}$/.test(value)) {
    const parts = value.split("-");
    return parts[1] + "/" + parts[0];
  }
  return value;
}

export function ExperienceEditor({
  group,
  entries,
  onChange,
}: {
  group: Group;
  entries: (Entry | Skill)[];
  onChange: (entries: (Entry | Skill)[]) => void;
}) {
  const skill = group === "skills";
  const title =
    group === "education" ? t("教育经历") : skill ? t("技能") : t("经历");
  function change(index: number, field: string, value: unknown) {
    const next = structuredClone(entries);
    Object.assign(next[index], { [field]: value });
    onChange(next);
  }
  let sequence = 0;
  return (
    <section className="panel profile-section">
      <div className="section-heading">
        <h2>{title}</h2>
        <button
          onClick={() => {
            const record = skill
              ? { id: crypto.randomUUID(), name: "", description: "" }
              : {
                  id: crypto.randomUUID(),
                  name: "",
                  period: { start: "", end: "", ongoing: false },
                  description: "",
                };
            onChange([...entries, record]);
          }}
        >
          <Plus size={16} />
          {t("添加")}
          {title}
        </button>
      </div>
      {!entries.length && (
        <p className="muted">
          {skill
            ? t("写下你会使用的工具与方法。")
            : t("添加一段") + title + t("，或从履历导入。")}
        </p>
      )}
      {entries.map((record, index) => {
        const filled = !!(record.name?.trim() || record.description?.trim());
        if (filled) sequence += 1;
        const period = "period" in record ? record.period : null;
        const prefix = group + "-" + record.id;
        return (
          <div className="profile-record" key={record.id}>
            <div className="record-heading">
              <strong>
                {!skill && filled ? sequence + " · " : ""}
                {title}
              </strong>
              <button
                className="icon-button"
                aria-label={t("删除") + title + " " + (index + 1)}
                onClick={() => onChange(entries.filter((_, i) => i !== index))}
              >
                <Trash2 size={16} />
              </button>
            </div>
            <label htmlFor={prefix + "-name"}>
              {skill ? t("技能名称") : t("名称")}
            </label>
            <input
              id={prefix + "-name"}
              value={record.name || ""}
              placeholder={
                group === "education"
                  ? t("学校 · 学位 / 专业")
                  : skill
                    ? t("例如 Python")
                    : t("单位 / 项目 · 职务")
              }
              onChange={(e) => change(index, "name", e.target.value)}
            />
            {!skill && period && (
              <fieldset className="period-fields">
                <legend>{t("经历时间")}</legend>
                <div className="period-inputs">
                  <input
                    aria-label={title + " " + (index + 1) + t(" 开始时间")}
                    placeholder="MM/DD/YYYY"
                    value={displayDate(period.start || "")}
                    onChange={(e) =>
                      change(index, "period", {
                        ...period,
                        start: e.target.value,
                      })
                    }
                  />
                  <span>{t("至")}</span>
                  <input
                    aria-label={title + " " + (index + 1) + t(" 结束时间")}
                    placeholder="MM/DD/YYYY"
                    value={
                      period.ongoing ? t("至今") : displayDate(period.end || "")
                    }
                    disabled={period.ongoing}
                    onChange={(e) =>
                      change(index, "period", {
                        ...period,
                        end: e.target.value,
                      })
                    }
                  />
                  <label className="checkbox-label">
                    <input
                      type="checkbox"
                      checked={period.ongoing || false}
                      onChange={(e) =>
                        change(index, "period", {
                          ...period,
                          ongoing: e.target.checked,
                        })
                      }
                    />
                    {t("至今")}
                  </label>
                </div>
                <small className="muted">
                  {t("只知道月份可填 MM/YYYY，只知道年份可填 YYYY。")}
                </small>
              </fieldset>
            )}
            <label htmlFor={prefix + "-description"}>
              {skill ? t("技能描述") : t("经历描述")}
            </label>
            <textarea
              id={prefix + "-description"}
              rows={skill ? 2 : 4}
              value={record.description || ""}
              onChange={(e) => change(index, "description", e.target.value)}
            />
          </div>
        );
      })}
    </section>
  );
}
