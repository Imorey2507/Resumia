import { t } from "./i18n";
import type { components } from "./api/generated";
import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  createBrowserRouter,
  RouterProvider,
  NavLink,
  Routes,
  Route,
  Navigate,
} from "react-router-dom";
import {
  Compass,
  UserRound,
  Workflow,
  FileCheck,
  UsersRound,
  Settings as SettingsIcon,
  LogOut,
  CircleHelp,
  X,
} from "lucide-react";
import { api, setCsrfToken } from "./api/client";
import { Notify } from "./components/shared";
import type { RecordData } from "./components/shared";
import Profile from "./pages/Profile";
import Work from "./pages/Work";
import Completed from "./pages/Completed";
import Users from "./pages/Users";
import Settings from "./pages/Settings";
import Login from "./pages/Login";
import "./style.css";
function App() {
  const [message, setMessage] = useState("");
  const [user, setUser] = useState<components["schemas"]["UserView"] | null>(
    null,
  );
  const [setup, setSetup] = useState(false);
  const [loading, setLoading] = useState(true);
  const [health, setHealth] = useState<
    components["schemas"]["HealthView"] | null
  >(null);
  useEffect(() => {
    async function initialize() {
      try {
        const status = await api("/auth/status");
        setSetup(status.setup_required);
        if (!status.setup_required) {
          const result = await api("/auth/me");
          setCsrfToken(result.csrf_token);
          setUser(result.user);
        }
      } catch (error) {
        if (!String(error).includes("请先登录"))
          setMessage((error as Error).message);
      } finally {
        setLoading(false);
      }
    }
    initialize();
    const expire = () => {
      setUser(null);
      setCsrfToken("");
    };
    window.addEventListener("session-expired", expire);
    return () => window.removeEventListener("session-expired", expire);
  }, []);
  useEffect(() => {
    if (!user) return;
    const load = () =>
      api("/health")
        .then(setHealth)
        .catch((error) => setMessage(error.message));
    load();
    const timer = setInterval(load, 8000);
    return () => clearInterval(timer);
  }, [user]);
  useEffect(() => {
    if (!message) return;
    const timer = setTimeout(() => setMessage(""), 6000);
    return () => clearTimeout(timer);
  }, [message]);
  async function logout() {
    try {
      await api("/auth/logout", "POST");
      setUser(null);
      setCsrfToken("");
    } catch (error) {
      setMessage((error as Error).message);
    }
  }
  return (
    <Notify.Provider value={setMessage}>
      {loading ? (
        <div className="login-loading">{t("正在验证会话…")}</div>
      ) : !user ? (
        <Login
          setup={setup}
          onLogin={(value) => {
            setUser(value);
            setSetup(false);
          }}
        />
      ) : (
        <>
          <div className="shell" key={user.id}>
            <aside className="sidebar">
              <NavLink className="brand" to="/work/preferences">
                <span className="brand-icon">
                  <Compass size={25} />
                </span>
                <span>
                  Resumia<small>{t("把经历，带向下一站。")}</small>
                </span>
              </NavLink>
              <div className="nav-label">{t("工作空间")}</div>
              <nav>
                <NavLink to="/profile">
                  <UserRound size={19} />
                  {t("用户资料")}
                </NavLink>
                <NavLink to="/work">
                  <Workflow size={19} />
                  {t("当前工作")}
                </NavLink>
                <NavLink to="/completed">
                  <FileCheck size={19} />
                  {t("已完成工作")}
                </NavLink>
                <NavLink to="/users">
                  <UsersRound size={19} />
                  {t("用户管理")}
                </NavLink>
                <NavLink to="/settings">
                  <SettingsIcon size={19} />
                  {t("系统设置")}
                </NavLink>
              </nav>
              <div className="sidebar-account">
                <span className="avatar">{user.display_name.slice(0, 1)}</span>
                <div>
                  <strong>{user.display_name}</strong>
                  <small>
                    {user.role === "admin" ? t("管理员") : t("普通用户")}
                  </small>
                </div>
              </div>
              <button className="logout-button" onClick={logout}>
                <LogOut size={18} />
                Logout
              </button>
            </aside>
            <div className="body">
              <header className="topbar">
                <span>
                  {t("工作空间 /")} {user.username}
                </span>
                <span className="local-tag">
                  <span />{" "}
                  {health?.demo_mode ? t("测试演示数据") : t("已验证登录")}
                </span>
              </header>
              <main>
                <Routes>
                  <Route path="/profile" element={<Profile />} />
                  <Route
                    path="/work/resumes/:jobId"
                    element={<Work health={health} />}
                  />
                  <Route path="/work/*" element={<Work health={health} />} />
                  <Route path="/completed" element={<Completed />} />
                  <Route path="/users" element={<Users currentUser={user} />} />
                  <Route path="/settings" element={<Settings />} />
                  <Route
                    path="*"
                    element={<Navigate to="/work/preferences" replace />}
                  />
                </Routes>
              </main>
            </div>
          </div>
        </>
      )}
      <footer className="license-footer">
        <a
          href="https://github.com/Imorey2507/Resumia/tree/v2.0.0"
          target="_blank"
          rel="noreferrer"
        >
          Resumia · {t("源代码")}
        </a>
        <span> · </span>
        <a
          href="https://github.com/Imorey2507/Resumia/blob/v2.0.0/LICENSE"
          target="_blank"
          rel="noreferrer"
        >
          AGPL-3.0
        </a>
      </footer>
      {message && (
        <div role="status" className="toast">
          <CircleHelp size={18} />
          {t(message)}
          <button aria-label={t("关闭通知")} onClick={() => setMessage("")}>
            <X size={16} />
          </button>
        </div>
      )}
    </Notify.Provider>
  );
}
const router = createBrowserRouter([{ path: "*", element: <App /> }]);
createRoot(document.getElementById("root")!).render(
  <RouterProvider router={router} />,
);
