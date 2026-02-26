import { proxyPatch } from '@/lib/server/orchestrator-proxy';

export async function PATCH(
    request: Request,
    { params }: { params: Promise<{ memberId: string }> }
) {
    const { memberId } = await params;
    const payload = await request.json().catch(() => ({}));
    return proxyPatch(`/api/tenants/current/members/${memberId}/role`, payload);
}
