"use client";

import { ExternalLink, LogOut } from "lucide-react";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useState } from "react";
import { apiFetch, postJson, UNAUTHORIZED_EVENT } from "./api";
import { AppHeader } from "./AppHeader";
import styles from "./auth.module.css";

export type Role = "student" | "staff" | "admin";
export type SessionUser = { email: string; name: string; picture: string; role: Role };
type Providers = { google: boolean; googleDevice: boolean; dev: boolean };
type SessionState = {
  user: SessionUser | null;
  providers: Providers;
  redirectOrigins: string[];
};
type SessionContextValue = SessionState & { refresh: () => Promise<void>; signOut: () => Promise<void> };

const ROLE_RANK: Record<Role, number> = { student: 0, staff: 1, admin: 2 };
const ROLE_LABEL: Record<Role, string> = { student: "Student", staff: "Staff", admin: "Admin" };
const SessionContext = createContext<SessionContextValue | null>(null);

export function useSession(): SessionContextValue | null {
  return useContext(SessionContext);
}

function signInMessage(): string {
  const reason = new URLSearchParams(window.location.search).get("signin");
  if (reason === "cancelled") return "Google sign-in was cancelled.";
  if (reason === "failed") return "Google sign-in failed. Please try again.";
  if (reason === "expired") return "The sign-in attempt expired. Please try again.";
  return "";
}

function clearSignInParam() {
  const url = new URL(window.location.href);
  if (!url.searchParams.has("signin")) return;
  url.searchParams.delete("signin");
  window.history.replaceState({}, "", url);
}

type DeviceLogin = { loginId: string; userCode: string; verificationUrl: string; interval: number };

function DeviceSignIn({ onSignedIn }: { onSignedIn: () => Promise<void> }) {
  const [login, setLogin] = useState<DeviceLogin | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!login) return;
    let active = true;
    let timer = 0;
    async function poll() {
      try {
        const response = await postJson("/api/auth/device/poll", { loginId: login!.loginId });
        if (!active) return;
        if (response.status === 200) { await onSignedIn(); return; }
        if (response.status !== 202) {
          setMessage((await response.text()).trim() || "Sign-in failed.");
          setLogin(null);
          return;
        }
      } catch {
        if (!active) return;
      }
      timer = window.setTimeout(() => void poll(), Math.max(2, login!.interval) * 1000);
    }
    timer = window.setTimeout(() => void poll(), Math.max(2, login.interval) * 1000);
    return () => { active = false; window.clearTimeout(timer); };
  }, [login, onSignedIn]);

  async function start() {
    setBusy(true);
    setMessage("");
    try {
      const response = await postJson("/api/auth/device/start");
      if (!response.ok) throw new Error((await response.text()).trim());
      setLogin(await response.json());
    } catch (error) {
      setMessage(error instanceof Error && error.message ? error.message : "Google sign-in could not start.");
    } finally {
      setBusy(false);
    }
  }

  if (!login) {
    return (
      <>
        <button type="button" className={styles.googleButton} disabled={busy} onClick={() => void start()}>
          <GoogleMark /> {busy ? "Starting..." : "Sign in with Google"}
        </button>
        {message && <p className={styles.error} role="alert">{message}</p>}
      </>
    );
  }
  return (
    <div className={styles.device} aria-live="polite">
      <p>Open Google, choose your account, and enter this code:</p>
      <strong className={styles.code}>{login.userCode}</strong>
      <div className={styles.deviceActions}>
        <a className={styles.googleButton} href={login.verificationUrl} target="_blank" rel="noreferrer">
          Open google.com/device <ExternalLink size={15} aria-hidden="true" />
        </a>
        <button type="button" className={styles.linkButton} onClick={() => void navigator.clipboard?.writeText(login.userCode)}>Copy code</button>
      </div>
      <p className={styles.hint}>This page signs you in automatically after you approve. Waiting for Google...</p>
      <button type="button" className={styles.linkButton} onClick={() => setLogin(null)}>Cancel</button>
    </div>
  );
}

function GoogleMark() {
  return (
    <svg width="17" height="17" viewBox="0 0 48 48" aria-hidden="true">
      <path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.2 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.4-.4-3.5z" />
      <path fill="#FF3D00" d="m6.3 14.7 6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z" />
      <path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-7.9l-6.5 5C9.5 39.6 16.2 44 24 44z" />
      <path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.4-.4-3.5z" />
    </svg>
  );
}

function DevSignIn({ defaultRole, onSignedIn }: { defaultRole: Role; onSignedIn: () => Promise<void> }) {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>(defaultRole);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setMessage("");
    try {
      const response = await postJson("/api/auth/dev-login", { email, role });
      if (!response.ok) throw new Error((await response.text()).trim());
      await onSignedIn();
    } catch (error) {
      setMessage(error instanceof Error && error.message ? error.message : "Sign-in failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className={styles.devForm} onSubmit={(event) => void submit(event)}>
      <p className={styles.devTitle}>Development sign-in</p>
      <label htmlFor="dev-email">Email</label>
      <input id="dev-email" type="email" autoComplete="email" required value={email} onChange={(event) => setEmail(event.target.value)} placeholder="name@example.com" />
      <label htmlFor="dev-role">Role</label>
      <select id="dev-role" value={role} onChange={(event) => setRole(event.target.value as Role)}>
        <option value="student">Student</option>
        <option value="staff">Staff</option>
        <option value="admin">Admin</option>
      </select>
      <button type="submit" className={styles.secondaryButton} disabled={busy}>{busy ? "Signing in..." : "Sign in for development"}</button>
      <p className={styles.hint}>Available only while AUTH_DEV_LOGIN is on. Production uses Google only.</p>
      {message && <p className={styles.error} role="alert">{message}</p>}
    </form>
  );
}

function SignInScreen({ surface, role, state, refresh }: { surface: string; role: Role; state: SessionState; refresh: () => Promise<void> }) {
  const [message] = useState(signInMessage);
  const [origin, setOrigin] = useState("");
  useEffect(() => { setOrigin(window.location.origin); clearSignInParam(); }, []);
  const redirectAllowed = state.providers.google && state.redirectOrigins.includes(origin);
  const noGoogle = !redirectAllowed && !state.providers.googleDevice;
  const next = typeof window === "undefined" ? "/" : window.location.pathname + window.location.search;

  return (
    <div className={styles.page}>
      <AppHeader surface={surface} />
      <main className={styles.main}>
        <section className={styles.card} aria-labelledby="sign-in-heading">
          <h1 id="sign-in-heading">Sign in</h1>
          <p className={styles.lead}>Use your Google account to open the {surface.toLowerCase()} {role === "student" ? "page" : "console"}.</p>
          {message && <p className={styles.error} role="alert">{message}</p>}
          {redirectAllowed && (
            <a className={styles.googleButton}
              href={`/api/auth/google/login?origin=${encodeURIComponent(origin)}&next=${encodeURIComponent(next)}`}>
              <GoogleMark /> Continue with Google
            </a>
          )}
          {!redirectAllowed && state.providers.googleDevice && <DeviceSignIn onSignedIn={refresh} />}
          {noGoogle && (
            <p className={styles.hint}>
              {state.providers.google
                ? "Google redirect sign-in works on localhost or HTTPS addresses. Configure Google device sign-in to sign in from a phone on the local network."
                : "Google sign-in is not configured on this server."}
            </p>
          )}
          {state.providers.dev && <DevSignIn defaultRole={role} onSignedIn={refresh} />}
        </section>
      </main>
    </div>
  );
}

export function AuthGate({ role, surface, children }: { role: Role; surface: string; children: ReactNode }) {
  const [state, setState] = useState<SessionState | null>(null);
  const [failed, setFailed] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const response = await apiFetch("/api/auth/session");
      if (!response.ok) throw new Error("Session unavailable");
      setState(await response.json());
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, []);

  const signOut = useCallback(async () => {
    try { await postJson("/api/auth/logout"); } finally { await refresh(); }
  }, [refresh]);

  useEffect(() => {
    void refresh();
    const onUnauthorized = () => void refresh();
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
  }, [refresh]);

  useEffect(() => {
    if (!failed) return;
    const timer = window.setTimeout(() => void refresh(), 5000);
    return () => window.clearTimeout(timer);
  }, [failed, refresh]);

  if (!state) {
    return (
      <div className={styles.page}>
        <AppHeader surface={surface} />
        <main className={styles.main}><p className={styles.lead} role="status">{failed ? "The server is unavailable. Retrying..." : "Loading..."}</p></main>
      </div>
    );
  }
  if (!state.user) return <SignInScreen surface={surface} role={role} state={state} refresh={refresh} />;
  const value: SessionContextValue = { ...state, refresh, signOut };
  if (ROLE_RANK[state.user.role] < ROLE_RANK[role]) {
    return (
      <SessionContext.Provider value={value}>
        <div className={styles.page}>
          <AppHeader surface={surface} />
          <main className={styles.main}>
            <section className={styles.card}>
              <h1>No access</h1>
              <p className={styles.lead}>{state.user.email} is signed in as {ROLE_LABEL[state.user.role].toLowerCase()}. This page needs {ROLE_LABEL[role].toLowerCase()} access. Ask an admin to change your role.</p>
              <button type="button" className={styles.secondaryButton} onClick={() => void signOut()}>Sign in with another account</button>
            </section>
          </main>
        </div>
      </SessionContext.Provider>
    );
  }
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function AccountMenu() {
  const session = useSession();
  if (!session?.user) return null;
  const { user } = session;
  return (
    <div className={styles.account}>
      <span className={styles.accountText}>
        <strong>{user.name || user.email}</strong>
        <small>{ROLE_LABEL[user.role]}</small>
      </span>
      <button type="button" className={styles.signOut} onClick={() => void session.signOut()} aria-label="Sign out" title="Sign out">
        <LogOut size={17} aria-hidden="true" />
      </button>
    </div>
  );
}
