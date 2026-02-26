'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { DagCanvas } from '@/components/dag-canvas';
import Link from 'next/link';
import { useEffect, useMemo, useState } from 'react';
import { StatusChip } from '@/components/status-chip';
import { useToast } from '@/components/toast-provider';
import { localizeSystemMessage, runTypeLabel, stageNodeLabel } from '@/lib/labels';
import { normalizeStatus } from '@/lib/status';

type RunSummary = {
    id: string;
    type: string;
    status: string;
    stage?: string | null;
    message?: string;
    lectureId?: string | null;
    lectureTitle?: string | null;
    sectionId?: string | null;
    sectionTitle?: string | null;
    courseId?: string | null;
    courseName?: string | null;
    tokenIn?: number;
    tokenOut?: number;
    costUsd?: number;
    retryCount?: number;
    createdAt: string;
    startedAt?: string | null;
    finishedAt?: string | null;
    lastActionAt?: string | null;
    updatedAt: string;
};

async function fetchRuns(): Promise<RunSummary[]> {
    try {
        const res = await fetch('/api/production/runs');
        if (!res.ok) throw new Error('failed');
        const data = await res.json();
        return data.runs || [];
    } catch {
        return [];
    }
}

type DagNode = {
    id: string;
    label: string;
    status: string;
};

type DagEdge = {
    source: string;
    target: string;
};

type RunLog = {
    timestamp: string;
    nodeId: string;
    level: string;
    message: string;
    durationSec?: number | null;
};

function statusDotColor(status: string): string {
    switch (normalizeStatus(status)) {
        case 'RUNNING':
            return 'var(--status-running)';
        case 'PASSED':
            return 'var(--status-success)';
        case 'FAILED':
            return 'var(--status-fail)';
        case 'NEEDS_REVIEW':
            return 'var(--status-review)';
        case 'CANCELED':
            return 'var(--status-canceled)';
        case 'READY':
            return 'var(--muted)';
        default:
            return 'var(--status-queued)';
    }
}

function formatDateTime(value?: string | null): string {
    if (!value) return '-';
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return '-';
    return date.toLocaleString('zh-CN');
}

const PAGE_SIZE = 10;

export default function ProductionPage() {
    const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
    const [currentPage, setCurrentPage] = useState(1);
    const queryClient = useQueryClient();
    const { pushToast } = useToast();

    const { data: runs = [] } = useQuery({
        queryKey: ['production', 'runs'],
        queryFn: fetchRuns,
        refetchInterval: 2_000
    });

    const selectedRun = runs.find((run) => run.id === selectedRunId) || null;

    useEffect(() => {
        if (runs.length === 0) {
            if (selectedRunId !== null) {
                setSelectedRunId(null);
            }
            return;
        }
        const hasSelected = selectedRunId && runs.some((run) => run.id === selectedRunId);
        if (!hasSelected) {
            setSelectedRunId(runs[0].id);
        }
    }, [runs, selectedRunId]);

    const { data: runDag } = useQuery({
        queryKey: ['production', 'run', selectedRunId, 'dag'],
        queryFn: async () => {
            const res = await fetch(`/api/production/runs/${selectedRunId}/dag`, { cache: 'no-store' });
            if (!res.ok) throw new Error('dag fetch failed');
            return (await res.json()) as { nodes: DagNode[]; edges: DagEdge[] };
        },
        enabled: !!selectedRunId,
        refetchInterval: 2_000
    });

    const { data: runLogs, isFetching: runLogsFetching } = useQuery({
        queryKey: ['production', 'run', selectedRunId, 'logs'],
        queryFn: async () => {
            const res = await fetch(`/api/production/runs/${selectedRunId}/logs`, { cache: 'no-store' });
            if (!res.ok) throw new Error('logs fetch failed');
            return (await res.json()) as { logs: RunLog[] };
        },
        enabled: !!selectedRunId,
        refetchInterval: 2_000
    });

    const totalPages = Math.max(1, Math.ceil(runs.length / PAGE_SIZE));

    useEffect(() => {
        if (currentPage > totalPages) {
            setCurrentPage(totalPages);
        }
    }, [currentPage, totalPages]);

    const pagedRuns = useMemo(() => {
        const start = (currentPage - 1) * PAGE_SIZE;
        return runs.slice(start, start + PAGE_SIZE);
    }, [runs, currentPage]);

    const pageStart = runs.length === 0 ? 0 : (currentPage - 1) * PAGE_SIZE + 1;
    const pageEnd = Math.min(currentPage * PAGE_SIZE, runs.length);

    const runActionMutation = useMutation({
        mutationFn: async ({ runId, action }: { runId: string; action: 'pause' | 'resume' | 'cancel' | 'remove' }) => {
            const res = await fetch(`/api/production/runs/${runId}/${action}`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' }
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                throw new Error(data.error || data.detail || '操作失败');
            }
            return data as { ok: boolean };
        },
        onSuccess: (_data, variables) => {
            if (variables.action === 'remove' && selectedRunId === variables.runId) {
                setSelectedRunId(null);
            }
            queryClient.invalidateQueries({ queryKey: ['production'] });
            pushToast({
                tone: 'success',
                title: `任务已${variables.action === 'pause' ? '暂停' : variables.action === 'resume' ? '继续' : variables.action === 'cancel' ? '取消' : '移除'}`
            });
        },
        onError: (error) => {
            pushToast({
                tone: 'error',
                title: '任务操作失败',
                description: error instanceof Error ? error.message : '未知错误'
            });
        }
    });

    const dagNodes = (runDag?.nodes || []).map((node, index) => ({
        id: node.id,
        type: 'agentNode' as const,
        data: { label: node.label, status: node.status },
        position: { x: 120 + (index % 3) * 220, y: 40 + Math.floor(index / 3) * 110 }
    }));
    const dagEdges = (runDag?.edges || []).map((edge, index) => ({
        id: `edge-${index}-${edge.source}-${edge.target}`,
        source: edge.source,
        target: edge.target
    }));

    return (
        <>
            <section className="surface" style={{ marginBottom: 20 }}>
                <div className="headline-row">
                    <div>
                        <p className="kicker">生产流水线</p>
                        <h2>DAG 工作流 · 运行监控</h2>
                        <p className="muted" style={{ marginTop: 4, fontSize: 13 }}>
                            多 Agent 协作流水线 · 实时状态追踪
                        </p>
                    </div>
                    <div className="inline-actions">
                        <Link href="/studio" className="ghost-btn">
                            返回工作台
                        </Link>
                        <button className="cta-btn" type="button">
                            编辑工作流
                        </button>
                    </div>
                </div>

                <DagCanvas nodes={dagNodes.length > 0 ? dagNodes : undefined} edges={dagEdges.length > 0 ? dagEdges : undefined} />
            </section>

            <section className="surface">
                <div className="headline-row">
                    <div>
                        <p className="kicker">运行记录</p>
                        <h2>运行记录</h2>
                        <p className="muted" style={{ marginTop: 4, fontSize: 13 }}>
                            共 {runs.length} 条任务 · 每页 {PAGE_SIZE} 条 · 点击详情查看节点日志与成本拆分
                        </p>
                    </div>
                </div>

                <div className="production-records-grid">
                    <div>
                        <div className="jobs-table-wrap">
                            <table className="jobs-table">
                                <thead>
                                    <tr>
                                        <th className="status-col">状态</th>
                                        <th className="message-col">任务</th>
                                        <th className="type-col">类型</th>
                                        <th className="updated-col">更新时间</th>
                                        <th className="action-col">操作</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {pagedRuns.map((run) => (
                                        <tr
                                            key={run.id}
                                            className={run.id === selectedRunId ? 'row-selected' : undefined}
                                            onClick={() => setSelectedRunId(run.id)}
                                            style={{ cursor: 'pointer' }}
                                            aria-selected={run.id === selectedRunId}
                                            tabIndex={0}
                                            onKeyDown={(event) => {
                                                if (event.key === 'Enter' || event.key === ' ') {
                                                    event.preventDefault();
                                                    setSelectedRunId(run.id);
                                                }
                                            }}
                                        >
                                            <td className="status-col">
                                                <span className="run-status-cell">
                                                    <span
                                                        style={{
                                                            display: 'inline-block',
                                                            width: 8,
                                                            height: 8,
                                                            borderRadius: '50%',
                                                            background: statusDotColor(run.status),
                                                            animation:
                                                                normalizeStatus(run.status) === 'RUNNING'
                                                                    ? 'breathe 2s ease-in-out infinite'
                                                                    : undefined
                                                        }}
                                                    />
                                                    <StatusChip status={run.status} />
                                                </span>
                                            </td>
                                            <td className="message-col">{localizeSystemMessage(run.message)}</td>
                                            <td className="type-col">{runTypeLabel(run.type)}</td>
                                            <td className="updated-col">
                                                {new Date(run.updatedAt).toLocaleString('zh-CN')}
                                            </td>
                                            <td className="action-col">
                                                <button
                                                    className="ghost-btn"
                                                    type="button"
                                                    onClick={(event) => {
                                                        event.stopPropagation();
                                                        setSelectedRunId(run.id);
                                                    }}
                                                    aria-pressed={run.id === selectedRunId}
                                                >
                                                    查看详情
                                                </button>
                                            </td>
                                        </tr>
                                    ))}
                                    {runs.length === 0 && (
                                        <tr>
                                            <td colSpan={5} style={{ textAlign: 'center', padding: 40, color: 'var(--muted)' }}>
                                                暂无运行记录
                                            </td>
                                        </tr>
                                    )}
                                </tbody>
                            </table>
                        </div>

                        <div className="jobs-pagination">
                            <p className="muted jobs-pagination-meta">
                                显示 {pageStart}-{pageEnd} / 共 {runs.length} 条
                            </p>
                            <div className="inline-actions">
                                <button
                                    className="ghost-btn"
                                    type="button"
                                    onClick={() => setCurrentPage((page) => Math.max(1, page - 1))}
                                    disabled={currentPage <= 1}
                                >
                                    上一页
                                </button>
                                <span className="pagination-index">
                                    第 {currentPage} / {totalPages} 页
                                </span>
                                <button
                                    className="ghost-btn"
                                    type="button"
                                    onClick={() => setCurrentPage((page) => Math.min(totalPages, page + 1))}
                                    disabled={currentPage >= totalPages}
                                >
                                    下一页
                                </button>
                            </div>
                        </div>
                    </div>

                    <aside className="run-detail-panel">
                        <header>
                            <h3>运行详情</h3>
                            {selectedRun ? <StatusChip status={selectedRun.status} /> : null}
                        </header>
                        {!selectedRun ? (
                            <p className="muted">点击任意“查看详情”加载任务详情。</p>
                        ) : (
                            <>
                                <dl className="run-detail-metrics">
                                    <div>
                                        <dt>课程</dt>
                                        <dd>{selectedRun.courseName || selectedRun.courseId || '-'}</dd>
                                    </div>
                                    <div>
                                        <dt>大章节</dt>
                                        <dd>{selectedRun.sectionTitle || selectedRun.sectionId || '-'}</dd>
                                    </div>
                                    <div>
                                        <dt>小节</dt>
                                        <dd>{selectedRun.lectureTitle || selectedRun.lectureId || '-'}</dd>
                                    </div>
                                    <div>
                                        <dt>任务ID</dt>
                                        <dd>{selectedRun.id}</dd>
                                    </div>
                                    <div>
                                        <dt>创建时间</dt>
                                        <dd>{formatDateTime(selectedRun.createdAt)}</dd>
                                    </div>
                                    <div>
                                        <dt>开始时间</dt>
                                        <dd>{formatDateTime(selectedRun.startedAt)}</dd>
                                    </div>
                                    <div>
                                        <dt>结束时间</dt>
                                        <dd>{formatDateTime(selectedRun.finishedAt)}</dd>
                                    </div>
                                    <div>
                                        <dt>最后操作时间</dt>
                                        <dd>{formatDateTime(selectedRun.lastActionAt)}</dd>
                                    </div>
                                    <div>
                                        <dt>当前阶段</dt>
                                        <dd>{stageNodeLabel(selectedRun.stage)}</dd>
                                    </div>
                                    <div>
                                        <dt>任务类型</dt>
                                        <dd>{runTypeLabel(selectedRun.type)}</dd>
                                    </div>
                                    <div>
                                        <dt>Token</dt>
                                        <dd>{(selectedRun.tokenIn || 0).toLocaleString()} / {(selectedRun.tokenOut || 0).toLocaleString()}</dd>
                                    </div>
                                    <div>
                                        <dt>成本</dt>
                                        <dd>${(selectedRun.costUsd || 0).toFixed(4)}</dd>
                                    </div>
                                </dl>

                                {normalizeStatus(selectedRun.status) === 'QUEUED' ? (
                                    <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 10 }}>
                                        {selectedRun.stage === 'QUEUE_PAUSED' ? (
                                            <button
                                                className="cta-btn"
                                                type="button"
                                                onClick={() => runActionMutation.mutate({ runId: selectedRun.id, action: 'resume' })}
                                                disabled={runActionMutation.isPending}
                                            >
                                                继续
                                            </button>
                                        ) : (
                                            <button
                                                className="ghost-btn"
                                                type="button"
                                                onClick={() => runActionMutation.mutate({ runId: selectedRun.id, action: 'pause' })}
                                                disabled={runActionMutation.isPending}
                                            >
                                                暂停
                                            </button>
                                        )}
                                        <button
                                            className="ghost-btn"
                                            type="button"
                                            onClick={() => runActionMutation.mutate({ runId: selectedRun.id, action: 'cancel' })}
                                            disabled={runActionMutation.isPending}
                                        >
                                            取消
                                        </button>
                                        <button
                                            className="ghost-btn"
                                            type="button"
                                            onClick={() => runActionMutation.mutate({ runId: selectedRun.id, action: 'remove' })}
                                            disabled={runActionMutation.isPending}
                                        >
                                            移除
                                        </button>
                                    </div>
                                ) : null}

                                <div className="run-log-list">
                                    {(runLogs?.logs || []).map((log, index) => (
                                        <div key={`${log.timestamp}-${index}`} className="run-log-item">
                                            <span>{new Date(log.timestamp).toLocaleTimeString('zh-CN')}</span>
                                            <strong>
                                                {stageNodeLabel(log.nodeId)}
                                                {typeof log.durationSec === 'number' ? ` · ${log.durationSec.toFixed(1)}s` : ''}
                                            </strong>
                                            <p>{localizeSystemMessage(log.message)}</p>
                                        </div>
                                    ))}
                                    {runLogsFetching ? <p className="muted">日志加载中...</p> : null}
                                    {!runLogsFetching && (runLogs?.logs || []).length === 0 ? (
                                        <p className="muted">暂无日志记录</p>
                                    ) : null}
                                </div>
                            </>
                        )}
                    </aside>
                </div>
            </section>
        </>
    );
}
