import { getLanguage, setLanguage, t } from "../i18n";
import type { Language } from "../i18n";
import type { components } from "../api/generated";
import { useState } from "react";
import { Compass, LockKeyhole, LoaderCircle } from "lucide-react";
import { api, setCsrfToken } from "../api/client";
import type { RecordData } from "../components/shared";
export default function Login({
  setup,
  onLogin,
}: {
  setup: boolean;
  onLogin: (identity: components["schemas"]["UserView"]) => void;
}) {
  const [language, setSelectedLanguage] = useState(getLanguage);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const body: RecordData = { username, password };
      if (setup) {
        body.display_name = displayName;
        body.role = "admin";
      }
      const result = await api(
        setup ? "/auth/setup" : "/auth/login",
        "POST",
        body,
      );
      setCsrfToken(result.csrf_token);
      onLogin(result.user);
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="login-page">
      <div className="login-story">
        <Compass size={40} />
        <h1>
          {t("把每段经历，")}
          <br />
          {t("带向下一站。")}
        </h1>
        <p>
          {t("从求职意愿到专属简历，")}
          <br />
          {t("在一个有据可循的流程里，做好下一次申请。")}
        </p>
        <div className="login-path">
          {t("求职意愿 / 岗位搜索与评估 / 简历编写与输出")}
        </div>
      </div>
      <form className="login-form" onSubmit={submit}>
        <LockKeyhole size={28} />
        <label className="login-language">
          {t("语言")}
          <select
            aria-label={t("语言")}
            value={language}
            onChange={(event) => {
              const next = event.target.value as Language;
              setLanguage(next);
              setSelectedLanguage(next);
            }}
          >
            <option value="en" lang="en">
              English
            </option>
            <option value="zh" lang="zh-CN">
              中文
            </option>
          </select>
        </label>
        <h2>{setup ? t("建立你的工作空间") : t("欢迎回来")}</h2>
        <p>
          {setup
            ? t("创建第一位管理员。之后可在用户管理中添加账号。")
            : t("登录后继续你的求职工作。")}
        </p>
        {setup && (
          <label>
            {t("显示名称")}
            <input
              autoComplete="name"
              required
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
            />
          </label>
        )}
        <label>
          {t("用户名")}
          <input
            autoComplete="username"
            required
            minLength={3}
            maxLength={64}
            value={username}
            onChange={(e) => setUsername(e.target.value)}
          />
        </label>
        <label>
          {t("密码")}
          <input
            type="password"
            autoComplete={setup ? "new-password" : "current-password"}
            required
            minLength={12}
            maxLength={128}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        <small>{t("密码至少 12 个字符。会话在 8 小时后过期。")}</small>
        {error && (
          <p role="alert" className="warning">
            {t(error)}
          </p>
        )}
        <button className="primary wide" disabled={busy}>
          {busy && <LoaderCircle size={16} className="spin" />}
          {setup ? t("创建管理员并进入") : t("登录")}
        </button>
      </form>
    </div>
  );
}
