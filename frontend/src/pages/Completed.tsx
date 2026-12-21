import { dateLocale, t } from "../i18n";
import { useContext, useEffect, useState } from "react";
import { Download, FileCheck } from "lucide-react";
import { v2 } from "../api/client";
import type { CompletedGroup } from "../api/v2types";
import { Empty, Heading, Notify } from "../components/shared";
export default function Completed() {
  const [groups, setGroups] = useState<CompletedGroup[] | null>(null);
  const notify = useContext(Notify);
  useEffect(() => {
    let alive = true;
    const load = () =>
      v2("/completed")
        .then((value) => {
          if (alive) setGroups(value);
        })
        .catch((e) => {
          if (alive) notify(e.message);
        });
    load();
    const timer = setInterval(load, 4000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, []);
  return (
    <>
      <Heading
        title={t("已完成工作")}
        description={t("每份完成的简历都保存在这里，可以随时下载。")}
      />
      {!groups ? (
        <p role="status">{t("正在读取简历…")}</p>
      ) : !groups.length ? (
        <Empty icon={FileCheck} title={t("生成好的简历会保存在这里")}>
          {t("完成第一份简历后，就可以在这里找到它。")}
        </Empty>
      ) : (
        groups.map((group) => (
          <section className="panel completed-group" key={group.work_id}>
            <h2>
              {new Date(group.created_at).toLocaleString(dateLocale())}{" "}
              {t("的工作")}
            </h2>
            <div className="completed-files">
              {group.items.map((item) => (
                <article className="completed-file" key={item.id}>
                  <FileCheck size={22} />
                  <div>
                    <strong>{item.title}</strong>
                    <p>{item.organization}</p>
                    <small className="muted">
                      {new Date(item.ready_at).toLocaleString(dateLocale())}
                    </small>
                  </div>
                  <a className="download-link" href={item.download_url}>
                    <Download size={16} />
                    {t("下载 PDF")}
                  </a>
                </article>
              ))}
            </div>
          </section>
        ))
      )}
    </>
  );
}
