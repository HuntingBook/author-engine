import { proxyDownload } from '@/lib/server/orchestrator-proxy';

export async function GET(
  request: Request,
  context: { params: Promise<{ id: string }> }
) {
  const { id } = await context.params;
  const url = new URL(request.url);
  const format = url.searchParams.get('format') === 'md' ? 'md' : 'pdf';
  return proxyDownload(`/api/lectures/${id}/download?format=${format}`);
}
