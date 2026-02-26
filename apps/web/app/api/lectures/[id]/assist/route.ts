import { proxyPost } from '@/lib/server/orchestrator-proxy';

export async function POST(
  request: Request,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params;
  const payload = await request.json().catch(() => ({}));
  return proxyPost(`/api/lectures/${id}/assist`, payload);
}

