import { t } from "../i18n";
import { useContext, useEffect, useState } from "react";
import { v2 } from "../api/client";
import type { Task } from "../api/v2types";
import { Notify } from "./shared";
export default function TaskRecovery({
  taskId,
  onResume,
}: {
  taskId: string | null;
  onResume: () => void;
}) {
  const [task, setTask] = useState<Task | null>(null);
  const [busy, setBusy] = useState(false);
  const notify = useContext(Notify);
  useEffect(() => {
    let alive = true;
    setTask(null);
    if (taskId)
      v2("/tasks/" + taskId)
        .then((value) => {
          if (alive) setTask(value);
        })
        .catch((e) => notify(e.message));
    return () => {
      alive = false;
    };
  }, [taskId]);
  return (
    <div className="task-recovery" role="status">
      <p>
        {t(task?.message || "") ||
          t("处理已暂停，已有内容会保留。请检查连接和系统设置后恢复。")}
      </p>
      <button
        disabled={busy}
        onClick={async () => {
          if (!taskId) return;
          if (
            task?.unknown_response &&
            !window.confirm(
              t(
                "上次模型请求已发出但结果未知，重新请求可能计费。继续恢复当前步骤？",
              ),
            )
          )
            return;
          setBusy(true);
          try {
            await v2("/tasks/" + taskId + "/resume", "POST", {
              acknowledge_unknown: true,
            });
            onResume();
          } catch (e) {
            notify((e as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        {busy ? t("正在恢复…") : t("恢复当前步骤")}
      </button>
    </div>
  );
}
