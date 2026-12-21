import { t } from "../i18n";
import { useBlocker } from "react-router-dom";
import { useContext, useEffect, useRef, useState } from "react";
import { Check, FileText, LoaderCircle } from "lucide-react";
import { authHeaders, v2 } from "../api/client";
import type { Profile as ProfileData, Task } from "../api/v2types";
import { ExperienceEditor } from "../components/ExperienceEditor";
import { Heading, Notify } from "../components/shared";

const contactLabels = {
  full_name: "姓名",
  email: "邮箱",
  phone: "电话",
  city: "所在城市",
  github: "GitHub URL（选填）",
  linkedin: "LinkedIn URL（选填）",
};
type ContactKey = keyof typeof contactLabels;
const groups = ["education", "experiences", "skills"] as const;
function signature(record: object) {
  const value = { ...record } as Record<string, unknown>;
  delete value.id;
  return JSON.stringify(value);
}
export default function Profile() {
  const [draft, setDraft] = useState<ProfileData | null>(null);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [text, setText] = useState("");
  const [taskId, setTaskId] = useState("");
  const [progress, setProgress] = useState("");
  const [error, setError] = useState("");
  const [uploading, setUploading] = useState(false);
  const [failedTask, setFailedTask] = useState<Task | null>(null);
  const baseline = useRef<ProfileData | null>(null);
  const changedContacts = useRef(new Set<string>());
  const mounted = useRef(true);
  const editVersion = useRef(0);
  const notify = useContext(Notify);
  const blocker = useBlocker(dirty);
  useEffect(() => {
    if (blocker.state === "blocked") {
      if (window.confirm(t("个人资料有未保存修改，确定离开？")))
        blocker.proceed();
      else blocker.reset();
    }
  }, [blocker.state]);
  useEffect(() => {
    mounted.current = true;
    v2("/profile")
      .then((result: ProfileData) => {
        if (!mounted.current) return;
        setDraft(result);
        baseline.current = structuredClone(result);
        if (result.import_task_id) setTaskId(result.import_task_id);
      })
      .catch((e) => notify(e.message));
    return () => {
      mounted.current = false;
    };
  }, []);
  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => {
      if (dirty) event.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  useEffect(() => {
    if (!taskId) return;
    let alive = true;
    async function poll() {
      try {
        const task: Task = await v2("/tasks/" + taskId);
        if (!alive) return;
        setProgress(task.step);
        if (task.status === "succeeded" && task.profile) {
          const imported = task.profile;
          editVersion.current += 1;
          setDraft((current) => {
            if (!current) return current;
            const next = structuredClone(current);
            for (const field of Object.keys(contactLabels) as ContactKey[]) {
              if (
                !next.contact?.[field] &&
                !baseline.current?.contact?.[field] &&
                !changedContacts.current.has(field)
              ) {
                next.contact![field] = imported.contact?.[field] || "";
              }
            }
            for (const group of groups) {
              const existing = new Set<string>();
              for (const record of next[group] || [])
                existing.add(signature(record));
              // An entry edited during import takes precedence over its older imported copy.
              for (const record of baseline.current?.[group] || [])
                existing.add(signature(record));
              for (const record of imported[group] || []) {
                if (!existing.has(signature(record))) {
                  (next[group] as object[]).push(record);
                  existing.add(signature(record));
                }
              }
            }
            return next;
          });
          setDirty(true);
          setTaskId("");
          setProgress("");
          notify(t("已填入表单，请检查后保存个人资料"));
        } else if (task.recoverable || task.status === "cancelled") {
          setError(task.message || t("导入已停止，当前输入已保留"));
          setFailedTask(task.recoverable ? task : null);
          setTaskId("");
        }
      } catch (e) {
        if (alive) setError((e as Error).message);
      }
    }
    poll();
    const timer = setInterval(poll, 1200);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [taskId]);
  async function begin(artifactId?: string, prepared = false) {
    if (!prepared) {
      baseline.current = structuredClone(draft);
      changedContacts.current.clear();
    }
    setError("");
    setFailedTask(null);
    const result = await v2(
      "/profile/imports",
      "POST",
      artifactId ? { artifact_id: artifactId } : { text },
    );
    if (mounted.current) setTaskId(result.task_id);
  }
  async function save() {
    if (!draft || saving) return;
    setSaving(true);
    const savedEditVersion = editVersion.current;
    try {
      const result = await v2("/profile", "PUT", {
        base_revision_id: draft.revision_id,
        contact: draft.contact,
        education: draft.education,
        experiences: draft.experiences,
        skills: draft.skills,
      });
      if (!mounted.current) return;
      if (savedEditVersion === editVersion.current) {
        setDraft(result);
        setDirty(false);
        notify(t("个人资料已保存"));
      } else {
        setDraft((current) =>
          current
            ? {
                ...current,
                revision_id: result.revision_id,
                revision_no: result.revision_no,
              }
            : current,
        );
        setDirty(true);
        notify(t("个人资料已保存，新增导入内容请再次保存"));
      }
    } catch (e) {
      notify((e as Error).message);
    } finally {
      setSaving(false);
    }
  }
  if (!draft) return <p role="status">{t("正在读取个人资料…")}</p>;
  return (
    <>
      <Heading
        title={t("用户资料")}
        description={t("写下你做过的事情，保存后即可用于简历。")}
        action={
          <button className="primary" disabled={saving} onClick={save}>
            <Check size={17} />
            {saving ? t("保存中…") : t("保存个人资料")}
            {dirty ? " *" : ""}
          </button>
        }
      />
      <div className="profile-grid v2-profile">
        <div>
          <section className="panel">
            <div className="section-heading">
              <h2>{t("基础信息")}</h2>
              <span className="muted">
                {draft.revision_no
                  ? t("版本 ") + draft.revision_no
                  : t("尚未保存")}
              </span>
            </div>
            <div className="form-grid">
              {(Object.keys(contactLabels) as ContactKey[]).map((field) => (
                <label key={field}>
                  {t(contactLabels[field])}
                  <input
                    value={draft.contact?.[field] || ""}
                    disabled={saving}
                    type={field === "email" ? "email" : "text"}
                    onChange={(e) => {
                      const value = e.target.value;
                      changedContacts.current.add(field);
                      editVersion.current += 1;
                      setDraft((current) =>
                        current
                          ? {
                              ...current,
                              contact: { ...current.contact!, [field]: value },
                            }
                          : current,
                      );
                      setDirty(true);
                    }}
                  />
                </label>
              ))}
            </div>
          </section>
          <fieldset className="profile-edit-fields" disabled={saving}>
            {groups.map((group) => (
              <ExperienceEditor
                key={group}
                group={group}
                entries={draft[group] || []}
                onChange={(entries) => {
                  editVersion.current += 1;
                  setDraft({ ...draft, [group]: entries });
                  setDirty(true);
                }}
              />
            ))}
          </fieldset>
        </div>
        <aside className="panel import-panel">
          <span className="large-icon">
            <FileText size={27} />
          </span>
          <h2>{t("从已有履历开始")}</h2>
          <p>{t("识别后直接填入表单，已有内容会保留。")}</p>
          <label className="file-upload">
            {t("选择 PDF / DOCX")}
            <input
              type="file"
              accept=".pdf,.docx"
              disabled={uploading || !!taskId}
              onChange={async (e) => {
                const input = e.target;
                const file = input.files?.[0];
                if (!file) return;
                baseline.current = structuredClone(draft);
                changedContacts.current.clear();
                setUploading(true);
                setError("");
                try {
                  const form = new FormData();
                  form.append("file", file);
                  const response = await fetch("/api/v1/artifacts/import", {
                    method: "POST",
                    headers: authHeaders(),
                    body: form,
                  });
                  const envelope = await response.json();
                  if (!response.ok)
                    throw new Error(
                      envelope.error?.message ||
                        envelope.detail ||
                        t("上传失败"),
                    );
                  await begin(envelope.data.artifact_id, true);
                } catch (error) {
                  setError((error as Error).message);
                } finally {
                  setUploading(false);
                  input.value = "";
                }
              }}
            />
          </label>
          <div className="or">{t("或粘贴文本")}</div>
          <label htmlFor="import-text">{t("履历文本")}</label>
          <textarea
            id="import-text"
            rows={8}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder={t("粘贴简历、项目记录或经历描述…")}
          />
          <button
            className="primary wide"
            disabled={!text.trim() || uploading || !!taskId}
            onClick={async () => {
              try {
                await begin();
              } catch (e) {
                setError((e as Error).message);
              }
            }}
          >
            {t("导入资料")}
          </button>
          {(taskId || uploading) && (
            <p className="inline-progress" role="status">
              <LoaderCircle size={16} className="spin" />
              {uploading ? t("正在上传…") : t(progress) || t("正在识别履历…")}
            </p>
          )}
          {error && (
            <p className="warning" role="alert">
              {t(error)}
            </p>
          )}
          {failedTask && (
            <button
              onClick={async () => {
                if (
                  failedTask.unknown_response &&
                  !window.confirm(
                    t(
                      "上次模型请求已发出但结果未知，重新请求可能计费。继续恢复导入？",
                    ),
                  )
                )
                  return;
                try {
                  const result = await v2(
                    "/tasks/" + failedTask.id + "/resume",
                    "POST",
                    { acknowledge_unknown: true },
                  );
                  setTaskId(result.task_id);
                  setFailedTask(null);
                  setError("");
                } catch (e) {
                  setError((e as Error).message);
                }
              }}
            >
              {t("恢复导入")}
            </button>
          )}
          <p className="privacy">
            {t(
              "提取文字会发送给设置中的模型服务。扫描页先在本地识别；缺失的时间和经历不会补写。",
            )}
          </p>
        </aside>
      </div>
    </>
  );
}
