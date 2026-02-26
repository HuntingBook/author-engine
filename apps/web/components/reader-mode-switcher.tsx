'use client';

type ReaderMode = 'read' | 'edit' | 'ai';

type ReaderModeSwitcherProps = {
    mode: ReaderMode;
    onChange: (mode: ReaderMode) => void;
};

const modes: { value: ReaderMode; label: string; icon: string }[] = [
    { value: 'read', label: '阅读', icon: '📖' },
    { value: 'edit', label: '编辑', icon: '✏️' },
    { value: 'ai', label: 'AI 协作', icon: '🤖' }
];

export function ReaderModeSwitcher({ mode, onChange }: ReaderModeSwitcherProps) {
    return (
        <div
            style={{
                display: 'inline-flex',
                border: '1px solid var(--line)',
                borderRadius: 'var(--radius-sm)',
                overflow: 'hidden',
                background: 'var(--panel-2)'
            }}
        >
            {modes.map((m) => (
                <button
                    key={m.value}
                    onClick={() => onChange(m.value)}
                    type="button"
                    style={{
                        padding: '6px 12px',
                        border: 'none',
                        background: mode === m.value ? 'var(--accent)' : 'transparent',
                        color: mode === m.value ? 'white' : 'var(--muted)',
                        fontSize: 13,
                        fontWeight: mode === m.value ? 600 : 400,
                        cursor: 'pointer',
                        display: 'flex',
                        alignItems: 'center',
                        gap: 4,
                        transition: 'all 0.15s var(--ease-smooth)'
                    }}
                >
                    <span style={{ fontSize: 14 }}>{m.icon}</span>
                    {m.label}
                </button>
            ))}
        </div>
    );
}
