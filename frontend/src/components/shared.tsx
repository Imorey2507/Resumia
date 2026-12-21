import { t } from "../i18n";
import React, {
  useEffect,
  useState,
  useRef,
  createContext,
  useContext,
} from "react";
import {
  FileText,
  CircleHelp,
  History,
  Square,
  RefreshCw,
  Check,
  X,
} from "lucide-react";
import { api } from "../api/client";
export type RecordData = Record<string, any>;
export const Notify = createContext<(message: string) => void>(() => {});
export function BusyIndicator({
  label,
  completed,
  total,
}: {
  label: string;
  completed?: number | null;
  total?: number | null;
}) {
  return (
    <div className="operation-progress" role="status" aria-live="polite">
      <div>
        <strong>{label}</strong>
        {completed != null && total != null && (
          <span>
            {t("已处理")} {completed} {t("/ 最多")} {total} {t("条")}
          </span>
        )}
      </div>
      <progress
        aria-label={label}
        {...(completed != null && total
          ? { value: completed, max: total }
          : {})}
      />
    </div>
  );
}
export function Heading({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="heading">
      <div>
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
      {action}
    </div>
  );
}
export function Empty({
  icon = FileText,
  title,
  children,
}: {
  icon?: typeof FileText;
  title: string;
  children: React.ReactNode;
}) {
  const Icon = icon;
  return (
    <div className="empty">
      <span>
        <Icon size={30} />
      </span>
      <h3>{title}</h3>
      <p>{children}</p>
    </div>
  );
}
export function Badge({ value }: { value: string }) {
  const names: Record<string, string> = {
    P1: t("P1 优先申请"),
    P2: t("P2 值得考虑"),
    P3: t("P3 可作备选"),
    qualified: t("合格"),
    pending: t("待确认"),
    error: t("处理未完成"),
    excluded: t("已排除"),
    submitted: t("已提交（用户标记）"),
    needs_input: t("待补充"),
    ready: t("材料已备好"),
    preparing: t("准备中"),
    paused: t("暂不申请"),
    passed: t("检查通过"),
    unchecked: t("待检查"),
    blocked: t("需要修改"),
    advisory: t("有改进建议"),
  };
  return <span className={"badge " + value}>{names[value] || value}</span>;
}
export function Tasks({
  refresh,
  onTasks,
}: {
  refresh?: () => void;
  onTasks?: (tasks: RecordData[]) => void;
}) {
  const [tasks, setTasks] = useState<RecordData[]>([]);
  const [failure, setFailure] = useState<RecordData | null>(null);
  const callbacks = useRef({ refresh, onTasks });
  callbacks.current = { refresh, onTasks };
  const notify = useContext(Notify);
  useEffect(() => {
    let generation = 0;
    const load = () => {
      const requested = generation;
      return api("/tasks")
        .then((rows) => {
          if (requested !== generation) return;
          setTasks(rows);
          callbacks.current.onTasks?.(rows);
          for (const row of rows) {
            if (row.kind !== "search" || row.status !== "failed") continue;
            const key = "search-failure-" + row.id + "-" + row.attempt_no;
            if (
              Date.now() - Date.parse(row.updated_at) < 600000 &&
              !sessionStorage.getItem(key)
            ) {
              sessionStorage.setItem(key, "shown");
              setFailure(row);
              break;
            }
          }
          callbacks.current.refresh?.();
        })
        .catch(() => {});
    };
    load();
    const timer = setInterval(load, 3000);
    const started = () => {
      generation += 1;
      setTasks([]);
      setFailure(null);
      load();
    };
    window.addEventListener("work-started", started);
    return () => {
      clearInterval(timer);
      window.removeEventListener("work-started", started);
    };
  }, []);
  const active = tasks
    .filter((t) => !["application_create", "application_edit"].includes(t.kind))
    .slice(0, 3);
  if (!active.length) return null;
  const processing = tasks.filter((task) =>
    ["queued", "running", "cancelling"].includes(task.status),
  );
  const latestSearch = tasks.find((task) => task.kind === "search");
  const summary = latestSearch?.result?.summary;
  return (
    <>
      {processing.map((task) => (
        <BusyIndicator
          key={task.id}
          label={t(task.step || "") || t("正在处理，请稍候")}
          completed={task.progress?.completed}
          total={task.progress?.total}
        />
      ))}
      {summary &&
        !["queued", "running", "cancelling"].includes(latestSearch.status) && (
          <p className="search-summary" role="status">
            {{
              target_reached: t("已达到合格目标"),
              item_limit: t("已达到搜索条目上限，搜索已停止"),
              rounds_exhausted: t("已完成设定搜索轮数"),
            }[summary.stop_reason as string] || t("搜索处理完成")}
            {t("：已处理")} {summary.processed ?? 0} {t("条，合格")}{" "}
            {summary.qualified ?? 0} {t("/ 目标")}{" "}
            {summary.target_qualified ?? 0} {t("条。")}
          </p>
        )}
      {failure && (
        <Modal title={t("搜索失败")} close={() => setFailure(null)}>
          <p role="alert">
            {t(failure.error?.message || "") || t("搜索未完成，请查看任务详情")}
          </p>
          <p>{t("任务记录已保留，可从“最近任务”恢复。")}</p>
          <button onClick={() => setFailure(null)}>{t("知道了")}</button>
        </Modal>
      )}
      <details className="tasks">
        <summary>
          <History size={16} />
          {t("最近任务")} <span>{active.length}</span>
        </summary>
        {active.map((task) => (
          <div className="task" key={task.id}>
            <div>
              <strong>
                {(
                  {
                    search: t("岗位搜索"),
                    job_import: t("JD 分析"),
                    resume_generate: t("简历生成"),
                    profile_import: t("资料导入"),
                    application_prepare: t("申请问题准备"),
                    resume_export: t("PDF 导出"),
                  } as Record<string, string>
                )[task.kind] || task.kind}
              </strong>
              <small>{t(task.error?.message || task.step)}</small>
            </div>
            <span>{task.status}</span>
            {task.error?.message?.includes("BUDGET_EXHAUSTED") && (
              <button
                onClick={() =>
                  api("/tasks/" + task.id + "/resume", "POST", {
                    retry_failed_only: true,
                    add_budget: true,
                  }).catch((error) => notify(error.message))
                }
              >
                {t("追加一份额度并继续")}
              </button>
            )}
            {["running", "queued"].includes(task.status) ? (
              <button
                onClick={() =>
                  api("/tasks/" + task.id + "/cancel", "POST").catch((e) =>
                    notify(e.message),
                  )
                }
              >
                <Square size={13} />
                {t("停止")}
              </button>
            ) : ["failed", "partial", "interrupted", "cancelled"].includes(
                task.status,
              ) ? (
              <button
                onClick={() =>
                  api("/tasks/" + task.id + "/resume", "POST", {
                    retry_failed_only: true,
                    add_budget: false,
                  }).catch((e) => notify(e.message))
                }
              >
                <RefreshCw size={13} />
                {t("恢复")}
              </button>
            ) : (
              <Check size={17} />
            )}
          </div>
        ))}
      </details>
    </>
  );
}

export function Modal({
  title,
  close,
  children,
}: {
  title: string;
  close: () => void;
  children: React.ReactNode;
}) {
  return (
    <div className="modal-backdrop" onClick={close}>
      <section
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="section-heading">
          <h2>{title}</h2>
          <button onClick={close} aria-label={t("关闭")}>
            <X size={19} />
          </button>
        </div>
        {children}
      </section>
    </div>
  );
}
