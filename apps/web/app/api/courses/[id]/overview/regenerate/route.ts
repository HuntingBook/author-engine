import { proxyPost } from '@/lib/server/orchestrator-proxy';

export async function POST(
  _request: Request,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params;
  return proxyPost(`/api/courses/${id}/overview/regenerate`);
}

