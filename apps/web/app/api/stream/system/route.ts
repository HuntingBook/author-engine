import { cookies, headers } from 'next/headers';

const ORCHESTRATOR_BASE_URL =
    process.env.ORCHESTRATOR_BASE_URL || 'http://localhost:8080';

export async function GET() {
    try {
        const cookieStore = await cookies();
        const requestHeaders = await headers();
        const accessToken = cookieStore.get('access_token')?.value;
        const authHeader = requestHeaders.get('authorization');
        const forwardHeaders: HeadersInit = {};
        if (authHeader) {
            (forwardHeaders as Record<string, string>).Authorization = authHeader;
        } else if (accessToken) {
            (forwardHeaders as Record<string, string>).Authorization = `Bearer ${accessToken}`;
        }

        const upstream = await fetch(
            `${ORCHESTRATOR_BASE_URL}/api/stream/system`,
            { cache: 'no-store', headers: forwardHeaders }
        );

        if (!upstream.ok || !upstream.body) {
            throw new Error('upstream not available');
        }

        // Stream through the SSE from orchestrator
        return new Response(upstream.body, {
            headers: {
                'Content-Type': 'text/event-stream',
                'Cache-Control': 'no-cache, no-transform',
                Connection: 'keep-alive'
            }
        });
    } catch {
        // When orchestrator isn't running, provide a mock heartbeat SSE
        const encoder = new TextEncoder();
        const stream = new ReadableStream({
            start(controller) {
                // Send an initial heartbeat
                const heartbeat = JSON.stringify({
                    type: 'heartbeat',
                    payload: {},
                    timestamp: new Date().toISOString()
                });
                controller.enqueue(encoder.encode(`data: ${heartbeat}\n\n`));

                // Send mock events periodically
                const interval = setInterval(() => {
                    const mockEvent = JSON.stringify({
                        type: 'heartbeat',
                        payload: {},
                        timestamp: new Date().toISOString()
                    });
                    try {
                        controller.enqueue(encoder.encode(`data: ${mockEvent}\n\n`));
                    } catch {
                        clearInterval(interval);
                    }
                }, 15_000);

                // Auto-close after 5 minutes
                setTimeout(() => {
                    clearInterval(interval);
                    try {
                        controller.close();
                    } catch {
                        // already closed
                    }
                }, 300_000);
            }
        });

        return new Response(stream, {
            headers: {
                'Content-Type': 'text/event-stream',
                'Cache-Control': 'no-cache, no-transform',
                Connection: 'keep-alive'
            }
        });
    }
}
