'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

export type SystemEvent = {
    type: 'task' | 'cost' | 'cache' | 'error' | 'token' | 'log' | 'heartbeat';
    payload: Record<string, unknown>;
    timestamp: string;
};

const SSE_URL =
    (typeof window !== 'undefined'
        ? window.location.origin
        : 'http://localhost:3000') + '/api/stream/system';

const RECONNECT_DELAY = 3_000;
const MAX_LOG_LINES = 200;

export function useSystemStream() {
    const [connected, setConnected] = useState(false);
    const [events, setEvents] = useState<SystemEvent[]>([]);
    const esRef = useRef<EventSource | null>(null);
    const reconnectTimer = useRef<ReturnType<typeof setTimeout>>(undefined);

    const connect = useCallback(() => {
        if (esRef.current) {
            esRef.current.close();
        }

        try {
            const es = new EventSource(SSE_URL);
            esRef.current = es;

            es.onopen = () => setConnected(true);

            es.onmessage = (ev) => {
                try {
                    const parsed: SystemEvent = JSON.parse(ev.data);
                    if (parsed.type === 'heartbeat') return;
                    setEvents((prev) => {
                        const next = [...prev, parsed];
                        return next.length > MAX_LOG_LINES
                            ? next.slice(-MAX_LOG_LINES)
                            : next;
                    });
                } catch {
                    // skip malformed events
                }
            };

            es.onerror = () => {
                setConnected(false);
                es.close();
                esRef.current = null;
                reconnectTimer.current = setTimeout(connect, RECONNECT_DELAY);
            };
        } catch {
            setConnected(false);
            reconnectTimer.current = setTimeout(connect, RECONNECT_DELAY);
        }
    }, []);

    useEffect(() => {
        connect();
        return () => {
            esRef.current?.close();
            if (reconnectTimer.current) clearTimeout(reconnectTimer.current);
        };
    }, [connect]);

    const clearEvents = useCallback(() => setEvents([]), []);

    return { connected, events, clearEvents };
}
