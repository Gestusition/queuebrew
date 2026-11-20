"use client";

import { apiFetch, postJson } from "@queuebrew/shared/api";
import { type Role, useSession } from "@queuebrew/shared/auth";
import { useCallback, useEffect, useState } from "react";
import styles from "./settings.module.css";

type User = { email: string; name: string; role: Role; lastLoginAt: string | null };

export function UsersPanel() {
  const session = useSession();
  const [users, setUsers] = useState<User[]>([]);
  const [bootstrap, setBootstrap] = useState<string[]>([]);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("staff");
  const [status, setStatus] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  const load = useCallback(async () => {
    const response = await apiFetch("/api/admin/users");
    if (!response.ok) return;
    const result = await response.json();
    setUsers(result.users);
    setBootstrap(result.bootstrapAdmins);
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function assign(target: string, nextRole: Role) {
    setStatus(null);
    const response = await postJson("/api/admin/users", { email: target, role: nextRole });
    if (!response.ok) {
      setStatus({ tone: "error", text: (await response.text()).trim() || "Role could not be changed." });
      return;
    }
    setStatus({ tone: "ok", text: `${target} is now ${nextRole}.` });
    await load();
  }

  return (
    <section className={styles.surface} aria-labelledby="users-heading">
      <div className={styles.surfaceHeading}><h2 id="users-heading">People and roles</h2><span>Google accounts that signed in</span></div>
      <div className={styles.inset}>
        <p className={styles.hint}>Students can take tickets. Staff can also call and complete tickets. Admins can use everything here. Admins listed in ADMIN_EMAILS stay admins.</p>
        {users.map((user) => {
          const locked = bootstrap.includes(user.email) || user.email === session?.user?.email;
          return (
            <div className={styles.userRow} key={user.email}>
              <strong>{user.name || user.email}<small>{user.email}</small></strong>
              <label className={styles.field}>
                <span className={styles.srOnlyLabel}>Role for {user.email}</span>
                <select value={user.role} disabled={locked} onChange={(event) => void assign(user.email, event.target.value as Role)}>
                  <option value="student">Student</option>
                  <option value="staff">Staff</option>
                  <option value="admin">Admin</option>
                </select>
              </label>
            </div>
          );
        })}
        <form className={styles.addUser} onSubmit={(event) => { event.preventDefault(); if (email) void assign(email, role).then(() => setEmail("")); }}>
          <label className={styles.field}>
            <span>Add by email before first sign-in</span>
            <input type="email" required value={email} onChange={(event) => setEmail(event.target.value)} placeholder="name@example.com" />
          </label>
          <label className={styles.field}>
            <span>Role</span>
            <select value={role} onChange={(event) => setRole(event.target.value as Role)}>
              <option value="staff">Staff</option>
              <option value="admin">Admin</option>
              <option value="student">Student</option>
            </select>
          </label>
          <button type="submit" className={styles.primaryButton}>Save role</button>
        </form>
        {status && <p className={styles.status} data-tone={status.tone} role="status">{status.text}</p>}
      </div>
    </section>
  );
}
