import { t } from "../i18n";
import { useContext, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Plus, Search, Save, Trash2 } from "lucide-react";
import { v2 } from "../api/client";
import type { Preferences, WorkStatus } from "../api/v2types";
import { Notify } from "./shared";

const fields = {
  role: "岗位方向",
  industry: "行业 / 主题",
  location: "地区",
  work_mode: "工作方式",
  duration_weeks: "实习周数",
  graduation_date: "毕业日期",
  work_authorization: "工作资格",
  sponsorship: "担保要求",
  pay: "薪酬",
  company_exclusion: "排除公司",
  published_date: "发布日期",
  start_date: "最早入职",
  end_date: "最晚结束",
};
type Rule = NonNullable<Preferences["rules"]>[number] & { key: string };
export default function CriteriaEditor() {
  const [preferences, setPreferences] = useState<Preferences | null>(null);
  const [rules, setRules] = useState<Rule[]>([]);
  const [count, setCount] = useState("10");
  const [busy, setBusy] = useState(false);
  const locked = useRef(false);
  const notify = useContext(Notify);
  const navigate = useNavigate();
  useEffect(() => {
    let alive = true;
    v2("/preferences")
      .then((value: Preferences) => {
        if (!alive) return;
        setPreferences(value);
        setCount(String(value.target_count || 10));
        const rows: Rule[] = [];
        for (const rule of value.rules || [])
          rows.push({ ...rule, key: crypto.randomUUID() });
        setRules(rows);
      })
      .catch((e) => notify(e.message));
    return () => {
      alive = false;
    };
  }, []);
  async function save(search: boolean) {
    if (!preferences || locked.current) return;
    locked.current = true;
    setBusy(true);
    try {
      const target = Number(count);
      if (!Number.isSafeInteger(target) || target <= 0)
        throw new Error(t("要求找到的项目数量请填写正整数"));
      let replace = false;
      if (search) {
        const status: WorkStatus = await v2("/work/status");
        if (status.has_unfinished_queue) {
          if (
            !window.confirm(
              t("开始新搜索会停止当前未完成的简历。已有 PDF 会保留。继续？"),
            )
          )
            return;
          replace = true;
        }
      }
      const payloadRules = [];
      for (const rule of rules) {
        if (rule.text.trim())
          payloadRules.push({
            field: rule.field,
            mode: rule.mode,
            text: rule.text,
          });
      }
      const saved: Preferences = await v2("/preferences", "PUT", {
        base_version: preferences.version,
        employment_type: preferences.employment_type || null,
        target_count: target,
        rules: payloadRules,
        notes: preferences.notes || "",
      });
      setPreferences(saved);
      if (!search) {
        notify(t("求职意愿已保存"));
        return;
      }
      const profile = await v2("/profile");
      await v2("/searches", "POST", {
        preferences_version: saved.version,
        profile_revision_id: profile.revision_id,
        replace_active: replace,
      });
      window.dispatchEvent(new Event("work-started"));
      navigate("/work/search");
    } catch (e) {
      notify((e as Error).message);
    } finally {
      locked.current = false;
      setBusy(false);
    }
  }
  if (!preferences) return <p role="status">{t("正在读取求职意愿…")}</p>;
  function change(index: number, field: string, value: string) {
    const next = structuredClone(rules);
    Object.assign(next[index], { [field]: value });
    setRules(next);
  }
  return (
    <section className="panel v2-preferences">
      <div className="section-heading">
        <div>
          <h2>{t("你想找到什么样的机会？")}</h2>
          <p className="muted">
            {t("按你的条件搜索，每个勾选岗位生成一份简历。")}
          </p>
        </div>
      </div>
      <fieldset className="preference-fields" disabled={busy}>
        <div className="preference-basics">
          <label>
            {t("求职分类（选填）")}
            <select
              value={preferences.employment_type || ""}
              onChange={(e) =>
                setPreferences({
                  ...preferences,
                  employment_type:
                    (e.target.value as Preferences["employment_type"]) || null,
                })
              }
            >
              <option value="">{t("不限分类")}</option>
              <option value="internship">{t("实习")}</option>
              <option value="part_time">{t("兼职")}</option>
              <option value="full_time">{t("全职工作")}</option>
              <option value="contract">{t("合同工作")}</option>
            </select>
          </label>
          <label>
            {t("要求找到的项目数量")}
            <input
              type="number"
              min="1"
              step="1"
              value={count}
              onChange={(e) => setCount(e.target.value)}
            />
          </label>
        </div>
        <div className="criteria-list">
          {rules.map((rule, index) => (
            <div className="v2-criterion" key={rule.key}>
              <select
                aria-label={t("条件 ") + (index + 1) + t(" 维度")}
                value={rule.field}
                onChange={(e) => change(index, "field", e.target.value)}
              >
                {Object.entries(fields).map(([value, label]) => (
                  <option key={value} value={value}>
                    {t(label)}
                  </option>
                ))}
              </select>
              <select
                aria-label={t("条件 ") + (index + 1) + t(" 要求")}
                value={rule.mode}
                onChange={(e) => change(index, "mode", e.target.value)}
              >
                <option value="hard">{t("硬性要求")}</option>
                <option value="preference">{t("仅为偏好")}</option>
              </select>
              <input
                aria-label={t("条件 ") + (index + 1) + t(" 描述")}
                value={rule.text}
                onChange={(e) => change(index, "text", e.target.value)}
                placeholder={t("用你自己的话描述条件")}
              />
              <button
                className="icon-button"
                aria-label={t("删除条件 ") + (index + 1)}
                onClick={() => setRules(rules.filter((_, i) => i !== index))}
              >
                <Trash2 size={17} />
              </button>
            </div>
          ))}
        </div>
        <button
          onClick={() =>
            setRules([
              ...rules,
              {
                key: crypto.randomUUID(),
                field: "role",
                mode: "preference",
                text: "",
              },
            ])
          }
        >
          <Plus size={16} />
          {t("添加条件")}
        </button>
        <label className="notes-label">
          {t("补充说明")}
          <textarea
            rows={4}
            value={preferences.notes || ""}
            onChange={(e) =>
              setPreferences({ ...preferences, notes: e.target.value })
            }
            placeholder={t("还有哪些希望搜索时考虑的事情？")}
          />
        </label>
        <p className="muted">{t("必须满足的条件请添加为硬性要求")}</p>
      </fieldset>
      <div className="form-actions">
        <button disabled={busy} onClick={() => save(false)}>
          <Save size={16} />
          {t("保存意愿")}
        </button>
        <button className="primary" disabled={busy} onClick={() => save(true)}>
          <Search size={16} />
          {busy ? t("正在保存…") : t("开始搜索")}
        </button>
      </div>
    </section>
  );
}
