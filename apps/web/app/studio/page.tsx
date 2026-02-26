'use client';

import { StudioTaskBoard } from '@/components/studio-task-board';
import { LiveRunConsole } from '@/components/live-run-console';
import { useQuery } from '@tanstack/react-query';
import Link from 'next/link';

type OverviewData = {
    running: number;
    failed: number;
    totalCourses: number;
    totalLectures: number;
    totalCachedChapters: number;
    cacheHitRate: number;
    todayCostUsd: number;
};

async function fetchOverview(): Promise<OverviewData> {
    const res = await fetch('/api/studio/overview');
    if (!res.ok) throw new Error('failed');
    return res.json();
}

export default function StudioPage() {
    const { data: overview } = useQuery({
        queryKey: ['studio', 'overview'],
        queryFn: fetchOverview,
        refetchInterval: 10_000
    });

    const stats = overview ?? {
        running: 0,
        failed: 0,
        totalCourses: 0,
        totalLectures: 0,
        totalCachedChapters: 0,
        cacheHitRate: 0,
        todayCostUsd: 0
    };

    return (
        <>
            <section className="surface" style={{ marginBottom: 20 }}>
                <div className="headline-row">
                    <div>
                        <p className="kicker">工作台</p>
                        <h2>AI 内容生产控制中心</h2>
                        <p className="muted" style={{ marginTop: 4, fontSize: 13 }}>
                            实时任务流、全局状态、快速操作
                        </p>
                    </div>
                    <div className="quick-actions">
                        <Link href="/library" className="ghost-btn">
                            课程库
                        </Link>
                        <Link href="/production" className="cta-btn">
                            新建任务
                        </Link>
                    </div>
                </div>

                <div className="metric-grid">
                    <div className="metric-card" style={{ animationDelay: '0s' }}>
                        <p>总课程</p>
                        <h3>{stats.totalCourses}</h3>
                    </div>
                    <div className="metric-card" style={{ animationDelay: '0.05s' }}>
                        <p>总章节</p>
                        <h3>{stats.totalLectures}</h3>
                    </div>
                    <div className="metric-card" style={{ animationDelay: '0.1s' }}>
                        <p>缓存章节</p>
                        <h3>{stats.totalCachedChapters}</h3>
                    </div>
                    <div className="metric-card" style={{ animationDelay: '0.15s' }}>
                        <p>今日成本</p>
                        <h3>${stats.todayCostUsd.toFixed(2)}</h3>
                    </div>
                    <div className="metric-card" style={{ animationDelay: '0.2s' }}>
                        <p>缓存命中率</p>
                        <h3>{stats.cacheHitRate}%</h3>
                    </div>
                    <div className="metric-card" style={{ animationDelay: '0.25s' }}>
                        <p>运行中</p>
                        <h3>{stats.running}</h3>
                    </div>
                </div>
            </section>

            <div className="studio-grid">
                <div className="studio-main">
                    <section className="surface">
                        <div className="headline-row">
                            <div>
                                <p className="kicker">任务流</p>
                                <h2>任务看板</h2>
                            </div>
                        </div>
                        <StudioTaskBoard />
                    </section>
                </div>

                <div>
                    <LiveRunConsole />
                </div>
            </div>
        </>
    );
}
