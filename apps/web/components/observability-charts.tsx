'use client';

import dynamic from 'next/dynamic';
import { useQuery } from '@tanstack/react-query';

const ReactECharts = dynamic(() => import('echarts-for-react'), { ssr: false });

type CostPoint = {
  date: string;
  course: string;
  costUsd: number;
};

type CostResponse = {
  windowDays: number;
  series: CostPoint[];
  updatedAt: string;
};

type TokenPoint = {
  date: string;
  promptTokens: number;
  completionTokens: number;
  runs: number;
};

type TokenResponse = {
  windowDays: number;
  series: TokenPoint[];
  updatedAt: string;
};

type ForecastSummary = {
  last7dCost: number;
  last30dCost: number;
  projectedMonthly: number;
  cacheHitRate: number;
  p95LatencyMs: number;
  failRate: number;
  updatedAt: string;
};

type LlmAdaptiveRole = {
  role: string;
  provider: string;
  model: string;
  baseLimit: number;
  adaptiveLimit: number;
  effectiveLimit: number;
  inUse: number;
  utilization: number;
  circuitOpen: boolean;
  retryAfterSeconds: number;
  consecutiveFailures: number;
};

type LlmAdaptiveResponse = {
  adaptiveEnabled: boolean;
  roles: LlmAdaptiveRole[];
  updatedAt: string;
};

async function fetchCosts(): Promise<CostResponse> {
  const res = await fetch('/api/observability/costs', { cache: 'no-store' });
  if (!res.ok) throw new Error('成本数据读取失败');
  return res.json();
}

async function fetchTokens(): Promise<TokenResponse> {
  const res = await fetch('/api/observability/tokens', { cache: 'no-store' });
  if (!res.ok) throw new Error('Token 数据读取失败');
  return res.json();
}

async function fetchSummary(): Promise<ForecastSummary> {
  const res = await fetch('/api/observability/summary', { cache: 'no-store' });
  if (!res.ok) throw new Error('汇总数据读取失败');
  return res.json();
}

async function fetchLlmAdaptive(): Promise<LlmAdaptiveResponse> {
  const res = await fetch('/api/observability/llm-adaptive', { cache: 'no-store' });
  if (!res.ok) throw new Error('LLM 自适应并发数据读取失败');
  return res.json();
}

function mmdd(isoDay: string): string {
  return isoDay.length >= 10 ? isoDay.slice(5) : isoDay;
}

export function CostHeatmap() {
  const { data, isError } = useQuery({
    queryKey: ['observability', 'costs'],
    queryFn: fetchCosts,
    refetchInterval: 10_000
  });

  const points = data?.series ?? [];
  const courses = [...new Set(points.map((d) => d.course))];
  const dates = [...new Set(points.map((d) => d.date))];
  const maxCost = Math.max(1, ...points.map((d) => d.costUsd));

  const heatmapData = points.map((d) => [
    dates.indexOf(d.date),
    courses.indexOf(d.course),
    d.costUsd
  ]);

  const option = {
    tooltip: {
      position: 'top',
      formatter: (params: { value: number[] }) => {
        const [di, ci, val] = params.value;
        return `${dates[di] || '-'}<br/>${courses[ci] || '-'}: $${Number(val || 0).toFixed(4)}`;
      }
    },
    grid: { left: 120, right: 20, top: 20, bottom: 60 },
    xAxis: {
      type: 'category',
      data: dates.map(mmdd),
      axisLabel: { fontSize: 10, rotate: 45 }
    },
    yAxis: {
      type: 'category',
      data: courses,
      axisLabel: { fontSize: 11 }
    },
    visualMap: {
      min: 0,
      max: maxCost,
      calculable: true,
      orient: 'horizontal',
      left: 'center',
      bottom: 0,
      inRange: {
        color: ['#f0fdf4', '#bbf7d0', '#4ade80', '#16a34a', '#15803d']
      },
      textStyle: { fontSize: 10 }
    },
    series: [
      {
        type: 'heatmap',
        data: heatmapData,
        emphasis: { itemStyle: { shadowBlur: 10, shadowColor: 'rgba(0,0,0,0.2)' } }
      }
    ]
  };

  return (
    <div style={{ border: '1px solid var(--line)', borderRadius: 'var(--radius-md)', padding: 14, background: 'var(--panel)' }}>
      <p style={{ margin: '0 0 8px', fontSize: 11, fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--accent)' }}>
        成本热力图 · 课程 × 日期
      </p>
      {isError ? (
        <p className="muted" style={{ margin: 0 }}>成本数据读取失败，请检查后端服务。</p>
      ) : points.length === 0 ? (
        <p className="muted" style={{ margin: 0 }}>暂无可视化数据（数据库当前无成本记录）。</p>
      ) : (
        <ReactECharts option={option} style={{ height: 240 }} />
      )}
    </div>
  );
}

export function TokenTrendChart() {
  const { data, isError } = useQuery({
    queryKey: ['observability', 'tokens'],
    queryFn: fetchTokens,
    refetchInterval: 10_000
  });

  const tokenData = data?.series ?? [];

  const option = {
    tooltip: { trigger: 'axis' },
    legend: { data: ['提示词', '补全'], bottom: 0, textStyle: { fontSize: 11 } },
    grid: { left: 60, right: 20, top: 10, bottom: 40 },
    xAxis: {
      type: 'category',
      data: tokenData.map((d) => mmdd(d.date)),
      axisLabel: { fontSize: 10 }
    },
    yAxis: {
      type: 'value',
      axisLabel: { fontSize: 10, formatter: (v: number) => `${(v / 1000).toFixed(0)}k` }
    },
    series: [
      {
        name: '提示词',
        type: 'line',
        smooth: true,
        data: tokenData.map((d) => d.promptTokens),
        itemStyle: { color: '#0e7d73' },
        areaStyle: { color: 'rgba(14,125,115,0.08)' }
      },
      {
        name: '补全',
        type: 'line',
        smooth: true,
        data: tokenData.map((d) => d.completionTokens),
        itemStyle: { color: '#de6f2a' },
        areaStyle: { color: 'rgba(222,111,42,0.06)' }
      }
    ]
  };

  return (
    <div style={{ border: '1px solid var(--line)', borderRadius: 'var(--radius-md)', padding: 14, background: 'var(--panel)' }}>
      <p style={{ margin: '0 0 8px', fontSize: 11, fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--accent)' }}>
        Token 消耗趋势
      </p>
      {isError ? (
        <p className="muted" style={{ margin: 0 }}>Token 数据读取失败，请检查后端服务。</p>
      ) : tokenData.length === 0 ? (
        <p className="muted" style={{ margin: 0 }}>暂无可视化数据（数据库当前无 Token 记录）。</p>
      ) : (
        <ReactECharts option={option} style={{ height: 240 }} />
      )}
    </div>
  );
}

function numberOrDash(value: number | null | undefined, digits = 2): string {
  if (typeof value !== 'number' || Number.isNaN(value)) {
    return '--';
  }
  return value.toFixed(digits);
}

export function ForecastCard() {
  const { data, isError } = useQuery({
    queryKey: ['observability', 'summary'],
    queryFn: fetchSummary,
    refetchInterval: 10_000
  });

  return (
    <div className="metric-grid" style={{ gridTemplateColumns: 'repeat(3, 1fr)' }}>
      <div className="metric-card">
        <p>近 7 天成本</p>
        <h3>{isError ? '--' : `$${numberOrDash(data?.last7dCost, 2)}`}</h3>
      </div>
      <div className="metric-card">
        <p>近 30 天成本</p>
        <h3>{isError ? '--' : `$${numberOrDash(data?.last30dCost, 2)}`}</h3>
      </div>
      <div className="metric-card">
        <p>月度预测</p>
        <h3 style={{ color: (data?.projectedMonthly ?? 0) > 500 ? 'var(--status-review)' : 'inherit' }}>
          {isError ? '--' : `$${numberOrDash(data?.projectedMonthly, 2)}`}
        </h3>
      </div>
      <div className="metric-card">
        <p>缓存命中率</p>
        <h3>{isError ? '--' : `${numberOrDash(data?.cacheHitRate, 2)}%`}</h3>
      </div>
      <div className="metric-card">
        <p>P95 生成耗时</p>
        <h3>{isError ? '--' : `${numberOrDash(data?.p95LatencyMs, 0)}ms`}</h3>
      </div>
      <div className="metric-card">
        <p>失败率</p>
        <h3 style={{ color: (data?.failRate ?? 0) > 5 ? 'var(--status-fail)' : 'inherit' }}>
          {isError ? '--' : `${numberOrDash(data?.failRate, 2)}%`}
        </h3>
      </div>
    </div>
  );
}

export function AdaptiveConcurrencyPanel() {
  const { data, isError } = useQuery({
    queryKey: ['observability', 'llm-adaptive'],
    queryFn: fetchLlmAdaptive,
    refetchInterval: 5_000
  });

  const roles = data?.roles ?? [];

  return (
    <div style={{ border: '1px solid var(--line)', borderRadius: 'var(--radius-md)', padding: 14, background: 'var(--panel)' }}>
      <p style={{ margin: '0 0 8px', fontSize: 11, fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--accent)' }}>
        LLM 自适应并发窗口
      </p>
      {isError ? (
        <p className="muted" style={{ margin: 0 }}>自适应并发数据读取失败，请检查后端服务。</p>
      ) : roles.length === 0 ? (
        <p className="muted" style={{ margin: 0 }}>暂无数据。</p>
      ) : (
        <div style={{ overflowX: 'auto' }}>
          <table style={{ width: '100%', minWidth: 760, borderCollapse: 'collapse', fontSize: 13 }}>
            <thead>
              <tr style={{ textAlign: 'left', color: 'var(--text-muted)' }}>
                <th style={{ padding: '8px 6px' }}>角色</th>
                <th style={{ padding: '8px 6px' }}>模型</th>
                <th style={{ padding: '8px 6px' }}>基础</th>
                <th style={{ padding: '8px 6px' }}>动态</th>
                <th style={{ padding: '8px 6px' }}>生效</th>
                <th style={{ padding: '8px 6px' }}>占用</th>
                <th style={{ padding: '8px 6px' }}>利用率</th>
                <th style={{ padding: '8px 6px' }}>熔断</th>
                <th style={{ padding: '8px 6px' }}>连续失败</th>
              </tr>
            </thead>
            <tbody>
              {roles.map((item) => (
                <tr key={item.role} style={{ borderTop: '1px solid var(--line)' }}>
                  <td style={{ padding: '8px 6px', fontWeight: 600 }}>{item.role}</td>
                  <td style={{ padding: '8px 6px' }}>{item.model}</td>
                  <td style={{ padding: '8px 6px' }}>{item.baseLimit}</td>
                  <td style={{ padding: '8px 6px' }}>{item.adaptiveLimit.toFixed(2)}</td>
                  <td style={{ padding: '8px 6px' }}>{item.effectiveLimit}</td>
                  <td style={{ padding: '8px 6px' }}>
                    {item.inUse}/{item.effectiveLimit}
                  </td>
                  <td style={{ padding: '8px 6px', minWidth: 140 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <div style={{ flex: 1, height: 6, borderRadius: 99, background: 'var(--line)' }}>
                        <div
                          style={{
                            width: `${Math.max(0, Math.min(item.utilization, 100))}%`,
                            height: '100%',
                            borderRadius: 99,
                            background: item.utilization > 90 ? 'var(--status-fail)' : 'var(--accent)'
                          }}
                        />
                      </div>
                      <span>{item.utilization.toFixed(0)}%</span>
                    </div>
                  </td>
                  <td style={{ padding: '8px 6px', color: item.circuitOpen ? 'var(--status-fail)' : 'var(--text)' }}>
                    {item.circuitOpen ? `开启 (${item.retryAfterSeconds.toFixed(1)}s)` : '关闭'}
                  </td>
                  <td style={{ padding: '8px 6px' }}>{item.consecutiveFailures}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="muted" style={{ margin: '10px 0 0', fontSize: 12 }}>
        自适应状态：{data?.adaptiveEnabled ? '已开启（AIMD）' : '已关闭'} · {data?.updatedAt ? new Date(data.updatedAt).toLocaleTimeString() : '--'}
      </p>
    </div>
  );
}
