import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { apiRequest } from "./api.js";

const AdminAuthContext = createContext(null);

export function AdminAuthProvider({ children }) {
  const [admin, setAdmin] = useState(null);
  const [csrfToken, setCsrfToken] = useState("");
  const [loading, setLoading] = useState(true);
  const sessionRevision = useRef(0);

  useEffect(() => {
    let active = true;
    const revision = sessionRevision.current;
    apiRequest("/api/admin/me")
      .then((session) => {
        if (active && revision === sessionRevision.current) {
          setAdmin(session.user);
          setCsrfToken(session.csrf_token);
        }
      })
      .catch((error) => {
        if (active && revision === sessionRevision.current) {
          setAdmin(null);
          setCsrfToken("");
          if (error.status !== 401 && error.status !== 403) {
            console.error("Admin session could not be verified.");
          }
        }
      })
      .finally(() => {
        if (active && revision === sessionRevision.current) setLoading(false);
      });
    return () => { active = false; };
  }, []);

  const acceptSession = useCallback((session) => {
    sessionRevision.current += 1;
    setAdmin(session.user);
    setCsrfToken(session.csrf_token);
    setLoading(false);
  }, []);

  const clearSession = useCallback(() => {
    sessionRevision.current += 1;
    setAdmin(null);
    setCsrfToken("");
    setLoading(false);
  }, []);

  const login = useCallback(async (email, password) => {
    const session = await apiRequest("/api/admin/login", {
      method: "POST",
      body: { email, password },
    });
    acceptSession(session);
    return session.user;
  }, [acceptSession]);

  const register = useCallback(async (payload) => {
    return apiRequest("/api/admin/register", {
      method: "POST",
      body: payload,
    });
  }, []);

  const verifyRegistration = useCallback(async (challenge_id, otp) => {
    const session = await apiRequest("/api/admin/register/verify", {
      method: "POST",
      body: { challenge_id, otp },
    });
    acceptSession(session);
    return session.user;
  }, [acceptSession]);

  const resendRegistration = useCallback(async (challenge_id) => {
    return apiRequest("/api/admin/register/resend", {
      method: "POST",
      body: { challenge_id },
    });
  }, []);

  const logout = useCallback(async () => {
    await apiRequest("/api/admin/logout", { method: "POST", csrfToken });
    clearSession();
  }, [clearSession, csrfToken]);

  const value = useMemo(
    () => ({ admin, csrfToken, loading, login, register, verifyRegistration, resendRegistration, logout, acceptSession, clearSession }),
    [admin, csrfToken, loading, login, register, verifyRegistration, resendRegistration, logout, acceptSession, clearSession],
  );
  return <AdminAuthContext.Provider value={value}>{children}</AdminAuthContext.Provider>;
}

export function useAdminAuth() {
  const context = useContext(AdminAuthContext);
  if (!context) throw new Error("useAdminAuth must be used within AdminAuthProvider.");
  return context;
}
