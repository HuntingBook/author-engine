import { proxyGet, proxyPost } from '@/lib/server/orchestrator-proxy';

export async function GET() {
    return proxyGet('/api/tenants/current/roles');
}

export async function POST(request: Request) {
    const payload = await request.json().catch(() => ({}));
    return proxyPost('/api/tenants/current/roles', payload);
}
