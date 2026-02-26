import { proxyPost } from '@/lib/server/orchestrator-proxy';

export async function POST(request: Request) {
    const payload = await request.json().catch(() => ({}));
    return proxyPost('/api/auth/admin-reset-password', payload);
}
