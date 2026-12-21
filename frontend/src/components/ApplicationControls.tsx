import { t } from "../i18n";
import { useContext, useEffect, useState } from "react";
import { RefreshCw, Trash2, Check } from "lucide-react";
import { api } from "../api/client";
import { Notify } from "./shared";
import type { RecordData } from "./shared";
export default function ApplicationControls({
  application,
  onChange,
}: {
  application: RecordData;
  onChange: (value: RecordData) => void;
}) {
  const [tasks, setTasks] = useState<RecordData[]>([]);
  const notify = useContext(Notify);
  useEffect(() => {
    const load = () =>
      api("/tasks")
        .then((rows) =>
          setTasks(
            rows.filter(
              (task: RecordData) =>
                task.input.application_id === application.id &&
                task.result.candidate_output,
            ),
          ),
        )
        .catch(() => {});
    load();
    const timer = setInterval(load, 4000);
    return () => clearInterval(timer);
  }, [application.id]);
  async function patch(value: RecordData) {
    try {
      onChange(
        await api("/applications/" + application.id, "PATCH", {
          base_version: application.version,
          ...value,
        }),
      );
    } catch (error) {
      notify((error as Error).message);
    }
  }
  return (
    <section className="panel application-controls">
      <div className="section-heading">
        <h2>{t("准备范围与本人事项")}</h2>
        <button
          onClick={() =>
            patch({
              status: application.status === "paused" ? "preparing" : "paused",
            })
          }
        >
          {application.status === "paused" ? t("恢复准备") : t("暂不申请")}
        </button>
      </div>
      {application.forked_from && (
        <p className="muted">{t("这是新的准备草稿，原提交历史保留。")}</p>
      )}
      {application.active_submission_event_id && (
        <p className="warning">
          {t("当前版本已记录提交。继续修改将创建新准备草稿，原快照保持不变。")}
        </p>
      )}
      {application.stale_reasons?.map((reason: string) => (
        <p className="warning" key={reason}>
          {reason}
        </p>
      ))}
      <label className="check">
        <input
          type="checkbox"
          checked={
            application.source_scope.completeness === "user_declared_complete"
          }
          onChange={(e) =>
            patch({ user_declares_scope_complete: e.target.checked })
          }
        />
        {t("我已补充当前可见的全部问题（不代表网站完整表单）")}
      </label>
      {application.questions
        .filter((q: RecordData) => ["upload", "declaration"].includes(q.kind))
        .map((question: RecordData) => (
          <label className="check" key={question.id}>
            <input
              type="checkbox"
              checked={
                application.acknowledged_manual_items?.includes(question.id) ||
                false
              }
              onChange={(e) => {
                const acknowledged = (
                  application.acknowledged_manual_items || []
                ).filter((id: string) => id !== question.id);
                if (e.target.checked) acknowledged.push(question.id);
                patch({ acknowledged_manual_items: acknowledged });
              }}
            />
            {t("已知悉需本人在招聘网站处理：")}
            {question.original_text}
          </label>
        ))}
      <p className="privacy">
        {t("勾选仅表示已知悉处理事项，不代为同意声明，也不确认外部提交。")}
      </p>
      {tasks.map((task) => (
        <details key={task.id}>
          <summary>{t("草稿冲突：候选输出待采用")}</summary>
          <p className="muted">
            {t("后台结果未覆盖你的编辑。选择逐题采用后才写入当前草稿。")}
          </p>
          {task.result.candidate_output.questions.map(
            (question: RecordData) => (
              <div className="candidate" key={question.id}>
                <span>{question.original_text}</span>
                <button
                  onClick={async () => {
                    try {
                      onChange(
                        await api(
                          "/applications/" + application.id + "/adoptions",
                          "POST",
                          {
                            base_version: application.version,
                            task_id: task.id,
                            question_ids: [question.id],
                          },
                        ),
                      );
                      notify(t("已采用此题候选结果"));
                    } catch (error) {
                      notify((error as Error).message);
                    }
                  }}
                >
                  <Check size={14} />
                  {t("采用此题")}
                </button>
              </div>
            ),
          )}
        </details>
      ))}
    </section>
  );
}
export function QuestionActions({
  application,
  question,
  onChange,
}: {
  application: RecordData;
  question: RecordData;
  onChange: (value: RecordData) => void;
}) {
  const notify = useContext(Notify);
  return (
    <div className="question-actions">
      <button
        onClick={async () => {
          try {
            await api(
              "/applications/" + application.id + "/regenerations",
              "POST",
              {
                base_version: application.version,
                question_ids: [question.id],
                instruction: null,
              },
            );
            notify(t("此题已加入重新生成任务"));
          } catch (error) {
            notify((error as Error).message);
          }
        }}
      >
        <RefreshCw size={13} />
        {t("重新生成此题")}
      </button>
      <button
        onClick={async () => {
          try {
            onChange(
              await api(
                "/applications/" +
                  application.id +
                  "/questions/" +
                  question.id +
                  "?base_version=" +
                  application.version,
                "DELETE",
              ),
            );
            notify(t("已从本地草稿移除题目"));
          } catch (error) {
            notify((error as Error).message);
          }
        }}
      >
        <Trash2 size={13} />
        {t("移除误提取题目")}
      </button>
      {question.limits && (
        <small>
          {t("限制：")}
          {question.limits.maximum}{" "}
          {question.limits.unit === "words" ? t("词") : t("字符")}
          {t("；字数按空白分隔统计。")}
        </small>
      )}
    </div>
  );
}
