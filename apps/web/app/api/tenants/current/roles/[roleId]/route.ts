import { proxyDelete, proxyPut } from '@/lib/server/orchestrator-proxy';

export async function PUT(
    request: Request,
    { params }: { params: Promise<{ roleId: string }> }
) {
    const { roleId } = await params;
    const payload = await request.json().catch(() => ({}));
    return proxyPut(`/api/tenants/current/roles/${roleId}`, payload);
}

export async function DELETE(
    _request: Request,
    { params }: { params: Promise<{ roleId: string }> }
) {
    const { roleId } = await params;
    return proxyDelete(`/api/tenants/current/roles/${roleId}`);
}
