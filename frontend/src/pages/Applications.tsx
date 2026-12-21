import { dateLocale, t } from "../i18n";
import React, { useState, useEffect, useContext } from "react";
import { NavLink, useNavigate, useParams } from "react-router-dom";
import {
  Compass,
  Search,
  UserRound,
  Files,
  ArrowUpRight,
  Plus,
  Check,
  CircleHelp,
  SlidersHorizontal,
  MapPin,
  BriefcaseBusiness,
  FileText,
  Download,
  Copy,
  X,
  LoaderCircle,
  ChevronRight,
  ExternalLink,
  History,
  ShieldCheck,
  Square,
  RefreshCw,
} from "lucide-react";
import { api } from "../api/client";
import {
  Notify,
  Heading,
  Empty,
  Badge,
  Tasks,
  Modal,
} from "../components/shared";
import type { RecordData } from "../components/shared";

export default function Applications({
  completedOnly = false,
}: {
  completedOnly?: boolean;
}) {
  const [rows, setRows] = useState<RecordData[]>([]);
  const [filter, setFilter] = useState("all");
  const [modal, setModal] = useState<RecordData | null>(null);
  const [time, setTime] = useState("");
  const [note, setNote] = useState("");
  const [receipt, setReceipt] = useState("");
  const [history, setHistory] = useState<RecordData[] | null>(null);
  const notify = useContext(Notify);
  const navigate = useNavigate();
  const load = () =>
    api("/applications")
      .then((rows) =>
        setRows(
          completedOnly
            ? rows.filter(
                (row: RecordData) => row.display_status === "submitted",
              )
            : rows,
        ),
      )
      .catch((e) => notify(e.message));
  useEffect(() => {
    load();
  }, []);
  async function save() {
    if (!modal) return;
    try {
      if (modal.active_submission_event_id) {
        await api("/applications/" + modal.id + "/corrections", "POST", {
          event_id: modal.active_submission_event_id,
          reason: note,
          replacement_status: "preparing",
        });
      } else {
        await api("/applications/" + modal.id + "/submissions", "POST", {
          base_version: modal.version,
          submitted_at: time ? new Date(time).toISOString() : null,
          note: note || null,
          receipt_reference: receipt || null,
        });
      }
      setModal(null);
      load();
      notify(t("本地记录已保存"));
    } catch (e) {
      notify((e as Error).message);
    }
  }
  return (
    <>
      <Heading
        title={t("每一次申请，都留有记录")}
        description={t(
          "材料准备与提交记录分开保存。这里的提交状态由你手动记录。",
        )}
      />
      <div className="tabs">
        <button
          className={filter === "all" ? "active" : ""}
          onClick={() => setFilter("all")}
        >
          {t("全部申请")} <span className="count">{rows.length}</span>
        </button>
        <button
          className={filter === "needs_input" ? "active" : ""}
          onClick={() => setFilter("needs_input")}
        >
          {t("待补充")}
        </button>
        <button
          className={filter === "submitted" ? "active" : ""}
          onClick={() => setFilter("submitted")}
        >
          {t("已提交（用户标记）")}
        </button>
      </div>
      {rows.filter((r) => filter === "all" || r.display_status === filter)
        .length === 0 ? (
        <Empty icon={Files} title={t("申请准备，从一份专属简历开始")}>
          {t(
            "进入简历工作台，准备申请问题和材料，完成外部提交后在这里留一份记录。",
          )}
        </Empty>
      ) : (
        <div className="application-list">
          {rows
            .filter((r) => filter === "all" || r.display_status === filter)
            .map((row) => (
              <article className="panel application-row" key={row.id}>
                <div className="company-mark">{row.job.company[0]}</div>
                <div className="grow">
                  <span className="company">{row.job.company}</span>
                  <h3>{row.job.title}</h3>
                  <p className="muted">
                    {t("更新于")}{" "}
                    {new Date(row.updated_at).toLocaleString(dateLocale())}
                  </p>
                  <Badge value={row.display_status} />
                </div>
                <div className="actions">
                  <button
                    onClick={() => navigate("/work/resumes/" + row.job_id)}
                  >
                    {t("继续准备")}
                  </button>
                  <button
                    onClick={async () =>
                      setHistory(
                        await api(
                          "/applications/" + row.id + "/submission-events",
                        ),
                      )
                    }
                  >
                    <History size={15} />
                    {t("历史")}
                  </button>
                  <button
                    className={
                      row.active_submission_event_id ? "secondary" : "primary"
                    }
                    onClick={() => {
                      setModal(row);
                      setNote("");
                      setReceipt("");
                      const local = new Date(
                        Date.now() - new Date().getTimezoneOffset() * 60000,
                      );
                      setTime(local.toISOString().slice(0, 16));
                    }}
                  >
                    {row.active_submission_event_id
                      ? t("更正记录")
                      : t("标记已提交")}
                  </button>
                </div>
              </article>
            ))}
        </div>
      )}
      {modal && (
        <Modal
          title={
            modal.active_submission_event_id
              ? t("更正本地提交记录")
              : t("标记已提交（用户报告）")
          }
          close={() => setModal(null)}
        >
          <p>
            {t(
              "这里只保存本地记录，不会向招聘方发送任何内容。当前材料与答案将作为历史快照保留。",
            )}
          </p>
          {!modal.active_submission_event_id && (
            <>
              <label>
                {t("实际提交时间")}
                <input
                  type="datetime-local"
                  value={time}
                  onChange={(e) => setTime(e.target.value)}
                />
              </label>
              <label>
                {t("申请编号 / 回执说明（可选）")}
                <input
                  value={receipt}
                  onChange={(e) => setReceipt(e.target.value)}
                />
              </label>
            </>
          )}
          <label>
            {modal.active_submission_event_id
              ? t("更正原因（必填）")
              : t("备注（可选）")}
            <textarea
              rows={3}
              value={note}
              onChange={(e) => setNote(e.target.value)}
            />
          </label>
          <button
            className="primary"
            onClick={save}
            disabled={!!modal.active_submission_event_id && !note}
          >
            {t("保存本地记录")}
          </button>
        </Modal>
      )}
      {history && (
        <Modal title={t("不可变提交历史")} close={() => setHistory(null)}>
          {history.length === 0 ? (
            <p>{t("尚无提交记录。")}</p>
          ) : (
            history.map((e) => (
              <details key={e.id}>
                <summary>
                  {e.action === "corrected" ? t("更正记录") : t("用户标记提交")}{" "}
                  · {new Date(e.recorded_at).toLocaleString(dateLocale())}
                </summary>
                <pre className="history-json">{JSON.stringify(e, null, 2)}</pre>
              </details>
            ))
          )}
        </Modal>
      )}
    </>
  );
}
