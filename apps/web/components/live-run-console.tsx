'use client';

import { useSystemStream, SystemEvent } from '@/lib/use-system-stream';
import { localizeSystemMessage, runTypeLabel } from '@/lib/labels';
import { statusLabelWithFallback } from '@/lib/status';

function formatTime(ts: string): string {
    try {
        return new Date(ts).toLocaleTimeString('zh-CN', {
            hour12: false,
            hour: '2-digit',
            minute: '2-digit',
            second: '2-digit'
        });
    } catch {
        return '--:--:--';
    }
}

function levelClass(ev: SystemEvent): string {
    if (ev.type === 'error') return 'error';
    if (ev.type === 'task') {
        const status = String(ev.payload?.status || '').toLowerCase();
        if (status === 'failed') return 'error';
        if (status === 'passed') return 'ok';
        return 'info';
    }
    if (ev.type === 'cost') return 'warn';
    return 'info';
}

function levelTag(ev: SystemEvent): string {
    if (ev.type === 'error') return 'ERR';
    if (ev.type === 'task') return 'TASK';
    if (ev.type === 'cost') return 'COST';
    if (ev.type === 'cache') return 'CACH';
    if (ev.type === 'token') return 'TOK';
    if (ev.type === 'log') return 'LOG';
    return 'SYS';
}

function eventMsg(ev: SystemEvent): string {
    if (ev.payload?.message) return localizeSystemMessage(String(ev.payload.message));
    if (ev.type === 'task') {
        const taskType = runTypeLabel(String(ev.payload?.type || '任务'));
        const localizedStatus = statusLabelWithFallback(String(ev.payload?.status || ''), '未知状态');
        return `${taskType} → ${localizedStatus}`;
    }
    return JSON.stringify(ev.payload).slice(0, 120);
}

export function LiveRunConsole() {
    const { connected, events, clearEvents } = useSystemStream();

    return (
        <div className="live-console">
            <div className="live-console-header">
                <h3>
                    <span className="console-dot" />
                    实时日志
                    {!connected && (
                        <span style={{ color: '#ef4444', fontSize: 11, marginLeft: 6 }}>
                            · 断连
                        </span>
                    )}
                </h3>
                <div className="live-console-actions">
                    <button onClick={clearEvents} type="button">
                        清空
                    </button>
                </div>
            </div>
            <div className="live-console-body">
                {events.map((ev, i) => (
                    <div key={i} className="log-line">
                        <span className="log-time">{formatTime(ev.timestamp)}</span>
                        <span className={`log-level ${levelClass(ev)}`}>
                            {levelTag(ev)}
                        </span>
                        <span className="log-msg">{eventMsg(ev)}</span>
                    </div>
                ))}
                {events.length === 0 && (
                    <div className="log-line">
                        <span className="log-msg" style={{ color: '#505060' }}>
                            等待事件…
                        </span>
                    </div>
                )}
            </div>
        </div>
    );
}
