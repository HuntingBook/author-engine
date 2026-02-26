import { proxyPost } from '@/lib/server/orchestrator-proxy';

export async function POST() {
  return proxyPost('/api/scan');
}
