'use client';

type DiffChunk = {
    type: 'add' | 'remove' | 'unchanged';
    content: string;
};

type DiffViewerPanelProps = {
    oldContent: string;
    newContent: string;
    onAcceptAll: () => void;
    onReject: () => void;
    onAcceptChunk?: (chunkIndex: number) => void;
};

function computeSimpleDiff(oldText: string, newText: string): DiffChunk[] {
    const oldLines = oldText.split('\n');
    const newLines = newText.split('\n');
    const chunks: DiffChunk[] = [];

    const maxLen = Math.max(oldLines.length, newLines.length);
    for (let i = 0; i < maxLen; i++) {
        const oldLine = oldLines[i];
        const newLine = newLines[i];

        if (oldLine === newLine) {
            if (oldLine !== undefined) {
                chunks.push({ type: 'unchanged', content: oldLine });
            }
        } else {
            if (oldLine !== undefined) {
                chunks.push({ type: 'remove', content: oldLine });
            }
            if (newLine !== undefined) {
                chunks.push({ type: 'add', content: newLine });
            }
        }
    }

    return chunks;
}

export function DiffViewerPanel({
    oldContent,
    newContent,
    onAcceptAll,
    onReject
}: DiffViewerPanelProps) {
    const chunks = computeSimpleDiff(oldContent, newContent);
    const hasChanges = chunks.some((c) => c.type !== 'unchanged');

    return (
        <div
            style={{
                border: '1px solid var(--line)',
                borderRadius: 'var(--radius-md)',
                background: 'var(--panel)',
                overflow: 'hidden'
            }}
        >
            <div
                style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                    padding: '10px 14px',
                    borderBottom: '1px solid var(--line)',
                    background: 'var(--panel-2)'
                }}
            >
                <span
                    style={{
                        fontSize: 12,
                        fontWeight: 600,
                        color: 'var(--accent)',
                        textTransform: 'uppercase',
                        letterSpacing: '0.06em'
                    }}
                >
                    版本对比
                </span>
                <div style={{ display: 'flex', gap: 6 }}>
                    <button
                        onClick={onReject}
                        type="button"
                        className="ghost-btn"
                        style={{ fontSize: 12, padding: '4px 10px' }}
                    >
                        放弃
                    </button>
                    {hasChanges && (
                        <button
                            onClick={onAcceptAll}
                            type="button"
                            className="cta-btn"
                            style={{ fontSize: 12, padding: '4px 10px' }}
                        >
                            全量替换
                        </button>
                    )}
                </div>
            </div>

            <div
                style={{
                    padding: '12px 14px',
                    fontFamily: "'SF Mono', 'Fira Code', 'Consolas', monospace",
                    fontSize: 13,
                    lineHeight: 1.7,
                    maxHeight: 400,
                    overflowY: 'auto'
                }}
            >
                {chunks.map((chunk, i) => (
                    <div
                        key={i}
                        style={{
                            padding: '1px 4px',
                            borderRadius: 2,
                            background:
                                chunk.type === 'add'
                                    ? 'rgba(22, 163, 74, 0.08)'
                                    : chunk.type === 'remove'
                                        ? 'rgba(220, 38, 38, 0.06)'
                                        : 'transparent',
                            color:
                                chunk.type === 'add'
                                    ? '#15803d'
                                    : chunk.type === 'remove'
                                        ? '#dc2626'
                                        : 'var(--ink)',
                            textDecoration:
                                chunk.type === 'remove' ? 'line-through' : 'none',
                            opacity: chunk.type === 'remove' ? 0.6 : 1
                        }}
                    >
                        <span style={{ userSelect: 'none', color: 'var(--muted)', marginRight: 8, fontSize: 11 }}>
                            {chunk.type === 'add' ? '+' : chunk.type === 'remove' ? '-' : ' '}
                        </span>
                        {chunk.content || '\u00A0'}
                    </div>
                ))}
                {!hasChanges && (
                    <p style={{ color: 'var(--muted)', textAlign: 'center', padding: 20 }}>
                        无差异
                    </p>
                )}
            </div>
        </div>
    );
}
