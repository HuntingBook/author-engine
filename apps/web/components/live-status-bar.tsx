'use client';

import { useQuery } from '@tanstack/react-query';
import { useEffect } from 'react';

type OverviewData = {
    queued: number;
    running: number;
    failed: number;
    totalCourses: number;
    totalLectures: number;
    totalCachedChapters: number;
    cacheHitRate: number;
    todayCostUsd: number;
};

async function fetchOverview(): Promise<OverviewData> {
    const res = await fetch('/api/studio/overview', { cache: 'no-store' });
    if (!res.ok) throw new Error('failed');
    return res.json();
}

export function LiveStatusBar() {
    const { data, refetch } = useQuery({
        queryKey: ['studio', 'overview'],
        queryFn: fetchOverview,
        refetchInterval: (query) => {
            const queued = Number(query.state.data?.queued || 0);
            const running = Number(query.state.data?.running || 0);
            return queued > 0 || running > 0 ? 1_500 : 5_000;
        },
        refetchOnWindowFocus: true
    });

    useEffect(() => {
        const handler = () => {
            void refetch();
        };
        window.addEventListener('mlbook:job-submitted', handler);
        return () => {
            window.removeEventListener('mlbook:job-submitted', handler);
        };
    }, [refetch]);

    const overview = data ?? {
        queued: 0,
        running: 0,
        failed: 0,
        totalCourses: 0,
        totalLectures: 0,
        totalCachedChapters: 0,
        cacheHitRate: 0,
        todayCostUsd: 0
    };

    return (
        <div className="live-status-bar">
            <div className="live-status-item queued">
                <span className="value">{overview.queued}</span>
                <span className="label">排队中</span>
            </div>
            <div className={`live-status-item running`}>
                <span className="value">{overview.running}</span>
                <span className="label">运行中</span>
            </div>
            <div
                className={`live-status-item${overview.failed > 0 ? ' danger' : ''}`}
            >
                <span className="value">{overview.failed}</span>
                <span className="label">失败</span>
            </div>
            <div className="live-status-item">
                <span className="value">{overview.cacheHitRate}%</span>
                <span className="label">缓存命中</span>
            </div>
            <div className="live-status-item">
                <span className="value">${overview.todayCostUsd.toFixed(2)}</span>
                <span className="label">今日成本</span>
            </div>
        </div>
    );
}
