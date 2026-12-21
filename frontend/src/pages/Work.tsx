import { t } from "../i18n";
import { useContext, useEffect, useRef, useState } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { Check, Plus } from "lucide-react";
import { v2 } from "../api/client";
import type { WorkStatus } from "../api/v2types";
import { Notify } from "../components/shared";
import type { RecordData } from "../components/shared";
import CriteriaEditor from "../components/CriteriaEditor";
import Jobs from "./Jobs";
import Workspace from "./Workspace";

export default function Work(_props: { health?: RecordData | null }) {
  const [status, setStatus] = useState<WorkStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const notify = useContext(Notify);
  const navigate = useNavigate();
  const location = useLocation();
  const epoch = useRef(0);
  useEffect(() => {
    let alive = true;
    let inFlight = false;
    async function load() {
      if (inFlight) return;
      inFlight = true;
      const generation = epoch.current;
      try {
        const value: WorkStatus = await v2("/work/status");
        if (!alive || generation !== epoch.current) return;
        setStatus(value);
      } catch (e) {
        if (alive) notify((e as Error).message);
      } finally {
        inFlight = false;
      }
    }
    const changed = () => {
      epoch.current += 1;
      setStatus(null);
      inFlight = false;
      load();
    };
    load();
    const timer = setInterval(load, 1800);
    window.addEventListener("work-started", changed);
    return () => {
      alive = false;
      clearInterval(timer);
      window.removeEventListener("work-started", changed);
    };
  }, []);
  useEffect(() => {
    if (!status) return;
    const path = location.pathname;
    if (
      path === "/work" ||
      path === "/work/" ||
      path.includes("workspace") ||
      path.includes("publish") ||
      /^\/work\/resumes\/.+/.test(path)
    )
      navigate("/work/" + status.current_step, { replace: true });
    if (path.includes("matching")) navigate("/work/search", { replace: true });
  }, [status?.work_id, location.pathname]);
  const view = location.pathname.includes("resumes")
    ? "resumes"
    : location.pathname.includes("search") ||
        location.pathname.includes("matching")
      ? "search"
      : "preferences";
  return (
    <>
      <div className="work-header">
        <div>
          <span className="muted">{t("当前工作")}</span>
          <h1>{t("从意愿，到专属简历")}</h1>
        </div>
        <button
          disabled={busy}
          onClick={async () => {
            if (
              status?.has_unfinished_queue &&
              !window.confirm(
                t("新工作会停止当前未完成的简历。已有 PDF 会保留。继续？"),
              )
            )
              return;
            setBusy(true);
            try {
              await v2("/work/new", "POST", {
                replace_active: !!status?.has_unfinished_queue,
              });
              window.dispatchEvent(new Event("work-started"));
              navigate("/work/preferences");
            } catch (e) {
              notify((e as Error).message);
            } finally {
              setBusy(false);
            }
          }}
        >
          <Plus size={16} />
          {t("新工作")}
        </button>
      </div>
      <nav className="workflow-nodes v2-nodes" aria-label={t("工作流程")}>
        {(
          status?.steps || [
            { key: "preferences", label: t("求职意愿"), state: "active" },
            { key: "search", label: t("岗位搜索与评估"), state: "waiting" },
            { key: "resumes", label: t("简历编写与输出"), state: "waiting" },
          ]
        ).map((step, index) => (
          <NavLink
            key={step.key}
            to={"/work/" + step.key}
            className={
              "workflow-node " +
              step.state +
              (view === step.key ? " viewing" : "")
            }
            aria-current={view === step.key ? "step" : undefined}
          >
            <span className="node-symbol">
              {step.state === "completed" ? <Check size={18} /> : index + 1}
            </span>
            <span>
              <strong>{t(step.label)}</strong>
              <small>
                {step.state === "completed"
                  ? t("已完成")
                  : step.state === "active"
                    ? t("进行中")
                    : t("未开始")}
              </small>
            </span>
          </NavLink>
        ))}
      </nav>
      {view === "preferences" && <CriteriaEditor />}
      {view === "search" && (
        <Jobs
          key={status?.work_id || "empty"}
          searchId={status?.search_id || null}
        />
      )}
      {view === "resumes" && (
        <Workspace
          key={status?.work_id || "empty"}
          workId={status?.work_id || null}
        />
      )}
    </>
  );
}
