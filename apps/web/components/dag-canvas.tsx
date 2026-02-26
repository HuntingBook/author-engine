'use client';

import { useCallback, useMemo } from 'react';
import {
    ReactFlow,
    Background,
    Controls,
    MiniMap,
    Node,
    Edge,
    Position,
    Handle,
    NodeProps
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { normalizeStatus, statusLabel } from '@/lib/status';

/* ── Types ── */

export type DagNodeData = {
    label: string;
    status: string;
    durationMs?: number;
    tokenIn?: number;
    tokenOut?: number;
    costUsd?: number;
    failCount?: number;
    lastError?: string;
};

type DagNode = Node<DagNodeData>;

/* ── Status → Color mapping ── */

function statusColor(status: string): string {
    switch (status.toUpperCase()) {
        case 'RUNNING':
            return 'var(--status-running)';
        case 'PASSED':
            return 'var(--status-success)';
        case 'FAILED':
            return 'var(--status-fail)';
        case 'NEEDS_REVIEW':
            return 'var(--status-review)';
        case 'QUEUED':
            return 'var(--status-queued)';
        case 'CANCELED':
            return 'var(--status-canceled)';
        default:
            return 'var(--muted)';
    }
}

function statusBg(status: string): string {
    switch (status.toUpperCase()) {
        case 'RUNNING':
            return 'var(--status-running-bg)';
        case 'PASSED':
            return 'var(--status-success-bg)';
        case 'FAILED':
            return 'var(--status-fail-bg)';
        case 'NEEDS_REVIEW':
            return 'var(--status-review-bg)';
        case 'QUEUED':
            return 'var(--status-queued-bg)';
        case 'CANCELED':
            return 'var(--status-canceled-bg)';
        default:
            return 'rgba(107,114,128,0.08)';
    }
}

function minimapColor(status: string): string {
    switch (status.toUpperCase()) {
        case 'RUNNING':
            return '#0e7d73';
        case 'PASSED':
            return '#16a34a';
        case 'FAILED':
            return '#dc2626';
        case 'NEEDS_REVIEW':
            return '#ea580c';
        case 'QUEUED':
            return '#eab308';
        case 'CANCELED':
            return '#6b7280';
        default:
            return '#9ca3af';
    }
}

/* ── Custom Node ── */

function AgentNode({ data }: NodeProps<DagNode>) {
    const nodeData = data as unknown as DagNodeData;
    const status = normalizeStatus(nodeData.status || 'QUEUED');
    const isRunning = status === 'RUNNING';
    const isFailed = status === 'FAILED';

    return (
        <div
            style={{
                background: 'var(--panel)',
                border: `2px solid ${statusColor(status)}`,
                borderRadius: 'var(--radius-md)',
                padding: '10px 14px',
                minWidth: 160,
                position: 'relative',
                animation: isRunning
                    ? 'breathe 2s ease-in-out infinite'
                    : isFailed
                        ? 'failFlash 1s ease-in-out infinite'
                        : undefined,
                boxShadow: `0 0 0 4px ${statusBg(status)}`
            }}
            title={
                nodeData.lastError
                    ? `最近错误: ${nodeData.lastError}`
                    : undefined
            }
        >
            <Handle type="target" position={Position.Top} style={{ background: statusColor(status) }} />
            <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 4 }}>
                {nodeData.label}
            </div>
            <div
                style={{
                    display: 'flex',
                    gap: 8,
                    fontSize: 11,
                    color: 'var(--muted)',
                    flexWrap: 'wrap'
                }}
            >
                <span
                    style={{
                        background: statusBg(status),
                        color: statusColor(status),
                        padding: '1px 6px',
                        borderRadius: 'var(--radius-full)',
                        fontWeight: 600,
                        fontSize: 10
                    }}
                >
                    {statusLabel(status)}
                </span>
                {nodeData.durationMs !== undefined && (
                    <span>{(nodeData.durationMs / 1000).toFixed(1)}s</span>
                )}
                {nodeData.costUsd !== undefined && (
                    <span>${nodeData.costUsd.toFixed(3)}</span>
                )}
                {nodeData.failCount !== undefined && nodeData.failCount > 0 && (
                    <span style={{ color: 'var(--status-fail)' }}>
                        失败 {nodeData.failCount} 次
                    </span>
                )}
            </div>
            {nodeData.tokenIn !== undefined && (
                <div style={{ fontSize: 10, color: 'var(--muted)', marginTop: 4 }}>
                    ↓{nodeData.tokenIn.toLocaleString()} ↑
                    {(nodeData.tokenOut || 0).toLocaleString()} tok
                </div>
            )}
            <Handle type="source" position={Position.Bottom} style={{ background: statusColor(status) }} />
        </div>
    );
}

const nodeTypes = { agentNode: AgentNode };

/* ── Default DAG layout ── */

const DEFAULT_NODES: DagNode[] = [
    {
        id: 'chief_editor',
        type: 'agentNode',
        position: { x: 250, y: 0 },
        data: { label: '总编调度', status: 'PASSED', durationMs: 120, tokenIn: 0, tokenOut: 0, costUsd: 0 }
    },
    {
        id: 'knowledge_parser',
        type: 'agentNode',
        position: { x: 80, y: 100 },
        data: { label: '知识解析', status: 'PASSED', durationMs: 2340, tokenIn: 4200, tokenOut: 1800, costUsd: 0.012 }
    },
    {
        id: 'context_keeper',
        type: 'agentNode',
        position: { x: 420, y: 100 },
        data: { label: '上下文记忆', status: 'PASSED', durationMs: 1890, tokenIn: 3100, tokenOut: 900, costUsd: 0.008 }
    },
    {
        id: 'struct_designer',
        type: 'agentNode',
        position: { x: 250, y: 200 },
        data: { label: '结构设计', status: 'PASSED', durationMs: 3210, tokenIn: 5400, tokenOut: 2100, costUsd: 0.021 }
    },
    {
        id: 'content_writer',
        type: 'agentNode',
        position: { x: 250, y: 310 },
        data: { label: '内容创作', status: 'RUNNING', durationMs: 8920, tokenIn: 12000, tokenOut: 6800, costUsd: 0.089 }
    },
    {
        id: 'pre_quality',
        type: 'agentNode',
        position: { x: 250, y: 420 },
        data: { label: '预质检', status: 'QUEUED' }
    },
    {
        id: 'language_polisher',
        type: 'agentNode',
        position: { x: 100, y: 520 },
        data: { label: '语言精修', status: 'QUEUED' }
    },
    {
        id: 'style_controller',
        type: 'agentNode',
        position: { x: 400, y: 520 },
        data: { label: '文风统一', status: 'QUEUED' }
    },
    {
        id: 'quality_inspector',
        type: 'agentNode',
        position: { x: 250, y: 620 },
        data: { label: '质量终审', status: 'QUEUED' }
    },
    {
        id: 'formatter',
        type: 'agentNode',
        position: { x: 250, y: 720 },
        data: { label: '格式化输出', status: 'QUEUED' }
    }
];

const DEFAULT_EDGES: Edge[] = [
    { id: 'e1', source: 'chief_editor', target: 'knowledge_parser', animated: true },
    { id: 'e2', source: 'chief_editor', target: 'context_keeper', animated: true },
    { id: 'e3', source: 'knowledge_parser', target: 'struct_designer' },
    { id: 'e4', source: 'context_keeper', target: 'struct_designer' },
    { id: 'e5', source: 'struct_designer', target: 'content_writer' },
    { id: 'e6', source: 'content_writer', target: 'pre_quality' },
    { id: 'e7', source: 'pre_quality', target: 'language_polisher' },
    { id: 'e8', source: 'pre_quality', target: 'style_controller' },
    { id: 'e9', source: 'language_polisher', target: 'quality_inspector' },
    { id: 'e10', source: 'style_controller', target: 'quality_inspector' },
    { id: 'e11', source: 'quality_inspector', target: 'formatter' }
];

/* ── Canvas Component ── */

type DagCanvasProps = {
    nodes?: DagNode[];
    edges?: Edge[];
};

export function DagCanvas({ nodes, edges }: DagCanvasProps) {
    const NODE_WIDTH = 190;
    const NODE_HEIGHT = 88;

    const displayNodes = useMemo(
        () =>
            (nodes || DEFAULT_NODES).map((node) => ({
                ...node,
                type: node.type || 'agentNode',
                // MiniMap only renders nodes that have dimensions on the node model.
                width: node.width ?? NODE_WIDTH,
                height: node.height ?? NODE_HEIGHT,
                initialWidth: node.initialWidth ?? NODE_WIDTH,
                initialHeight: node.initialHeight ?? NODE_HEIGHT,
                // Provide explicit dimensions so MiniMap can render consistently.
                style: {
                    ...(node.style || {}),
                    width: node.style?.width ?? NODE_WIDTH,
                    height: node.style?.height ?? NODE_HEIGHT
                }
            })),
        [nodes]
    );
    const displayEdges = useMemo(
        () =>
            (edges || DEFAULT_EDGES).map((e) => ({
                ...e,
                style: { stroke: 'var(--accent)', strokeWidth: 2 },
                type: 'smoothstep'
            })),
        [edges]
    );

    const onNodeClick = useCallback(
        (_: React.MouseEvent, node: Node) => {
            // In future: open node detail panel
            console.log('Node clicked:', node.id);
        },
        []
    );

    return (
        <div style={{ width: '100%', height: 520, borderRadius: 'var(--radius-md)', overflow: 'hidden', border: '1px solid var(--line)', background: 'var(--panel-2)' }}>
            <ReactFlow
                nodes={displayNodes}
                edges={displayEdges}
                nodeTypes={nodeTypes}
                onNodeClick={onNodeClick}
                fitView
                attributionPosition="bottom-left"
                defaultEdgeOptions={{ type: 'smoothstep' }}
            >
                <Background color="var(--line)" gap={20} />
                <Controls />
                <MiniMap
                    nodeColor={(node) => {
                        const data = node.data as DagNodeData;
                        return minimapColor(data?.status || 'QUEUED');
                    }}
                    nodeStrokeColor={(node) => {
                        const data = node.data as DagNodeData;
                        return minimapColor(data?.status || 'QUEUED');
                    }}
                    nodeStrokeWidth={2}
                    style={{
                        borderRadius: 8,
                        background: 'rgba(250, 249, 246, 0.96)',
                        border: '1px solid var(--line)',
                        width: 180,
                        height: 120,
                        boxShadow: '0 8px 20px rgba(15, 23, 42, 0.12)'
                    }}
                    bgColor="rgba(250, 249, 246, 0.96)"
                    maskColor="rgba(14, 125, 115, 0.14)"
                    nodeBorderRadius={4}
                    position="bottom-right"
                    pannable
                    zoomable
                />
            </ReactFlow>
        </div>
    );
}
