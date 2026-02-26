import { proxyPut } from '@/lib/server/orchestrator-proxy';

export async function PUT(request: Request) {
    const payload = await request.json().catch(() => ({}));
    return proxyPut('/api/entitlements/current/course-scopes', payload);
}
