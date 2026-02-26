'use client';

import Link from 'next/link';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { JobActionButton } from '@/components/job-action-button';
import { MetricCard } from '@/components/metric-card';
import { StatusChip } from '@/components/status-chip';
import { TreeNode } from '@/lib/types';

type Overview = {
  running: number;
  failed: number;
  totalCourses: number;
  totalLectures: number;
  totalCachedChapters: number;
  cacheHitRate: number;
  todayCostUsd: number;
};

async function fetchTree(): Promise<TreeNode[]> {
  const res = await fetch('/api/library/tree', { cache: 'no-store' });
  if (!res.ok) {
    throw new Error('课程树读取失败');
  }
  const data = (await res.json()) as { categories: TreeNode[] };
  return data.categories || [];
}

async function fetchOverview(): Promise<Overview> {
  const res = await fetch('/api/studio/overview', { cache: 'no-store' });
  if (!res.ok) {
    throw new Error('总览读取失败');
  }
  return res.json();
}

export default function LibraryPage() {
  const queryClient = useQueryClient();
  const {
    data: categories = [],
    isLoading: treeLoading,
    isError: treeError
  } = useQuery({
    queryKey: ['library', 'tree'],
    queryFn: fetchTree,
    refetchInterval: 15_000
  });

  const { data: overview } = useQuery({
    queryKey: ['studio', 'overview', 'library'],
    queryFn: fetchOverview,
    refetchInterval: 15_000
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
    <section className="surface">
      <div className="headline-row">
        <div>
          <p className="kicker">课程库</p>
          <h2>分类 · 课程 · 章节树</h2>
        </div>
        <div className="inline-actions">
          <JobActionButton
            label="立即扫描目录"
            path="/api/scan"
            onSuccess={() => {
              void queryClient.invalidateQueries({ queryKey: ['library', 'tree'] });
              void queryClient.invalidateQueries({ queryKey: ['studio', 'overview'] });
              void queryClient.invalidateQueries({ queryKey: ['studio', 'overview', 'library'] });
            }}
          />
          <Link href="/settings" className="cta-btn">
            调整模型与预算
          </Link>
        </div>
      </div>

      <div className="metric-grid">
        <MetricCard
          label="总课程"
          value={`${stats.totalCourses}`}
          hint="来源：课程表"
        />
        <MetricCard
          label="已缓存小节"
          value={`${stats.totalCachedChapters}`}
          hint="来源：缓存版本"
        />
        <MetricCard
          label="今日成本"
          value={`$${stats.todayCostUsd.toFixed(2)}`}
          hint="来源：今日成本汇总"
        />
      </div>

      <div className="card-stack">
        {treeLoading ? (
          <article className="category-card">
            <header>
              <h3>正在加载课程树</h3>
            </header>
          </article>
        ) : null}

        {treeError ? (
          <article className="category-card">
            <header>
              <h3>课程树读取失败</h3>
              <span>请检查 orchestrator 服务状态</span>
            </header>
          </article>
        ) : null}

        {!treeLoading && !treeError && categories.length === 0 ? (
          <article className="category-card">
            <header>
              <h3>暂无课程数据</h3>
              <span>请先执行目录扫描</span>
            </header>
            <div className="course-list">
              <p className="muted" style={{ margin: 0 }}>
                当前列表与统计均直接来源于数据库。点击“立即扫描目录”后会写入并永久保存在 PostgreSQL。
              </p>
            </div>
          </article>
        ) : null}

        {categories.map((category) => (
          <article key={category.id} className="category-card">
            <header>
              <h3>{category.name}</h3>
              <span>{category.courses?.length || 0} 门课程</span>
            </header>
            <div className="course-list">
              {category.courses?.map((course) => (
                <Link
                  key={course.id}
                  href={`/course/${course.id}`}
                  className="course-row"
                >
                  <div>
                    <h4>{course.name}</h4>
                    <p>{course.sections.length} 个大章</p>
                  </div>
                  <StatusChip status={course.status} />
                </Link>
              ))}
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}
