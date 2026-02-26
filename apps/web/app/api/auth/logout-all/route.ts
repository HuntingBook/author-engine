import { NextResponse } from 'next/server';
import { cookies } from 'next/headers';

export async function POST() {
    const ORCHESTRATOR = process.env.ORCHESTRATOR_BASE_URL || 'http://localhost:8080';
    const cookieStore = await cookies();
    const accessToken = cookieStore.get('access_token')?.value;

    try {
        await fetch(`${ORCHESTRATOR}/api/auth/logout-all`, {
            method: 'POST',
            headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : {},
            cache: 'no-store'
        });
    } catch {
        // Best effort logout.
    }

    const response = NextResponse.json({ ok: true });
    response.cookies.delete({ name: 'access_token', path: '/' });
    response.cookies.delete({ name: 'refresh_token', path: '/api/auth' });
    return response;
}
