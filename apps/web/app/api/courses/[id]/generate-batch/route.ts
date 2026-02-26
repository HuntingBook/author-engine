import { proxyPost } from '@/lib/server/orchestrator-proxy';

export async function POST(
  _request: Request,
  context: { params: Promise<{ id: string }> }
) {
  const { id } = await context.params;
  return proxyPost(`/api/courses/${id}/generate-batch`);
}
