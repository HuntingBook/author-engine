import { NextResponse } from 'next/server';

const ORCHESTRATOR_BASE_URL =
    process.env.ORCHESTRATOR_BASE_URL || 'http://localhost:8080';

export async function GET(request: Request) {
    const { searchParams } = new URL(request.url);
    const q = searchParams.get('q') || '';

    try {
        const res = await fetch(
            `${ORCHESTRATOR_BASE_URL}/api/search?q=${encodeURIComponent(q)}`,
            { cache: 'no-store' }
        );
        if (!res.ok) throw new Error('upstream');
        const data = await res.json();
        return NextResponse.json(data);
    } catch {
        // Mock search results
        const results = [
            { type: 'course', id: 'c1', title: 'AWS Security Deep Dive', match: 'course name' },
            { type: 'lecture', id: 'l1', title: '身份模型与最小权限', match: 'lecture title' },
            { type: 'lecture', id: 'l2', title: '策略编排与自动化', match: 'lecture title' },
            { type: 'setting', id: 's1', title: '模型配置', match: 'settings' }
        ].filter(
            (r) =>
                !q || r.title.toLowerCase().includes(q.toLowerCase())
        );

        return NextResponse.json({ results, total: results.length });
    }
}
