import { proxyGet } from '@/lib/server/orchestrator-proxy';

export async function GET() {
  return proxyGet('/api/observability/llm-adaptive');
}
