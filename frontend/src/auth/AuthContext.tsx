import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  ApiError,
  bootstrapAdmin,
  loginUser,
  logoutUser,
} from "../services/apiClient";
import {
  clearInMemoryAuthToken,
  registerUnauthorizedHandler,
  setInMemoryAuthToken,
} from "../services/authTokenStore";
import type { TokenResponse, UserResponse } from "../types/auth";

export interface AuthContextValue {
  isProviderMounted: boolean;
  user: UserResponse | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  sessionNotice: string | null;
  canMutate: boolean;
  canSimulateWorkload: boolean;
  isAdmin: boolean;
  isViewer: boolean;
  login: (username: string, password: string) => Promise<UserResponse>;
  bootstrapAndLogin: (username: string, password: string) => Promise<UserResponse>;
  logout: () => Promise<void>;
  clearNotice: () => void;
}

// Standalone unit-test fallback when isolated sub-views render without <AuthProvider>.
const UNWRAPPED_CONTEXT_DEFAULT: AuthContextValue = {
  isProviderMounted: false,
  user: null,
  isAuthenticated: false,
  isLoading: false,
  sessionNotice: null,
  canMutate: true,
  canSimulateWorkload: true,
  isAdmin: false,
  isViewer: false,
  login: async () => {
    throw new Error("AuthProvider is not mounted.");
  },
  bootstrapAndLogin: async () => {
    throw new Error("AuthProvider is not mounted.");
  },
  logout: async () => {},
  clearNotice: () => {},
};

const AuthContext = createContext<AuthContextValue>(UNWRAPPED_CONTEXT_DEFAULT);

export function AuthProvider({
  children,
  initialTokenResponse = null,
}: {
  children: ReactNode;
  initialTokenResponse?: TokenResponse | null;
}) {
  const [user, setUser] = useState<UserResponse | null>(() => {
    if (initialTokenResponse) {
      setInMemoryAuthToken(initialTokenResponse.access_token, initialTokenResponse.expires_at);
      return initialTokenResponse.user;
    }
    clearInMemoryAuthToken();
    return null;
  });
  const [isLoading, setIsLoading] = useState(false);
  const [sessionNotice, setSessionNotice] = useState<string | null>(null);
  const expiryTimerRef = useRef<number | null>(null);

  const clearExpiryTimer = useCallback(() => {
    if (expiryTimerRef.current !== null) {
      window.clearTimeout(expiryTimerRef.current);
      expiryTimerRef.current = null;
    }
  }, []);

  const expireSessionLocally = useCallback(
    (reason: string) => {
      clearExpiryTimer();
      clearInMemoryAuthToken();
      setUser(null);
      setSessionNotice(reason);
    },
    [clearExpiryTimer],
  );

  useEffect(() => {
    registerUnauthorizedHandler((reason) => {
      expireSessionLocally(reason);
    });
    return () => {
      registerUnauthorizedHandler(null);
      clearExpiryTimer();
    };
  }, [clearExpiryTimer, expireSessionLocally]);

  const applyTokenSession = useCallback(
    (tokenResp: TokenResponse) => {
      clearExpiryTimer();
      setInMemoryAuthToken(tokenResp.access_token, tokenResp.expires_at);
      setUser(tokenResp.user);
      setSessionNotice(null);

      const expMs = Date.parse(tokenResp.expires_at);
      const remainingMs = Number.isFinite(expMs)
        ? expMs - Date.now()
        : tokenResp.expires_in * 1000;
      if (remainingMs > 0) {
        // Bound timeout to 24h so setTimeout never overflows 32-bit timer limit.
        const boundedDelay = Math.min(remainingMs, 86_400_000);
        expiryTimerRef.current = window.setTimeout(() => {
          expireSessionLocally("Your access token expired. Please sign in again.");
        }, boundedDelay);
      }
    },
    [clearExpiryTimer, expireSessionLocally],
  );

  const login = useCallback(
    async (username: string, password: string): Promise<UserResponse> => {
      setIsLoading(true);
      try {
        const res = await loginUser({ username, password });
        applyTokenSession(res);
        return res.user;
      } finally {
        setIsLoading(false);
      }
    },
    [applyTokenSession],
  );

  const bootstrapAndLogin = useCallback(
    async (username: string, password: string): Promise<UserResponse> => {
      setIsLoading(true);
      try {
        await bootstrapAdmin({ username, password });
        const res = await loginUser({ username, password });
        applyTokenSession(res);
        return res.user;
      } finally {
        setIsLoading(false);
      }
    },
    [applyTokenSession],
  );

  const logout = useCallback(async (): Promise<void> => {
    setIsLoading(true);
    try {
      await logoutUser().catch((err) => {
        // Clear client auth state even if backend token already expired.
        if (!(err instanceof ApiError && err.status === 401)) {
          // Ignore network errors during logout cleanup.
        }
      });
    } finally {
      clearExpiryTimer();
      clearInMemoryAuthToken();
      setUser(null);
      setSessionNotice("Signed out cleanly.");
      setIsLoading(false);
    }
  }, [clearExpiryTimer]);

  const clearNotice = useCallback(() => {
    setSessionNotice(null);
  }, []);

  const value = useMemo<AuthContextValue>(() => {
    const role = user?.role ?? null;
    return {
      isProviderMounted: true,
      user,
      isAuthenticated: user !== null,
      isLoading,
      sessionNotice,
      canMutate: role === "operator" || role === "admin",
      canSimulateWorkload: role === "admin",
      isAdmin: role === "admin",
      isViewer: role === "viewer",
      login,
      bootstrapAndLogin,
      logout,
      clearNotice,
    };
  }, [bootstrapAndLogin, clearNotice, isLoading, login, logout, sessionNotice, user]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  return useContext(AuthContext);
}
