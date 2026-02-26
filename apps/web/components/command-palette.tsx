'use client';

import { useCallback, useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';

type CommandItem = {
    id: string;
    label: string;
    icon: string;
    action: () => void;
    keywords?: string;
};

export function CommandPalette() {
    const [open, setOpen] = useState(false);
    const [query, setQuery] = useState('');
    const router = useRouter();

    const commands: CommandItem[] = [
        { id: 'studio', label: '前往工作台', icon: '◈', action: () => router.push('/studio'), keywords: '首页 工作台 dashboard' },
        { id: 'library', label: '前往课程库', icon: '📚', action: () => router.push('/library'), keywords: '课程 library' },
        { id: 'production', label: '前往生产流水线', icon: '⚙', action: () => router.push('/production'), keywords: 'dag 工作流 pipeline' },
        { id: 'observability', label: '前往运营监控', icon: '📊', action: () => router.push('/observability'), keywords: '成本 token 指标' },
        { id: 'settings', label: '前往系统设置', icon: '⚡', action: () => router.push('/settings'), keywords: '配置 模型' },
        { id: 'generate', label: '新建生成任务', icon: '🚀', action: () => router.push('/studio'), keywords: '新建 任务 创建' },
        { id: 'scan', label: '扫描课程目录', icon: '🔍', action: () => fetch('/api/scan', { method: 'POST' }), keywords: '刷新 扫描' }
    ];

    const filtered = commands.filter((c) => {
        if (!query) return true;
        const q = query.toLowerCase();
        return (
            c.label.toLowerCase().includes(q) ||
            c.id.includes(q) ||
            (c.keywords && c.keywords.includes(q))
        );
    });

    const handleKeyDown = useCallback(
        (e: KeyboardEvent) => {
            if ((e.metaKey || e.ctrlKey) && e.key === 'k') {
                e.preventDefault();
                setOpen((prev) => !prev);
                setQuery('');
            }
            if (e.key === 'Escape') {
                setOpen(false);
            }
        },
        []
    );

    useEffect(() => {
        window.addEventListener('keydown', handleKeyDown);
        return () => window.removeEventListener('keydown', handleKeyDown);
    }, [handleKeyDown]);

    const handleSelect = (cmd: CommandItem) => {
        cmd.action();
        setOpen(false);
        setQuery('');
    };

    if (!open) return null;

    return (
        <div
            style={{
                position: 'fixed',
                inset: 0,
                zIndex: 9999,
                display: 'flex',
                alignItems: 'flex-start',
                justifyContent: 'center',
                paddingTop: '20vh',
                background: 'rgba(0,0,0,0.3)',
                backdropFilter: 'blur(4px)',
                animation: 'sweepIn 0.15s var(--ease-smooth)'
            }}
            onClick={() => setOpen(false)}
        >
            <div
                style={{
                    background: 'var(--panel)',
                    border: '1px solid var(--line)',
                    borderRadius: 'var(--radius-lg)',
                    width: '100%',
                    maxWidth: 520,
                    boxShadow: 'var(--shadow-lg)',
                    overflow: 'hidden'
                }}
                onClick={(e) => e.stopPropagation()}
            >
                <div style={{ padding: '12px 16px', borderBottom: '1px solid var(--line)' }}>
                    <input
                        type="text"
                        value={query}
                        onChange={(e) => setQuery(e.target.value)}
                        placeholder="输入命令或搜索…"
                        autoFocus
                        style={{
                            width: '100%',
                            border: 'none',
                            outline: 'none',
                            fontSize: 15,
                            background: 'transparent',
                            color: 'var(--ink)',
                            fontFamily: 'inherit'
                        }}
                    />
                </div>
                <div style={{ maxHeight: 320, overflowY: 'auto', padding: '4px 0' }}>
                    {filtered.map((cmd) => (
                        <button
                            key={cmd.id}
                            onClick={() => handleSelect(cmd)}
                            type="button"
                            style={{
                                width: '100%',
                                display: 'flex',
                                alignItems: 'center',
                                gap: 10,
                                padding: '10px 16px',
                                border: 'none',
                                background: 'transparent',
                                cursor: 'pointer',
                                fontSize: 14,
                                color: 'var(--ink)',
                                textAlign: 'left',
                                transition: 'background 0.1s',
                                fontFamily: 'inherit'
                            }}
                            onMouseOver={(e) => {
                                (e.target as HTMLElement).style.background = 'rgba(0,0,0,0.04)';
                            }}
                            onMouseOut={(e) => {
                                (e.target as HTMLElement).style.background = 'transparent';
                            }}
                        >
                            <span style={{ fontSize: 16, width: 24, textAlign: 'center' }}>
                                {cmd.icon}
                            </span>
                            <span>{cmd.label}</span>
                        </button>
                    ))}
                    {filtered.length === 0 && (
                        <p style={{ padding: '20px 16px', color: 'var(--muted)', textAlign: 'center', fontSize: 13 }}>
                            无匹配命令
                        </p>
                    )}
                </div>
                <div
                    style={{
                        padding: '8px 16px',
                        borderTop: '1px solid var(--line)',
                        fontSize: 11,
                        color: 'var(--muted)',
                        display: 'flex',
                        gap: 16
                    }}
                >
                    <span>⌘K 打开/关闭</span>
                    <span>↑↓ 选择</span>
                    <span>Enter 执行</span>
                    <span>Esc 关闭</span>
                </div>
            </div>
        </div>
    );
}
