import { t } from "../i18n";
import { useContext, useEffect, useRef, useState } from "react";
import { NavLink } from "react-router-dom";
import {
  Check,
  ChevronDown,
  Download,
  FileText,
  LoaderCircle,
} from "lucide-react";
import { v2 } from "../api/client";
import type { Queue, ResumeItem } from "../api/v2types";
import { Empty, Notify } from "../components/shared";
import TaskRecovery from "../components/TaskRecovery";

function AnswerForm({
  item,
  onSubmitted,
}: {
  item: ResumeItem;
  onSubmitted: () => void;
}) {
  const [values, setValues] = useState<Record<string, string>>(item.draft);
  const [busy, setBusy] = useState(false);
  const [saveLabel, setSaveLabel] = useState("");
  const latest = useRef(item.draft);
  const version = useRef(item.version);
  const saved = useRef(JSON.stringify(item.draft));
  const chain = useRef<Promise<void>>(Promise.resolve());
  const locked = useRef(false);
  const editing = useRef(false);
  const mounted = useRef(true);
  const notify = useContext(Notify);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => {
      if (editing.current) event.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, []);
  useEffect(() => {
    if (!editing.current && item.version > version.current) {
      version.current = item.version;
      latest.current = item.draft;
      saved.current = JSON.stringify(item.draft);
      setValues(item.draft);
    }
  }, [item.version]);
  function persist(next: Record<string, string>) {
    // Writes are serialized so rapid input cannot submit stale profile versions.
    const snapshot = structuredClone(next);
    const job = chain.current
      .catch(() => {})
      .then(async () => {
        if (JSON.stringify(snapshot) === saved.current) return;
        if (mounted.current) setSaveLabel(t("正在保存回答…"));
        const result: ResumeItem = await v2(
          "/resume-items/" + item.id + "/draft",
          "PUT",
          { version: version.current, answers: snapshot },
        );
        version.current = result.version;
        saved.current = JSON.stringify(snapshot);
        if (mounted.current) setSaveLabel(t("回答已保存"));
        if (JSON.stringify(latest.current) === saved.current)
          editing.current = false;
      });
    chain.current = job;
    job.catch((e) => {
      if (mounted.current) setSaveLabel(t("回答尚未保存，请保留输入并重试"));
      notify(e.message);
    });
    return job;
  }
  return (
    <form
      className="answer-form"
      onSubmit={async (event) => {
        event.preventDefault();
        if (locked.current) return;
        locked.current = true;
        setBusy(true);
        try {
          await persist(latest.current);
          await v2("/resume-items/" + item.id + "/answers", "POST", {
            version: version.current,
            answers: latest.current,
          });
          onSubmitted();
        } catch (e) {
          notify((e as Error).message);
        } finally {
          locked.current = false;
          if (mounted.current) setBusy(false);
        }
      }}
    >
      <p className="muted">
        {t("可以填写“没有”或“不清楚”，按你实际做过的事情回答即可。")}
      </p>
      {item.questions.map((question, index) => (
        <label key={question.id} htmlFor={"answer-" + question.id}>
          {index + 1}. {question.text}
          <textarea
            id={"answer-" + question.id}
            rows={4}
            required
            disabled={busy}
            value={values[question.id] || ""}
            onChange={(event) => {
              const next = {
                ...latest.current,
                [question.id]: event.target.value,
              };
              latest.current = next;
              editing.current = true;
              setValues(next);
              persist(next);
            }}
          />
        </label>
      ))}
      <div className="answer-actions">
        <span className="muted" aria-live="polite">
          {saveLabel}
        </span>
        <button
          type="submit"
          className="primary"
          disabled={
            busy ||
            item.questions.some((question) => !values[question.id]?.trim())
          }
        >
          {busy ? t("提交中…") : t("提交")}
        </button>
      </div>
    </form>
  );
}

export default function Workspace({ workId }: { workId: string | null }) {
  const [queue, setQueue] = useState<Queue | null>(null);
  const [expanded, setExpanded] = useState("");
  const [error, setError] = useState("");
  const lastActive = useRef("");
  const region = useRef<HTMLDivElement>(null);
  const live = useRef(true);
  const inFlight = useRef(false);
  async function load() {
    if (!workId || inFlight.current) return;
    inFlight.current = true;
    try {
      const result: Queue = await v2("/work/" + workId + "/resumes");
      if (!live.current) return;
      setQueue(result);
      setError("");
      let active = result.items.find(
        (item) => !["ready", "cancelled", "queued"].includes(item.status),
      );
      if (!active && result.complete)
        active = result.items[result.items.length - 1];
      if (active && active.id !== lastActive.current) {
        const previous = lastActive.current;
        lastActive.current = active.id;
        setExpanded(active.id);
        if (previous && region.current) {
          const bounds = region.current.getBoundingClientRect();
          const focused = document.activeElement;
          const inside =
            region.current.contains(focused) ||
            (bounds.top >= 0 && bounds.top < window.innerHeight);
          const typing =
            focused instanceof HTMLTextAreaElement ||
            focused instanceof HTMLInputElement;
          if (inside && !typing) {
            const nextId = active.id;
            requestAnimationFrame(() =>
              document
                .getElementById("resume-" + nextId)
                ?.scrollIntoView({ block: "nearest", behavior: "auto" }),
            );
          }
        }
      }
    } catch {
      if (live.current)
        setError(t("连接暂时中断，正在重新读取。已保存的回答和文件会保留。"));
    } finally {
      inFlight.current = false;
    }
  }
  useEffect(() => {
    live.current = true;
    load();
    const timer = setInterval(load, 1200);
    return () => {
      live.current = false;
      clearInterval(timer);
    };
  }, [workId]);
  if (!workId || (queue && !queue.items.length))
    return (
      <Empty icon={FileText} title={t("为你选择的岗位写简历")}>
        <NavLink to="/work/search">
          {t("先在岗位搜索与评估中勾选岗位并确认提交")}
        </NavLink>
      </Empty>
    );
  if (!queue) return <p role="status">{error || t("正在读取简历队列…")}</p>;
  return (
    <div className="resume-queue" ref={region}>
      <div className="queue-intro">
        <h2>{t("逐岗补充，一份一份完成")}</h2>
        <p>{t("回答当前岗位的问题后，我们会生成 PDF，再自动开始下一项。")}</p>
      </div>
      {error && (
        <p className="warning" role="alert">
          {error}
        </p>
      )}
      {queue.items.map((item) => {
        const open = expanded === item.id;
        const answered =
          ["writing", "rendering", "ready"].includes(item.status) ||
          (item.status === "paused" && item.phase !== "asking");
        return (
          <section
            className={"resume-accordion " + item.status}
            key={item.id}
            id={"resume-" + item.id}
          >
            <div className="resume-row">
              <button
                className="resume-toggle"
                aria-expanded={open}
                aria-controls={"panel-" + item.id}
                disabled={
                  item.status === "queued" || item.status === "cancelled"
                }
                onClick={() => setExpanded(open ? "" : item.id)}
              >
                <span className="resume-position">{item.position}</span>
                <span className="resume-title">
                  {item.title}
                  <span className="resume-org"> · {item.organization}</span>
                </span>
                <ChevronDown size={18} className={open ? "rotated" : ""} />
              </button>
              {item.download_url && (
                <a className="download-link" href={item.download_url}>
                  <Download size={16} />
                  {t("下载 PDF")}
                </a>
              )}
              {item.status === "ready" && (
                <span className="ready-label">
                  <Check size={15} />
                  {t("已完成")}
                </span>
              )}
            </div>
            {open && (
              <div id={"panel-" + item.id} className="resume-panel">
                <div
                  className={
                    "resume-step" + (answered ? " finished" : " current")
                  }
                >
                  <div className="step-marker">
                    {answered ? <Check size={16} /> : "1"}
                  </div>
                  <div className="step-content">
                    <h3>{answered ? t("问题已回答") : t("回答问题")}</h3>
                    {item.status === "asking" && (
                      <p className="inline-progress" role="status">
                        <LoaderCircle className="spin" size={16} />
                        {t("正在准备问题…")}
                      </p>
                    )}
                    {item.status === "awaiting_answers" && (
                      <AnswerForm
                        key={item.id}
                        item={item}
                        onSubmitted={load}
                      />
                    )}
                    {item.status === "paused" && item.phase === "asking" && (
                      <TaskRecovery taskId={item.task_id} onResume={load} />
                    )}
                  </div>
                </div>
                <div
                  className={"resume-step last" + (answered ? " current" : "")}
                >
                  <div className="step-marker">
                    {item.status === "ready" ? <Check size={16} /> : "2"}
                  </div>
                  <div className="step-content">
                    <h3>{t("生成简历")}</h3>
                    {["writing", "rendering"].includes(item.status) && (
                      <p className="inline-progress" role="status">
                        <LoaderCircle className="spin" size={16} />
                        {t("简历生成中…")}
                      </p>
                    )}
                    {item.status === "paused" && item.phase !== "asking" && (
                      <TaskRecovery taskId={item.task_id} onResume={load} />
                    )}
                    {item.download_url && (
                      <p className="resume-ready">
                        {t("简历已完成，")}
                        <a href={item.download_url}>{t("下载 PDF")}</a>
                      </p>
                    )}
                  </div>
                </div>
              </div>
            )}
          </section>
        );
      })}
      {queue.complete && (
        <div className="all-done" role="status">
          {t("完成啦^-^")}
        </div>
      )}
    </div>
  );
}
