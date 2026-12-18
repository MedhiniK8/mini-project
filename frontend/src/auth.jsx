import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { apiRequest } from "./api.js";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [csrfToken, setCsrfToken] = useState("");
  const [loading, setLoading] = useState(true);
  const [authError, setAuthError] = useState("");
  const bookingResume = useRef(null);
  const sessionRevision = useRef(0);

  const restore = useCallback(async () => {
    const revision = ++sessionRevision.current;
    try {
      const session = await apiRequest("/api/auth/me");
      if (revision !== sessionRevision.current) return;
      setUser(session.user);
      setCsrfToken(session.csrf_token);
      setAuthError("");
    } catch (error) {
      if (revision !== sessionRevision.current) return;
      if (error.status === 401 || error.status === 403) {
        setUser(null);
        setCsrfToken("");
        setAuthError("");
      } else {
        setAuthError("Your session could not be verified. Please retry before booking.");
        throw error;
      }
    } finally {
      if (revision === sessionRevision.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    const revision = sessionRevision.current;
    apiRequest("/api/auth/me")
      .then((session) => {
        if (active && revision === sessionRevision.current) {
          setUser(session.user);
          setCsrfToken(session.csrf_token);
          setAuthError("");
        }
      })
      .catch((error) => {
        if (active && revision === sessionRevision.current) {
          if (error.status === 401 || error.status === 403) {
            setUser(null);
            setCsrfToken("");
            setAuthError("");
          } else {
            setAuthError("Your session could not be verified. Please retry before booking.");
          }
        }
      })
      .finally(() => {
        if (active && revision === sessionRevision.current) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const acceptSession = useCallback((session) => {
    sessionRevision.current += 1;
    setUser(session.user);
    setCsrfToken(session.csrf_token);
    setAuthError("");
    setLoading(false);
  }, []);

  const clearSession = useCallback(() => {
    sessionRevision.current += 1;
    setUser(null);
    setCsrfToken("");
    setAuthError("");
    setLoading(false);
  }, []);

  const login = useCallback(async (email, password) => {
    const session = await apiRequest("/api/auth/login", {
      method: "POST",
      body: { email, password },
    });
    acceptSession(session);
    return session.user;
  }, [acceptSession]);

  const logout = useCallback(async () => {
    await apiRequest("/api/auth/logout", { method: "POST", csrfToken });
    clearSession();
    bookingResume.current = null;
  }, [clearSession, csrfToken]);

  const expireSession = useCallback((resumeContext = null) => {
    sessionRevision.current += 1;
    bookingResume.current = resumeContext;
    setUser(null);
    setCsrfToken("");
    setLoading(false);
  }, []);

  const consumeBookingResume = useCallback(() => {
    const resumeContext = bookingResume.current;
    bookingResume.current = null;
    return resumeContext;
  }, []);

  const value = useMemo(
    () => ({
      user,
      csrfToken,
      loading,
      authError,
      login,
      logout,
      acceptSession,
      clearSession,
      restore,
      expireSession,
      consumeBookingResume,
    }),
    [
      user,
      csrfToken,
      loading,
      authError,
      login,
      logout,
      acceptSession,
      clearSession,
      restore,
      expireSession,
      consumeBookingResume,
    ],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used within AuthProvider.");
  return context;
}
