import { t } from "../i18n";
import { useContext, useEffect, useRef, useState } from "react";
import { NavLink, useNavigate } from "react-router-dom";
import { Search as SearchIcon, LoaderCircle } from "lucide-react";
import { v2 } from "../api/client";
import type { Search } from "../api/v2types";
import { Empty, Notify } from "../components/shared";
import TaskRecovery from "../components/TaskRecovery";

export default function Jobs({ searchId }: { searchId: string | null }) {
  const [search, setSearch] = useState<Search | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const lock = useRef(false);
  const loading = useRef(false);
  const generation = useRef(0);
  const alive = useRef(true);
  const notify = useContext(Notify);
  const navigate = useNavigate();
  async function load() {
    if (!searchId || lock.current || loading.current) return;
    loading.current = true;
    const requested = generation.current;
    try {
      const result = await v2("/searches/" + searchId);
      if (alive.current && !lock.current && requested === generation.current) {
        setSearch(result);
        setError("");
      }
    } catch {
      if (alive.current)
        setError(t("连接暂时中断，正在重新读取。已有岗位和选择会保留。"));
    } finally {
      loading.current = false;
    }
  }
  useEffect(() => {
    alive.current = true;
    load();
    const timer = setInterval(load, 1500);
    return () => {
      alive.current = false;
      clearInterval(timer);
    };
  }, [searchId]);
  if (!searchId)
    return (
      <Empty icon={SearchIcon} title={t("先告诉我们你的求职意愿")}>
        <NavLink to="/work/preferences">{t("填写条件并开始搜索")}</NavLink>
      </Empty>
    );
  if (!search) return <p role="status">{error || t("正在读取搜索结果…")}</p>;
  const selected = search.items
    .filter((item) => item.selected)
    .map((item) => item.id);
  const ended = ["target_reached", "exhausted"].includes(search.status);
  let label = t("已找到 ") + search.found_count + " / " + search.target_count;
  if (search.status === "exhausted")
    label = search.found_count
      ? t("本次找到 ") +
        search.found_count +
        t(" 个，目标 ") +
        search.target_count +
        t(" 个")
      : t("本次没有找到符合条件的岗位");
  async function choose(id: string, checked: boolean) {
    if (!search || lock.current) return;
    lock.current = true;
    generation.current += 1;
    setBusy(true);
    const next = new Set(selected);
    if (checked) next.add(id);
    else next.delete(id);
    setSearch({
      ...search,
      items: search.items.map((item) => ({
        ...item,
        selected: next.has(item.id),
      })),
    });
    try {
      const result = await v2("/searches/" + search.id + "/selection", "PUT", {
        version: search.version,
        result_ids: Array.from(next),
      });
      if (alive.current) setSearch(result);
    } catch (e) {
      if (alive.current) setSearch(search);
      notify((e as Error).message);
    } finally {
      lock.current = false;
      if (alive.current) setBusy(false);
    }
  }
  return (
    <section className="v2-search">
      <div className="search-summary">
        <div>
          <h2 aria-live="polite">{label}</h2>
          <p>
            {search.status === "searching"
              ? t("正在搜索与评估，你可以先勾选感兴趣的岗位。")
              : search.confirmed
                ? t("已提交选择，简历队列已经建立。")
                : t("勾选想编写简历的岗位，再确认提交。")}
          </p>
        </div>
        {search.status === "searching" && (
          <LoaderCircle className="spin" size={20} />
        )}
      </div>
      {error && (
        <p className="warning" role="alert">
          {error}
        </p>
      )}
      {search.status === "paused" && (
        <TaskRecovery taskId={search.task_id} onResume={load} />
      )}
      {search.items.map((item) => (
        <article
          className={"job-result" + (item.selected ? " selected" : "")}
          key={item.id}
          data-result-id={item.id}
        >
          <label className="job-selection">
            <input
              type="checkbox"
              aria-label={
                t("选择 ") + item.card.title + " · " + item.card.organization
              }
              checked={item.selected}
              disabled={busy || search.confirmed}
              onChange={(e) => choose(item.id, e.target.checked)}
            />
            <span className={"job-grade grade-" + item.card.grade}>
              {item.card.grade}
            </span>
          </label>
          <div className="job-content">
            <h3>{item.card.title}</h3>
            <p className="job-organization">{item.card.organization}</p>
            <p className="job-description">
              {item.card.description.replace(/\s*cite.*?/g, "")}{" "}
              {item.references.map((reference, index) => (
                <a
                  key={reference.url}
                  href={reference.url}
                  target="_blank"
                  rel="noreferrer"
                  title={reference.title}
                  aria-label={reference.title + t(" 引用 ") + (index + 1)}
                >
                  [{index + 1}]
                </a>
              ))}
            </p>
            <p className="job-reason">{item.card.reason}</p>
          </div>
        </article>
      ))}
      {ended && !search.found_count && (
        <p>
          <NavLink to="/work/preferences">{t("返回修改条件")}</NavLink>
        </p>
      )}
      {search.confirmed ? (
        <div className="search-confirm">
          <NavLink className="button-link" to="/work/resumes">
            {t("继续编写简历")}
          </NavLink>
        </div>
      ) : (
        <div className="search-confirm">
          <span>
            {t("已选择")} {selected.length} {t("个岗位")}
          </span>
          <button
            className="primary"
            disabled={!ended || !selected.length || busy}
            onClick={async () => {
              if (lock.current) return;
              lock.current = true;
              setBusy(true);
              try {
                await v2("/searches/" + search.id + "/confirm", "POST", {
                  version: search.version,
                  result_ids: selected,
                });
                window.dispatchEvent(new Event("work-progress"));
                navigate("/work/resumes");
              } catch (e) {
                notify((e as Error).message);
              } finally {
                lock.current = false;
                setBusy(false);
              }
            }}
          >
            {t("确认提交")}
          </button>
        </div>
      )}
    </section>
  );
}
