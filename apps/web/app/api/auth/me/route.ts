import { NextResponse } from 'next/server';
import { cookies, headers } from 'next/headers';

export async function GET() {
    const ORCHESTRATOR = process.env.ORCHESTRATOR_BASE_URL || 'http://localhost:8080';
    const cookieStore = await cookies();
    const requestHeaders = await headers();
    const accessToken = cookieStore.get('access_token')?.value;
    const authHeader = requestHeaders.get('authorization');
    const forwardHeaders: Record<string, string> = {};
    if (authHeader) {
        forwardHeaders.Authorization = authHeader;
    } else if (accessToken) {
        forwardHeaders.Authorization = `Bearer ${accessToken}`;
    }

    try {
        const res = await fetch(`${ORCHESTRATOR}/api/auth/session`, {
            method: 'GET',
            headers: forwardHeaders,
            cache: 'no-store'
        });
        if (!res.ok) {
            return NextResponse.json({ authenticated: false }, { status: 401 });
        }
        const payload = await res.json().catch(() => ({}));
        return NextResponse.json(payload);
    } catch {
        return NextResponse.json({ authenticated: false }, { status: 503 });
    }
}
