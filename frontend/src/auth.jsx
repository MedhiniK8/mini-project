import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { apiRequest } from "./api.js";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [csrfToken, setCsrfToken] = useState("");
  const [loading, setLoading] = useState(true);
  const bookingResume = useRef(null);

  const restore = useCallback(async () => {
    try {
      const session = await apiRequest("/api/auth/me");
      setUser(session.user);
      setCsrfToken(session.csrf_token);
    } catch (error) {
      if (error.status !== 401) throw error;
      setUser(null);
      setCsrfToken("");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    apiRequest("/api/auth/me")
      .then((session) => {
        if (active) {
          setUser(session.user);
          setCsrfToken(session.csrf_token);
        }
      })
      .catch((error) => {
        if (active && error.status === 401) {
          setUser(null);
          setCsrfToken("");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const login = useCallback(async (email, password) => {
    const session = await apiRequest("/api/auth/login", {
      method: "POST",
      body: { email, password },
    });
    setUser(session.user);
    setCsrfToken(session.csrf_token);
    setLoading(false);
    return session.user;
  }, []);

  const logout = useCallback(async () => {
    await apiRequest("/api/auth/logout", { method: "POST", csrfToken });
    setUser(null);
    setCsrfToken("");
    bookingResume.current = null;
  }, [csrfToken]);

  const expireSession = useCallback((resumeContext = null) => {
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
      login,
      logout,
      restore,
      expireSession,
      consumeBookingResume,
    }),
    [user, csrfToken, loading, login, logout, restore, expireSession, consumeBookingResume],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used within AuthProvider.");
  return context;
}
