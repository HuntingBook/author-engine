import { NextResponse } from 'next/server';
import { cookies } from 'next/headers';

export async function POST() {
    const ORCHESTRATOR = process.env.ORCHESTRATOR_BASE_URL || 'http://localhost:8080';
    const cookieStore = await cookies();
    const refreshToken = cookieStore.get('refresh_token')?.value;
    if (!refreshToken) {
        return NextResponse.json({ error: '缺少 refresh token' }, { status: 401 });
    }

    try {
        const res = await fetch(`${ORCHESTRATOR}/api/auth/refresh`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ refreshToken, useBearer: true }),
            cache: 'no-store'
        });
        const payload = await res.json().catch(() => ({}));
        if (!res.ok) {
            return NextResponse.json({ error: payload?.detail || payload?.error || '刷新失败' }, { status: res.status });
        }

        const response = NextResponse.json(payload);
        const secure = process.env.NODE_ENV === 'production';
        if (payload?.sessionToken) {
            response.cookies.set('access_token', String(payload.sessionToken), {
                httpOnly: true,
                secure,
                sameSite: 'lax',
                path: '/',
                maxAge: 8 * 60 * 60
            });
        }
        if (payload?.refreshToken) {
            response.cookies.set('refresh_token', String(payload.refreshToken), {
                httpOnly: true,
                secure,
                sameSite: 'lax',
                path: '/api/auth',
                maxAge: 7 * 24 * 60 * 60
            });
        }
        return response;
    } catch {
        return NextResponse.json({ error: '刷新失败' }, { status: 503 });
    }
}
