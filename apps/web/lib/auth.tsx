'use client';

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';

export type TenantInfo = {
    tenantId: string;
    tenantName: string;
    role: 'owner' | 'admin' | 'editor' | 'viewer' | string;
    userId: string;
    displayName: string;
    email?: string | null;
    permissions: Record<string, string[]>;
    expiresAt?: string | null;
};

type AuthState = {
    authenticated: boolean;
    user: TenantInfo | null;
    loading: boolean;
};

type AuthContextValue = AuthState & {
    login: (email: string, password: string) => Promise<{ ok: boolean; error?: string }>;
    register: (payload: {
        email: string;
        password: string;
        displayName: string;
    }) => Promise<{ ok: boolean; error?: string }>;
    logout: () => Promise<void>;
    refresh: () => Promise<boolean>;
    switchTenant: (_tenantId: string) => void;
    hasPermission: (resource: string, action: string) => boolean;
};

const AuthContext = createContext<AuthContextValue | null>(null);

function toTenantInfo(payload: unknown): TenantInfo {
    const data = (payload && typeof payload === 'object' ? payload : {}) as Record<string, unknown>;
    return {
        tenantId: String(data.tenantId || ''),
        tenantName: String(data.tenantName || ''),
        role: String(data.role || 'viewer'),
        userId: String(data.userId || ''),
        displayName: String(data.displayName || ''),
        email: (data.email as string | null | undefined) || null,
        permissions: (data.permissions || {}) as Record<string, string[]>,
        expiresAt: (data.expiresAt as string | null | undefined) || null
    };
}

async function fetchSessionWithStatus(): Promise<{ user: TenantInfo | null; unauthorized: boolean }> {
    const res = await fetch('/api/auth/session', { method: 'GET', cache: 'no-store' });
    if (res.status === 401) {
        return { user: null, unauthorized: true };
    }
    if (!res.ok) {
        return { user: null, unauthorized: false };
    }
    const payload = await res.json().catch(() => null);
    if (!payload?.authenticated) {
        return { user: null, unauthorized: false };
    }
    return { user: toTenantInfo(payload), unauthorized: false };
}

async function tryRefreshSession(): Promise<boolean> {
    try {
        const res = await fetch('/api/auth/refresh', { method: 'POST' });
        return res.ok;
    } catch {
        return false;
    }
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
    const [state, setState] = useState<AuthState>({
        authenticated: false,
        user: null,
        loading: true
    });

    const loadSession = useCallback(async () => {
        try {
            const first = await fetchSessionWithStatus();
            if (first.unauthorized) {
                const refreshed = await tryRefreshSession();
                if (refreshed) {
                    const second = await fetchSessionWithStatus();
                    setState({ authenticated: Boolean(second.user), user: second.user, loading: false });
                    return;
                }
                setState({ authenticated: false, user: null, loading: false });
                return;
            }
            const user = first.user;
            setState({ authenticated: Boolean(user), user, loading: false });
        } catch {
            setState({ authenticated: false, user: null, loading: false });
        }
    }, []);

    useEffect(() => {
        void loadSession();
    }, [loadSession]);

    const login = useCallback(async (email: string, password: string) => {
        const res = await fetch('/api/auth/login', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ email, password })
        });
        const payload = await res.json().catch(() => ({}));
        if (!res.ok) {
            return { ok: false as const, error: String(payload?.error || '登录失败') };
        }
        const user = toTenantInfo(payload);
        setState({ authenticated: true, user, loading: false });
        return { ok: true as const };
    }, []);

    const register = useCallback(
        async (payload: { email: string; password: string; displayName: string }) => {
            const res = await fetch('/api/auth/register', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });
            const body = await res.json().catch(() => ({}));
            if (!res.ok) {
                return { ok: false as const, error: String(body?.error || '注册失败') };
            }
            const user = toTenantInfo(body);
            setState({ authenticated: true, user, loading: false });
            return { ok: true as const };
        },
        []
    );

    const logout = useCallback(async () => {
        try {
            await fetch('/api/auth/logout', { method: 'POST' });
        } catch {
            // ignore
        }
        setState({ authenticated: false, user: null, loading: false });
    }, []);

    const refresh = useCallback(async () => {
        try {
            const res = await fetch('/api/auth/refresh', { method: 'POST' });
            if (!res.ok) return false;
            const payload = await res.json().catch(() => null);
            if (!payload) return false;
            setState({ authenticated: true, user: toTenantInfo(payload), loading: false });
            return true;
        } catch {
            return false;
        }
    }, []);

    const hasPermission = useCallback(
        (resource: string, action: string) => {
            const perms = state.user?.permissions || {};
            const actions = perms[resource] || [];
            return actions.includes(action) || actions.includes('*');
        },
        [state.user]
    );

    const switchTenant = useCallback((_tenantId: string) => {
        // Multi-tenant switch endpoint can be wired when UI is ready.
        void _tenantId;
    }, []);

    const value = useMemo<AuthContextValue>(
        () => ({
            ...state,
            login,
            register,
            logout,
            refresh,
            switchTenant,
            hasPermission
        }),
        [state, login, register, logout, refresh, switchTenant, hasPermission]
    );

    return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
    const context = useContext(AuthContext);
    if (!context) {
        throw new Error('useAuth must be used inside AuthProvider');
    }
    return context;
}

export function PermissionGate({
    resource,
    action,
    children,
    fallback
}: {
    resource: string;
    action: string;
    children: React.ReactNode;
    fallback?: React.ReactNode;
}) {
    const { hasPermission } = useAuth();
    if (!hasPermission(resource, action)) return fallback ?? null;
    return <>{children}</>;
}

export function TenantSwitcher() {
    const { user, logout } = useAuth();

    if (!user) return null;

    return (
        <div
            style={{
                display: 'flex',
                alignItems: 'center',
                gap: 8,
                padding: '8px 12px',
                borderTop: '1px solid var(--line)',
                marginTop: 'auto',
                fontSize: 12
            }}
        >
            <div
                style={{
                    width: 28,
                    height: 28,
                    borderRadius: 'var(--radius-full)',
                    background: 'var(--accent)',
                    color: 'white',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    fontSize: 13,
                    fontWeight: 600
                }}
            >
                {user.displayName.charAt(0).toUpperCase()}
            </div>
            <div style={{ flex: 1, minWidth: 0 }}>
                <p style={{ margin: 0, fontWeight: 600, fontSize: 12 }}>
                    {user.displayName}
                </p>
                <p style={{ margin: 0, color: 'var(--muted)', fontSize: 11 }}>
                    {user.tenantName} · {user.role}
                </p>
            </div>
            <button
                onClick={() => {
                    void logout();
                }}
                type="button"
                style={{
                    background: 'none',
                    border: 'none',
                    cursor: 'pointer',
                    fontSize: 14,
                    color: 'var(--muted)',
                    padding: 4
                }}
                title="退出"
            >
                ⏻
            </button>
        </div>
    );
}
