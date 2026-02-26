import { proxyGet } from '@/lib/server/orchestrator-proxy';

export async function GET(
  _request: Request,
  context: { params: Promise<{ id: string }> }
) {
  const { id } = await context.params;
  return proxyGet(`/api/lectures/${id}`);
}
