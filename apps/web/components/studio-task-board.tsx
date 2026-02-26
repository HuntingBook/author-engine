'use client';

import { useQuery } from '@tanstack/react-query';
import { useEffect, useMemo, useState } from 'react';
import { StatusChip } from '@/components/status-chip';
import { localizeSystemMessage, runTypeLabel } from '@/lib/labels';

type TaskItem = {
    id: string;
    type: string;
    status: string;
    title: string;
    message?: string;
    updatedAt: string;
};

async function fetchTasks(): Promise<TaskItem[]> {
    try {
        const res = await fetch('/api/jobs');
        if (!res.ok) throw new Error('failed');
        const data = await res.json();
        return (data.jobs || []).map((j: Record<string, unknown>) => ({
            id: j.id,
            type: j.type || 'GENERATE_LECTURE',
            status: j.status || 'RUNNING',
            title: localizeSystemMessage(String(j.message || j.type || '任务')),
            message: j.message ? localizeSystemMessage(String(j.message)) : undefined,
            updatedAt: j.updatedAt ? String(j.updatedAt) : new Date().toISOString()
        }));
    } catch {
        return [];
    }
}

function statusDotClass(status: string): string {
    const s = status.toLowerCase();
    if (s === 'running') return 'running';
    if (s === 'passed') return 'passed';
    if (s === 'failed') return 'failed';
    if (s === 'queued') return 'queued';
    return '';
}

export function StudioTaskBoard() {
    const PAGE_SIZE = 10;
    const [currentPage, setCurrentPage] = useState(1);

    const { data: tasks = [] } = useQuery({
        queryKey: ['studio', 'tasks'],
        queryFn: fetchTasks,
        refetchInterval: 8_000
    });

    const totalPages = Math.max(1, Math.ceil(tasks.length / PAGE_SIZE));
    useEffect(() => {
        if (currentPage > totalPages) {
            setCurrentPage(totalPages);
        }
    }, [currentPage, totalPages]);
    const safePage = Math.min(currentPage, totalPages);

    const pagedTasks = useMemo(() => {
        const start = (safePage - 1) * PAGE_SIZE;
        return tasks.slice(start, start + PAGE_SIZE);
    }, [tasks, safePage]);

    const pageStart = tasks.length === 0 ? 0 : (safePage - 1) * PAGE_SIZE + 1;
    const pageEnd = Math.min(safePage * PAGE_SIZE, tasks.length);

    return (
        <div>
            <div className="jobs-table-wrap studio-jobs-table-wrap">
                <table className="jobs-table studio-jobs-table">
                    <thead>
                        <tr>
                            <th className="status-col">状态</th>
                            <th className="message-col">任务摘要</th>
                            <th className="type-col">任务类型</th>
                            <th className="updated-col">更新时间</th>
                        </tr>
                    </thead>
                    <tbody>
                        {pagedTasks.map((task) => (
                            <tr key={task.id}>
                                <td className="status-col">
                                    <span className="run-status-cell">
                                        <span
                                            className={`task-status-dot ${statusDotClass(task.status)}`}
                                            style={{ marginRight: 0 }}
                                        />
                                        <StatusChip status={task.status} />
                                    </span>
                                </td>
                                <td className="message-col">
                                    {task.message || task.title}
                                </td>
                                <td className="type-col">{runTypeLabel(task.type)}</td>
                                <td className="updated-col">
                                    {new Date(task.updatedAt).toLocaleString('zh-CN')}
                                </td>
                            </tr>
                        ))}
                        {tasks.length === 0 ? (
                            <tr>
                                <td colSpan={4} style={{ textAlign: 'center', padding: 40, color: 'var(--muted)' }}>
                                    暂无任务记录
                                </td>
                            </tr>
                        ) : null}
                    </tbody>
                </table>
            </div>

            <div className="jobs-pagination" style={{ marginTop: 12 }}>
                <p className="muted jobs-pagination-meta">
                    显示 {pageStart}-{pageEnd} / 共 {tasks.length} 条
                </p>
                <div className="inline-actions">
                    <button
                        className="ghost-btn"
                        type="button"
                        onClick={() => setCurrentPage((page) => Math.max(1, page - 1))}
                        disabled={safePage <= 1}
                    >
                        上一页
                    </button>
                    <span className="pagination-index">
                        第 {safePage} / {totalPages} 页
                    </span>
                    <button
                        className="ghost-btn"
                        type="button"
                        onClick={() => setCurrentPage((page) => Math.min(totalPages, page + 1))}
                        disabled={safePage >= totalPages}
                    >
                        下一页
                    </button>
                </div>
            </div>
        </div>
    );
}
