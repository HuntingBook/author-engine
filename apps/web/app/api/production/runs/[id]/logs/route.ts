import { proxyGet } from '@/lib/server/orchestrator-proxy';

export async function GET(
  _request: Request,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params;
  return proxyGet(`/api/production/runs/${id}/logs`);
}

