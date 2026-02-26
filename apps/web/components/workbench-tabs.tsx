'use client';

import { useCallback, useEffect, useState } from 'react';

type Tab = {
    id: string;
    label: string;
    href: string;
    pinned?: boolean;
};

const STORAGE_KEY = 'studio_workbench_tabs';

function loadTabs(): Tab[] {
    if (typeof window === 'undefined') return [];
    try {
        const saved = localStorage.getItem(STORAGE_KEY);
        return saved ? JSON.parse(saved) : [];
    } catch {
        return [];
    }
}

function saveTabs(tabs: Tab[]) {
    try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(tabs));
    } catch {
        // silent fail
    }
}

export function WorkbenchTabs() {
    const [tabs, setTabs] = useState<Tab[]>([]);

    useEffect(() => {
        setTabs(loadTabs());
    }, []);

    const closeTab = useCallback(
        (id: string) => {
            const newTabs = tabs.filter((t) => t.id !== id);
            setTabs(newTabs);
            saveTabs(newTabs);
        },
        [tabs]
    );

    const togglePin = useCallback(
        (id: string) => {
            const newTabs = tabs.map((t) =>
                t.id === id ? { ...t, pinned: !t.pinned } : t
            );
            setTabs(newTabs);
            saveTabs(newTabs);
        },
        [tabs]
    );

    if (tabs.length === 0) return null;

    return (
        <div
            style={{
                display: 'flex',
                gap: 2,
                padding: '0 24px',
                borderBottom: '1px solid var(--line)',
                background: 'var(--panel-2)',
                overflowX: 'auto',
                scrollbarWidth: 'none'
            }}
        >
            {tabs.map((tab) => (
                <div
                    key={tab.id}
                    style={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: 6,
                        padding: '6px 12px',
                        fontSize: 12,
                        color: 'var(--muted)',
                        borderBottom: '2px solid transparent',
                        cursor: 'pointer',
                        whiteSpace: 'nowrap',
                        transition: 'all 0.15s'
                    }}
                >
                    {tab.pinned && (
                        <span style={{ fontSize: 10, color: 'var(--accent)' }}>📌</span>
                    )}
                    <a
                        href={tab.href}
                        style={{ color: 'inherit', textDecoration: 'none' }}
                    >
                        {tab.label}
                    </a>
                    <button
                        onClick={(e) => {
                            e.stopPropagation();
                            togglePin(tab.id);
                        }}
                        type="button"
                        title={tab.pinned ? '取消固定' : '固定'}
                        style={{
                            background: 'none',
                            border: 'none',
                            cursor: 'pointer',
                            fontSize: 10,
                            color: 'var(--muted)',
                            padding: '0 2px'
                        }}
                    >
                        {tab.pinned ? '◉' : '○'}
                    </button>
                    {!tab.pinned && (
                        <button
                            onClick={(e) => {
                                e.stopPropagation();
                                closeTab(tab.id);
                            }}
                            type="button"
                            style={{
                                background: 'none',
                                border: 'none',
                                cursor: 'pointer',
                                fontSize: 12,
                                color: 'var(--muted)',
                                padding: '0 2px'
                            }}
                        >
                            ×
                        </button>
                    )}
                </div>
            ))}
        </div>
    );
}

/** Programmatic helper to add a tab from outside the component */
export function addWorkbenchTab(tab: Omit<Tab, 'id'>) {
    const tabs = loadTabs();
    if (tabs.some((t) => t.href === tab.href)) return;
    const updated = [...tabs, { ...tab, id: `tab-${Date.now()}` }];
    saveTabs(updated);
}

export { loadTabs, saveTabs };
