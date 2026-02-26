'use client';

import {
    CostHeatmap,
    TokenTrendChart,
    ForecastCard,
    AdaptiveConcurrencyPanel
} from '@/components/observability-charts';

export default function ObservabilityPage() {
    return (
        <>
            <section className="surface" style={{ marginBottom: 20 }}>
                <div className="headline-row">
                    <div>
                        <p className="kicker">运营监控</p>
                        <h2>成本 · Token · 缓存 · 性能</h2>
                        <p className="muted" style={{ marginTop: 4, fontSize: 13 }}>
                            多维度运营监控与预测分析
                        </p>
                    </div>
                </div>
                <ForecastCard />
            </section>

            <div
                style={{
                    display: 'grid',
                    gridTemplateColumns: '1fr 1fr',
                    gap: 16,
                    marginBottom: 20
                }}
            >
                <CostHeatmap />
                <TokenTrendChart />
            </div>

            <section className="surface">
                <AdaptiveConcurrencyPanel />
            </section>
        </>
    );
}
