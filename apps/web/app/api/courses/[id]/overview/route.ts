import { NextRequest } from 'next/server';
import { proxyPut } from '@/lib/server/orchestrator-proxy';

export async function PUT(request: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const payload = await request.json();
  const role = request.headers.get('x-user-role') || '';
  return proxyPut(`/api/courses/${id}/overview`, payload, role ? { 'x-user-role': role } : undefined);
}
