import { NextResponse } from 'next/server';
import { cookies, headers } from 'next/headers';

function unauthenticatedResponse() {
    return NextResponse.json(
        {
            authenticated: false,
            tenantId: null,
            tenantName: null,
            role: null,
            userId: null,
            displayName: null,
            email: null,
            permissions: {},
            expiresAt: null
        },
        { status: 401 }
    );
}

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
    } else {
        return unauthenticatedResponse();
    }

    try {
        const res = await fetch(`${ORCHESTRATOR}/api/auth/session`, {
            method: 'GET',
            headers: forwardHeaders,
            cache: 'no-store'
        });
        if (!res.ok) {
            return unauthenticatedResponse();
        }
        const payload = await res.json().catch(() => ({}));
        return NextResponse.json(payload);
    } catch {
        return unauthenticatedResponse();
    }
}
