import { t } from "../i18n";
import { useContext, useEffect, useState } from "react";
import { Save, PlugZap, KeyRound } from "lucide-react";
import { api } from "../api/client";
import { Heading, Notify, BusyIndicator } from "../components/shared";
import type { components } from "../api/generated";
type SettingsView = components["schemas"]["SettingsView"];
export default function Settings() {
  const [config, setConfig] = useState<SettingsView | null>(null);
  const [model, setModel] = useState("");
  const [key, setKey] = useState("");
  const [clearKey, setClearKey] = useState(false);
  const [busy, setBusy] = useState(false);
  const [modelVerified, setModelVerified] = useState(false);
  const [searchVerified, setSearchVerified] = useState(false);
  const [oldPassword, setOldPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const notify = useContext(Notify);
  useEffect(() => {
    api("/settings")
      .then((result) => {
        setConfig(result);
        setModel(result.llm_model);
      })
      .catch((error) => notify(error.message));
  }, []);
  const unsaved =
    model !== (config?.llm_model || "") || Boolean(key) || clearKey;
  async function save() {
    setBusy(true);
    try {
      const result = await api("/settings", "PUT", {
        llm_model: model,
        openai_api_key: key || null,
        clear_openai_key: clearKey,
      });
      setConfig(result);
      setModel(result.llm_model);
      setKey("");
      setClearKey(false);
      setModelVerified(false);
      setSearchVerified(false);
      notify(t("系统设置已保存"));
    } catch (error) {
      notify((error as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <Heading
        title={t("系统设置")}
        description={t("配置模型、搜索服务和账号安全。密钥只保存在服务端。")}
      />
      {busy && <BusyIndicator label={t("正在保存或验证配置，请稍候")} />}
      <div className="settings-grid">
        <section className="panel">
          <h2>{t("大模型配置")}</h2>
          <p className="muted">
            {t("供应商：OpenAI · 生成与联网搜索共用密钥和模型")}
          </p>
          <label>
            {t("模型名称")}
            <input
              value={model}
              disabled={config === null || busy}
              onChange={(e) => setModel(e.target.value)}
              placeholder={t("输入支持结构化输出和 web_search 的模型名称")}
            />
          </label>
          <label>
            OpenAI API Key
            <input
              type="password"
              autoComplete="off"
              value={key}
              disabled={config === null || busy}
              onChange={(e) => setKey(e.target.value)}
              placeholder={
                config?.openai_configured
                  ? t("已配置；留空保留原密钥")
                  : t("尚未配置")
              }
            />
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={clearKey}
              onChange={(e) => setClearKey(e.target.checked)}
            />
            {t("清除共用 OpenAI 密钥")}
          </label>
          <div className="inline">
            <button
              className="primary"
              disabled={config === null || busy}
              onClick={save}
            >
              <Save size={16} />
              {t("保存设置")}
            </button>
            <button
              disabled={
                busy ||
                unsaved ||
                !config?.openai_configured ||
                !config?.llm_model
              }
              onClick={async () => {
                setBusy(true);
                try {
                  const result = await api("/settings/test-model", "POST");
                  setModelVerified(result.connected === true);
                  notify(result.message);
                } catch (error) {
                  notify((error as Error).message);
                } finally {
                  setBusy(false);
                }
              }}
            >
              <PlugZap size={16} />
              {t("测试大模型")}
            </button>
          </div>
          {unsaved && (
            <p className="warning">{t("配置尚未保存，请先保存再测试。")}</p>
          )}
          {modelVerified && !unsaved && (
            <span className="badge ready">
              {t("已保存配置的大模型测试通过")}
            </span>
          )}
          <p className="privacy">
            {t(
              "测试会调用所配置的模型，可能产生少量费用。相关资料仅在生成或导入时发送给该服务。",
            )}
          </p>
        </section>
        <section className="panel settings-guide">
          <h2>{t("如何配置大模型")}</h2>
          <ol>
            <li>
              {t("在 OpenAI 控制台建立 API Key，确认账号已启用 API 计费。")}
            </li>
            <li>
              {t(
                "填写账号可用、同时支持 Responses 结构化输出与 web_search 的模型名称。",
              )}
            </li>
            <li>{t("粘贴 API Key，保存后点击“测试大模型”。")}</li>
            <li>
              {t(
                "分别通过“大模型测试”和“联网搜索测试”后，即可搜索岗位与生成材料。",
              )}
            </li>
          </ol>
          <a
            href="https://platform.openai.com/api-keys"
            target="_blank"
            rel="noopener noreferrer"
          >
            {t("打开 OpenAI API 控制台")}
          </a>
          <p className="muted">
            {t(
              "ChatGPT 订阅与 API 计费独立。联网搜索有工具调用费用及模型用量费用；无需另申请搜索密钥。",
            )}
          </p>
        </section>
        <section className="panel">
          <h2>{t("岗位搜索")}</h2>
          <p>{t("搜索服务：OpenAI 联网搜索（web_search）")}</p>
          <p className="muted">
            {t(
              "与大模型共用上方保存的 OpenAI API Key 和模型，无需单独申请搜索密钥。",
            )}
          </p>
          <p className="muted">
            {t("当前搜索模型：")}
            {config?.search_model || t("尚未配置")}
          </p>
          <span
            className={
              "badge " + (config?.search_configured ? "ready" : "pending")
            }
          >
            {config?.search_configured
              ? searchVerified && !unsaved
                ? t("已保存配置的联网搜索测试通过")
                : t("凭证已配置，需测试联网能力")
              : t("请先配置共用密钥和模型")}
          </span>
          <button
            className="secondary wide"
            disabled={busy || unsaved || !config?.search_configured}
            onClick={async () => {
              setBusy(true);
              try {
                const result = await api("/settings/test-search", "POST");
                setSearchVerified(result.connected === true);
                notify(
                  t(result.message) +
                    t("；返回 ") +
                    result.results_count +
                    t(" 个岗位"),
                );
              } catch (error) {
                notify((error as Error).message);
              } finally {
                setBusy(false);
              }
            }}
          >
            <PlugZap size={16} />
            {t("测试联网搜索")}
          </button>
          <p className="privacy">
            {t(
              "联网测试会实际调用 OpenAI 搜索并产生相应用量。搜索仅发送岗位条件，不发送姓名、电话、邮箱或履历。一次请求内完成搜索、评估及引用关联校验。",
            )}
          </p>
        </section>
        <section className="panel">
          <h2>
            <KeyRound size={17} />
            {t("修改密码")}
          </h2>
          <label>
            {t("当前密码")}
            <input
              type="password"
              autoComplete="current-password"
              value={oldPassword}
              onChange={(e) => setOldPassword(e.target.value)}
            />
          </label>
          <label>
            {t("新密码")}
            <input
              type="password"
              autoComplete="new-password"
              minLength={12}
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
            />
          </label>
          <button
            disabled={newPassword.length < 12}
            onClick={async () => {
              try {
                await api("/auth/password", "POST", {
                  current_password: oldPassword,
                  new_password: newPassword,
                });
                window.dispatchEvent(new Event("session-expired"));
              } catch (error) {
                notify((error as Error).message);
              }
            }}
          >
            {t("修改并重新登录")}
          </button>
        </section>
      </div>
    </>
  );
}
