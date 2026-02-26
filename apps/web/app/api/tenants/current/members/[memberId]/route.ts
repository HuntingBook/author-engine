import { proxyDelete } from '@/lib/server/orchestrator-proxy';

export async function DELETE(
    _request: Request,
    { params }: { params: Promise<{ memberId: string }> }
) {
    const { memberId } = await params;
    return proxyDelete(`/api/tenants/current/members/${memberId}`);
}
