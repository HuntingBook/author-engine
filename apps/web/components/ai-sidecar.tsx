'use client';

import { useState } from 'react';

type AssistAction =
    | 'rewrite'
    | 'expand'
    | 'explain'
    | 'summarize'
    | 'improve_clarity'
    | 'add_example';

type AiSidecarProps = {
    selectedText: string;
    lectureId: string;
    onResult: (result: string) => void;
};

const actions: { value: AssistAction; label: string; icon: string }[] = [
    { value: 'rewrite', label: '重写', icon: '🔄' },
    { value: 'expand', label: '扩展', icon: '📝' },
    { value: 'explain', label: '解释', icon: '💡' },
    { value: 'summarize', label: '总结', icon: '📋' },
    { value: 'improve_clarity', label: '提升清晰度', icon: '✨' },
    { value: 'add_example', label: '添加示例', icon: '📎' }
];

export function AiSidecar({ selectedText, lectureId, onResult }: AiSidecarProps) {
    const [loading, setLoading] = useState(false);
    const [activeAction, setActiveAction] = useState<AssistAction | null>(null);

    const handleAction = async (action: AssistAction) => {
        if (loading) return;
        setLoading(true);
        setActiveAction(action);

        try {
            const res = await fetch(`/api/lectures/${lectureId}/assist`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    action,
                    selectedText,
                    context: ''
                })
            });

            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                const message = data.error || data.detail || 'AI 协作请求失败';
                throw new Error(message);
            }

            onResult(data.result || data.content || '');
        } catch (error) {
            const message = error instanceof Error ? error.message : 'AI 协作请求失败';
            onResult(`（AI 协作失败）${message}`);
        } finally {
            setLoading(false);
            setActiveAction(null);
        }
    };

    if (!selectedText) return null;

    return (
        <div
            style={{
                border: '1px solid var(--line)',
                borderRadius: 'var(--radius-md)',
                background: 'var(--panel)',
                padding: 14,
                boxShadow: 'var(--shadow-lg)',
                animation: 'sweepIn 0.2s var(--ease-smooth)'
            }}
        >
            <p
                style={{
                    margin: '0 0 8px',
                    fontSize: 11,
                    fontWeight: 600,
                    textTransform: 'uppercase',
                    letterSpacing: '0.08em',
                    color: 'var(--accent)'
                }}
            >
                AI 协作助手
            </p>
            <p
                style={{
                    margin: '0 0 10px',
                    fontSize: 12,
                    color: 'var(--muted)',
                    maxHeight: 60,
                    overflow: 'hidden',
                    textOverflow: 'ellipsis'
                }}
            >
                选中文本: &ldquo;{selectedText.slice(0, 80)}
                {selectedText.length > 80 ? '…' : ''}&rdquo;
            </p>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                {actions.map((a) => (
                    <button
                        key={a.value}
                        onClick={() => handleAction(a.value)}
                        disabled={loading}
                        type="button"
                        style={{
                            padding: '5px 10px',
                            border: '1px solid var(--line)',
                            borderRadius: 'var(--radius-sm)',
                            background:
                                activeAction === a.value
                                    ? 'var(--status-running-bg)'
                                    : 'var(--panel-2)',
                            color: 'var(--ink)',
                            fontSize: 12,
                            cursor: loading ? 'wait' : 'pointer',
                            display: 'flex',
                            alignItems: 'center',
                            gap: 4,
                            opacity: loading && activeAction !== a.value ? 0.5 : 1,
                            transition: 'all 0.15s'
                        }}
                    >
                        <span>{a.icon}</span>
                        {a.label}
                        {activeAction === a.value && loading && (
                            <span style={{ marginLeft: 4, animation: 'breathe 1s infinite' }}>
                                ⏳
                            </span>
                        )}
                    </button>
                ))}
            </div>
        </div>
    );
}
