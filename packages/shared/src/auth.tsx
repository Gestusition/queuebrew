"use client";

import { Coffee } from "@phosphor-icons/react";
import { ArrowRight, ExternalLink, LogOut } from "lucide-react";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useRef, useState } from "react";
import { apiFetch, postJson, UNAUTHORIZED_EVENT } from "./api";
import styles from "./auth.module.css";

export type Role = "student" | "staff" | "admin";
export type SessionUser = { email: string; name: string; picture: string; role: Role };
type Providers = { google: boolean; googleDevice: boolean };
type SessionState = {
  user: SessionUser | null;
  providers: Providers;
  redirectOrigins: string[];
};
type SessionContextValue = SessionState & { refresh: () => Promise<void>; signOut: () => Promise<void> };

const ROLE_RANK: Record<Role, number> = { student: 0, staff: 1, admin: 2 };
const ROLE_LABEL: Record<Role, string> = { student: "Student", staff: "Staff", admin: "Admin" };
const SURFACE_COPY: Record<string, string> = {
  Ticket: "Take a ticket and follow your place in line.",
  Staff: "Call the next ticket and record completed service.",
  Admin: "Manage the queue, the cafeteria profile, and who has access.",
};
const SessionContext = createContext<SessionContextValue | null>(null);

export function useSession(): SessionContextValue | null {
  return useContext(SessionContext);
}

function signInMessage(): string {
  const reason = new URLSearchParams(window.location.search).get("signin");
  if (reason === "cancelled") return "Google sign-in was cancelled. Please try again.";
  if (reason === "failed") return "Google sign-in could not be completed. Please try again.";
  if (reason === "expired") return "The sign-in attempt expired. Please try again.";
  return "";
}

function clearSignInParam() {
  const url = new URL(window.location.href);
  if (!url.searchParams.has("signin")) return;
  url.searchParams.delete("signin");
  window.history.replaceState({}, "", url);
}

function GoogleIcon() {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
      <path fill="#4285F4" d="M23.5 12.27c0-.85-.08-1.66-.22-2.45H12v4.64h6.46a5.53 5.53 0 0 1-2.4 3.63v3h3.88c2.27-2.09 3.56-5.17 3.56-8.82Z" />
      <path fill="#34A853" d="M12 24c3.24 0 5.96-1.07 7.94-2.91l-3.88-3c-1.08.72-2.45 1.15-4.06 1.15-3.13 0-5.78-2.11-6.72-4.95H1.27v3.1A12 12 0 0 0 12 24Z" />
      <path fill="#FBBC05" d="M5.28 14.29a7.2 7.2 0 0 1 0-4.58v-3.1H1.27a12 12 0 0 0 0 10.78l4.01-3.1Z" />
      <path fill="#EA4335" d="M12 4.76c1.76 0 3.34.6 4.59 1.79l3.44-3.44A11.98 11.98 0 0 0 1.27 6.61l4.01 3.1C6.22 6.87 8.87 4.76 12 4.76Z" />
    </svg>
  );
}

/** Two-column account page: the form on the left and a picture island on the right. */
function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <main className={styles.page}>
      <div className={styles.card}>
        <section className={styles.formPanel} aria-label="Account access">
          <header className={styles.header}>
            <span className={styles.brand}>
              <Coffee size={28} weight="bold" className={styles.brandIcon} aria-hidden="true" />
              <span>QueueBrew</span>
            </span>
          </header>
          <div className={styles.formContent}>{children}</div>
          <p className={styles.legal}>Use the Google account registered with your cafeteria.</p>
        </section>
        <div className={styles.art} aria-hidden="true">
          <div className={styles.artIsland}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img className={styles.photo} src="/auth/sign-in.webp" alt="" />
          </div>
        </div>
      </div>
    </main>
  );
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
        // 429 means the API asked to slow down; keep waiting for the code to be confirmed.
        if (response.status !== 202 && response.status !== 429) {
          setMessage((await response.text()).trim() || "Sign-in could not be completed.");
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
      setMessage(error instanceof Error && error.message ? error.message : "Google sign-in is unavailable. Please try again later.");
    } finally {
      setBusy(false);
    }
  }

  if (!login) {
    return (
      <>
        <button type="button" className={styles.google} disabled={busy} onClick={() => void start()}>
          <GoogleIcon /> {busy ? "Please wait..." : "Continue with Google"}
        </button>
        {message && <p className={styles.error} role="alert">{message}</p>}
      </>
    );
  }
  return (
    <div className={styles.device} aria-live="polite">
      <p>Open Google on this phone, choose your account, and enter this code:</p>
      <strong className={styles.code}>{login.userCode}</strong>
      <a className={styles.submit} href={login.verificationUrl} target="_blank" rel="noreferrer">
        Open google.com/device <ExternalLink size={16} aria-hidden="true" />
      </a>
      <div className={styles.deviceActions}>
        <button type="button" className={styles.linkButton} onClick={() => void navigator.clipboard?.writeText(login.userCode)}>Copy code</button>
        <button type="button" className={styles.linkButton} onClick={() => setLogin(null)}>Cancel</button>
      </div>
      <p className={styles.hint}>You will be signed in here automatically after you approve.</p>
    </div>
  );
}

function SignInScreen({ surface, state, refresh }: { surface: string; state: SessionState; refresh: () => Promise<void> }) {
  const [message] = useState(signInMessage);
  const [origin, setOrigin] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    setOrigin(window.location.origin);
    clearSignInParam();
    heading.current?.focus({ preventScroll: true });
  }, []);
  const redirectAllowed = state.providers.google && state.redirectOrigins.includes(origin);
  const next = typeof window === "undefined" ? "/" : window.location.pathname + window.location.search;

  return (
    <AuthLayout>
      <div className={styles.intro}>
        <h1 ref={heading} tabIndex={-1}>Sign in to QueueBrew</h1>
        <p>{SURFACE_COPY[surface] ?? "Welcome back."}</p>
      </div>
      {message && <p className={styles.error} role="alert">{message}</p>}
      {redirectAllowed ? (
        <a className={styles.google}
          href={`/api/auth/google/login?origin=${encodeURIComponent(origin)}&next=${encodeURIComponent(next)}`}>
          <GoogleIcon /> Continue with Google
        </a>
      ) : state.providers.googleDevice ? (
        <DeviceSignIn onSignedIn={refresh} />
      ) : (
        <p className={styles.message} role="status">
          {state.providers.google
            ? "Google sign-in is not available at this address. Open QueueBrew from its registered address."
            : "Google sign-in is not configured on this server yet."}
        </p>
      )}
    </AuthLayout>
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
      <AuthLayout>
        <p className={styles.hint} role="status">{failed ? "QueueBrew is unavailable. Retrying..." : "Loading..."}</p>
      </AuthLayout>
    );
  }
  if (!state.user) return <SignInScreen surface={surface} state={state} refresh={refresh} />;
  const value: SessionContextValue = { ...state, refresh, signOut };
  if (ROLE_RANK[state.user.role] < ROLE_RANK[role]) {
    return (
      <SessionContext.Provider value={value}>
        <AuthLayout>
          <div className={styles.intro}>
            <h1>No access</h1>
            <p>{state.user.email} is signed in as {ROLE_LABEL[state.user.role].toLowerCase()}. This page needs {ROLE_LABEL[role].toLowerCase()} access. Ask an admin to change your role.</p>
          </div>
          <button type="button" className={styles.submit} onClick={() => void signOut()}>
            Sign in with another account <ArrowRight size={16} aria-hidden="true" />
          </button>
        </AuthLayout>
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
