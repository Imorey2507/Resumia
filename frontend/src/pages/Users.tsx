import { t } from "../i18n";
import { useContext, useEffect, useState } from "react";
import { Plus, UsersRound } from "lucide-react";
import { api } from "../api/client";
import { Heading, Notify, Modal } from "../components/shared";
import type { RecordData } from "../components/shared";
export default function Users({ currentUser }: { currentUser: RecordData }) {
  const [rows, setRows] = useState<RecordData[]>([]);
  const [show, setShow] = useState(false);
  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState("user");
  const notify = useContext(Notify);
  const load = () =>
    api("/users")
      .then(setRows)
      .catch((error) => notify(error.message));
  useEffect(() => {
    if (currentUser.role === "admin") load();
  }, []);
  async function change(user: RecordData, body: RecordData) {
    try {
      await api("/users/" + user.id, "PATCH", body);
      notify(t("用户已更新；角色、密码或启用状态变化后需重新登录"));
      load();
    } catch (error) {
      notify((error as Error).message);
    }
  }
  return (
    <>
      <Heading
        title={t("用户管理")}
        description={t(
          "管理员可建立账号、分配角色和停用访问。每个账号拥有独立的资料与工作记录。",
        )}
        action={
          currentUser.role === "admin" && (
            <button className="primary" onClick={() => setShow(true)}>
              <Plus size={16} />
              {t("添加用户")}
            </button>
          )
        }
      />
      {currentUser.role !== "admin" ? (
        <section className="panel">
          <UsersRound size={28} />
          <h2>
            {t("当前账号：")}
            {currentUser.display_name}
          </h2>
          <p>
            {t(
              "你使用的是普通用户账号。用户管理需要管理员权限，可在系统设置修改自己的密码。",
            )}
          </p>
        </section>
      ) : (
        <section className="panel">
          <table className="users-table">
            <thead>
              <tr>
                <th>{t("用户")}</th>
                <th>{t("角色")}</th>
                <th>{t("状态")}</th>
                <th>{t("操作")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((user) => (
                <tr key={user.id}>
                  <td>
                    <strong>{user.display_name}</strong>
                    <small>{user.username}</small>
                  </td>
                  <td>
                    <select
                      aria-label={user.username + t("角色")}
                      value={user.role}
                      onChange={(e) => change(user, { role: e.target.value })}
                    >
                      <option value="user">{t("普通用户")}</option>
                      <option value="admin">{t("管理员")}</option>
                    </select>
                  </td>
                  <td>
                    <span
                      className={
                        "badge " + (user.enabled ? "ready" : "pending")
                      }
                    >
                      {user.enabled ? t("启用") : t("停用")}
                    </span>
                  </td>
                  <td>
                    <button
                      onClick={() => change(user, { enabled: !user.enabled })}
                    >
                      {user.enabled ? t("停用") : t("启用")}
                    </button>
                    <button
                      onClick={() => {
                        const next = window.prompt(
                          t("输入至少 12 个字符的新密码。重置后所有会话失效。"),
                        );
                        if (next) change(user, { password: next });
                      }}
                    >
                      {t("重置密码")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
      {show && (
        <Modal title={t("建立用户")} close={() => setShow(false)}>
          <label>
            {t("用户名")}
            <input
              value={username}
              onChange={(e) => setUsername(e.target.value)}
            />
          </label>
          <label>
            {t("显示名称")}
            <input
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
            />
          </label>
          <label>
            {t("初始密码")}
            <input
              type="password"
              autoComplete="new-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          <label>
            {t("角色")}
            <select value={role} onChange={(e) => setRole(e.target.value)}>
              <option value="user">{t("普通用户")}</option>
              <option value="admin">{t("管理员")}</option>
            </select>
          </label>
          <button
            className="primary"
            disabled={
              password.length < 12 || username.length < 3 || !displayName
            }
            onClick={async () => {
              try {
                await api("/users", "POST", {
                  username,
                  display_name: displayName,
                  password,
                  role,
                });
                setShow(false);
                setPassword("");
                load();
                notify(t("用户已建立"));
              } catch (error) {
                notify((error as Error).message);
              }
            }}
          >
            {t("建立用户")}
          </button>
        </Modal>
      )}
    </>
  );
}
