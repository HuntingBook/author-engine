import { NextResponse } from 'next/server';

export async function POST(request: Request) {
    try {
        const body = await request.json();
        const email = String(body?.email || '').trim();
        const password = String(body?.password || '').trim();
        const displayName = String(body?.displayName || '').trim();
        if (!email || !password || !displayName) {
            return NextResponse.json({ error: '请完整填写邮箱、用户名和密码' }, { status: 400 });
        }

        const ORCHESTRATOR = process.env.ORCHESTRATOR_BASE_URL || 'http://localhost:8080';
        const res = await fetch(`${ORCHESTRATOR}/api/auth/register`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ email, password, displayName, useBearer: true }),
            cache: 'no-store'
        });
        const payload = await res.json().catch(() => ({}));
        if (!res.ok) {
            const detail = payload?.detail || payload?.error || '注册失败';
            return NextResponse.json({ error: detail }, { status: res.status });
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
        return NextResponse.json(
            { error: '认证服务未连接，请先启动 orchestrator（默认 http://localhost:8080）' },
            { status: 503 }
        );
    }
}
