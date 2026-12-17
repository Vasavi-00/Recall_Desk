import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api, configureApiAuth } from "../api/client";

const AuthContext = createContext(null);

const TOKEN_KEY = "recalldesk_token";
const USER_KEY = "recalldesk_user";

export function AuthProvider({ children }) {
  const [token, setToken] = useState(() => localStorage.getItem(TOKEN_KEY));
  const [user, setUser] = useState(() => {
    try {
      const raw = localStorage.getItem(USER_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  });

  const logout = useCallback(() => {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
    setToken(null);
    setUser(null);
  }, []);

  useEffect(() => {
    configureApiAuth({
      getToken: () => localStorage.getItem(TOKEN_KEY),
      onUnauthorized: logout,
    });
  }, [logout]);

  const persistAuth = useCallback((authResponse) => {
    if (!authResponse?.access_token || !authResponse?.user) {
      throw new Error("Invalid authentication response from server. Verify backend connectivity.");
    }
    localStorage.setItem(TOKEN_KEY, authResponse.access_token);
    localStorage.setItem(USER_KEY, JSON.stringify(authResponse.user));
    setToken(authResponse.access_token);
    setUser(authResponse.user);
    return authResponse.user;
  }, []);

  const login = useCallback(
    async (email, password) => {
      const res = await api.login({ email, password });
      return persistAuth(res);
    },
    [persistAuth]
  );

  const register = useCallback(
    async (fullName, email, password) => {
      const res = await api.register({ full_name: fullName, email, password });
      return persistAuth(res);
    },
    [persistAuth]
  );

  const updateUserLocal = useCallback((partial) => {
    setUser((prev) => {
      if (!prev) return prev;
      const next = { ...prev, ...partial };
      localStorage.setItem(USER_KEY, JSON.stringify(next));
      return next;
    });
  }, []);

  return (
    <AuthContext.Provider
      value={{
        token,
        user,
        isAuthenticated: Boolean(token && user),
        isAdmin: user?.role === "admin",
        login,
        register,
        logout,
        updateUserLocal,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
