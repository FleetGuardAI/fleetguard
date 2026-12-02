import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { getTripIntelligence, getCorridorBenchmark } from '@/api/tripApi';
import { Button } from '@/components/ui/Button';
import { Card, CardHeader, CardTitle } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Loader } from '@/components/ui/Loader';
import { ErrorState } from '@/components/shared/ErrorState';
import {
  ScoreGauge,
  CostBreakdownBar,
  VarianceBar,
  SubScoreBar,
} from './IntelligenceCharts';
import {
  TrendingUp, TrendingDown, AlertTriangle, CheckCircle, Info,
  DollarSign, Fuel, Clock, MapPin, Target, BarChart3, History,
  Lightbulb, ChevronDown, ChevronUp, FileText, Brain, Sparkles, Truck,
} from 'lucide-react';
import './TripIntelligence.css';

/**
 * TripIntelligence — Main intelligence view for a single trip.
 * Displays financial summary, efficiency score, cost breakdown,
 * planned vs actual comparison, insights, and recommendations.
 */
export default function TripIntelligence({ tripId, trip }) {
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [benchmark, setBenchmark] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [expandedInsight, setExpandedInsight] = useState(null);

  useEffect(() => {
    loadIntelligence();
  }, [tripId]);

  useEffect(() => {
    if (trip?.origin_lat && trip?.destination_lat) {
      getCorridorBenchmark({
        origin_lat: trip.origin_lat,
        origin_lng: trip.origin_lng,
        destination_lat: trip.destination_lat,
        destination_lng: trip.destination_lng,
      })
        .then(setBenchmark)
        .catch(() => {});
    }
  }, [trip?.origin_lat, trip?.origin_lng, trip?.destination_lat, trip?.destination_lng]);

  const loadIntelligence = async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await getTripIntelligence(tripId);
      setData(result);
    } catch (e) {
      setError(e);
    } finally {
      setLoading(false);
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center py-24">
        <Loader size="lg" />
      </div>
    );
  }

  if (error || !data) {
    return (
      <ErrorState
        title="Intelligence Unavailable"
        message={error?.message || 'Could not load Trip Intelligence data.'}
        onRetry={loadIntelligence}
      />
    );
  }

  const { financial_summary: fs, efficiency_score: es } = data;

  return (
    <div className="ti-container space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-xs text-content-secondary">
          Intelligence Sources: <span className="font-medium text-content">{(data.data_sources_used || []).join(', ')}</span>
        </div>
        <Button
          size="sm"
          variant="outline"
          icon={<Sparkles className="h-3.5 w-3.5 text-indigo-600" />}
          onClick={() =>
            navigate('/dashboard/chatbox', {
              state: {
                initialMessage: `Explain Trip ${data.trip_business_id || tripId} financial P&L (${fs.net_profit != null ? `profit ₹${fs.net_profit}` : 'summary'}), root causes, and how to improve margin on this corridor.`,
                context: { page: 'trip_intelligence', trip_id: tripId, trip_business_id: data.trip_business_id },
              },
            })
          }
        >
          Ask AI Copilot About This Trip
        </Button>
      </div>

      {/* ══════ Data Quality Notice ══════ */}
      {data.data_quality === 'INSUFFICIENT' && (
        <div className="flex items-start gap-3 p-4 rounded-lg bg-amber-50 border border-amber-200">
          <AlertTriangle className="h-5 w-5 text-amber-500 flex-shrink-0 mt-0.5" />
          <div>
            <p className="text-sm font-medium text-amber-800">Limited data available</p>
            <p className="text-xs text-amber-600 mt-1">
              Some intelligence sections may be incomplete. Add revenue, cost estimates, and expense records to get full analysis.
            </p>
          </div>
        </div>
      )}

      {/* ══════ Section 1: Financial Summary KPIs ══════ */}
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
        <KPICard
          label="Revenue"
          value={fs.revenue}
          format="currency"
          icon={<DollarSign className="h-4 w-4" />}
          color="blue"
        />
        <KPICard
          label="Total Cost"
          value={fs.total_cost}
          format="currency"
          icon={<TrendingDown className="h-4 w-4" />}
          color="orange"
        />
        <KPICard
          label="Net Profit"
          value={fs.net_profit}
          format="currency"
          icon={fs.net_profit >= 0 ? <TrendingUp className="h-4 w-4" /> : <TrendingDown className="h-4 w-4" />}
          color={fs.net_profit != null ? (fs.net_profit >= 0 ? 'green' : 'red') : 'gray'}
        />
        <KPICard
          label="Profit Margin"
          value={fs.profit_margin_pct}
          format="percent"
          icon={<Target className="h-4 w-4" />}
          color={fs.profit_margin_pct != null ? (fs.profit_margin_pct >= 0 ? 'green' : 'red') : 'gray'}
        />
        <KPICard
          label="Cost / KM"
          value={fs.cost_per_km}
          format="currency"
          icon={<MapPin className="h-4 w-4" />}
          color="purple"
        />
        <KPICard
          label="Revenue / KM"
          value={fs.revenue_per_km}
          format="currency"
          icon={<BarChart3 className="h-4 w-4" />}
          color="teal"
        />
      </div>

      {/* ══════ Corridor Benchmark & Lane Leaderboard ══════ */}
      {benchmark && benchmark.sample_trips > 0 && (
        <Card className="p-5 space-y-3 border-teal-500/20 bg-teal-50/20">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border/60 pb-2.5">
            <div className="flex items-center gap-2 text-sm font-semibold text-content">
              <History className="h-4 w-4 text-teal-600" />
              Corridor Lane Benchmark ({benchmark.sample_trips} completed runs within {benchmark.radius_km} km)
            </div>
            <div className="flex items-center gap-3 text-xs text-content-secondary">
              {benchmark.avg_margin_pct != null && (
                <span>Lane Avg Margin: <strong className="text-content">{benchmark.avg_margin_pct}%</strong></span>
              )}
              {benchmark.avg_duration_hours != null && (
                <span>Avg Transit: <strong className="text-content">{benchmark.avg_duration_hours}h</strong></span>
              )}
              <span>Detention Rate: <strong className="text-content">{benchmark.detention_rate_pct}%</strong></span>
            </div>
          </div>
          {(benchmark.top_vehicles?.length > 0 || benchmark.top_drivers?.length > 0) && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
              {benchmark.top_vehicles?.length > 0 && (
                <div className="space-y-1">
                  <p className="font-semibold text-content-secondary flex items-center gap-1"><Truck className="h-3.5 w-3.5" /> Top Lane Trucks</p>
                  {benchmark.top_vehicles.map((v) => (
                    <div key={v.vehicle_id} className="flex justify-between p-1.5 rounded bg-white border border-border/70">
                      <span className="font-mono font-semibold text-content">{v.registration_number} ({v.trips}x)</span>
                      <span className="text-content-secondary">
                        {v.avg_margin_pct != null ? `${v.avg_margin_pct}% margin` : ''}
                        {v.avg_cost_per_km != null ? ` • ₹${v.avg_cost_per_km}/km` : ''}
                      </span>
                    </div>
                  ))}
                </div>
              )}
              {benchmark.top_drivers?.length > 0 && (
                <div className="space-y-1">
                  <p className="font-semibold text-content-secondary">Top Lane Drivers</p>
                  {benchmark.top_drivers.map((d) => (
                    <div key={d.driver_id} className="flex justify-between p-1.5 rounded bg-white border border-border/70">
                      <span className="font-semibold text-content">{d.name} ({d.trips}x)</span>
                      <span className="text-content-secondary">
                        {d.avg_margin_pct != null ? `${d.avg_margin_pct}% margin` : 'Completed'}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </Card>
      )}

      {/* ══════ Section 1.5: Original Expectation vs Outcome ══════ */}
      {data.original_expectation && data.original_expectation.has_data && (
        <Card className="border-indigo-500/20 bg-indigo-50/10 dark:bg-indigo-900/10">
          <CardHeader className="pb-3 border-b border-border/50">
            <div className="flex items-center justify-between">
              <CardTitle className="text-base flex items-center gap-2 text-indigo-700 dark:text-indigo-400">
                <Brain className="h-4 w-4" />
                Original Dispatch Intelligence
              </CardTitle>
              {data.recommendation_outcome && (
                <div className={`px-2.5 py-1 text-xs font-bold uppercase tracking-wider rounded border ${
                  data.recommendation_outcome === 'OUTPERFORMED' ? 'bg-green-500/10 border-green-500/20 text-green-700' :
                  data.recommendation_outcome === 'LOSS' ? 'bg-red-500/10 border-red-500/20 text-red-700' :
                  data.recommendation_outcome === 'UNDERPERFORMED' ? 'bg-amber-500/10 border-amber-500/20 text-amber-700' :
                  'bg-surface-elevated border-border text-content-secondary'
                }`}>
                  Outcome: {data.recommendation_outcome.replace('_', ' ')}
                </div>
              )}
            </div>
          </CardHeader>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4 p-4">
            <div>
              <div className="text-xs text-content-secondary uppercase tracking-wider mb-1">Expected Profit</div>
              <div className="font-semibold text-content">
                {data.original_expectation.profit != null ? `₹${data.original_expectation.profit.toLocaleString()}` : '---'}
              </div>
            </div>
            <div>
              <div className="text-xs text-content-secondary uppercase tracking-wider mb-1">Expected Margin</div>
              <div className="font-semibold text-content">
                {data.original_expectation.margin_pct != null ? `${data.original_expectation.margin_pct.toFixed(1)}%` : '---'}
              </div>
            </div>
            <div>
              <div className="text-xs text-content-secondary uppercase tracking-wider mb-1">Dispatch Rec.</div>
              <div className={`font-semibold ${
                data.original_expectation.recommendation === 'TAKE' ? 'text-green-600' :
                data.original_expectation.recommendation === 'REVIEW' ? 'text-amber-600' : 'text-red-600'
              }`}>
                {data.original_expectation.recommendation || '---'}
              </div>
            </div>
            <div>
              <div className="text-xs text-content-secondary uppercase tracking-wider mb-1">Confidence</div>
              <div className="font-semibold text-content">{data.original_expectation.confidence || '---'}</div>
            </div>
          </div>
        </Card>
      )}

      {/* ══════ Section 2: Efficiency Score + Why Underperform ══════ */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Score Card */}
        <Card className="lg:col-span-1">
          <CardHeader>
            <CardTitle className="text-base flex items-center gap-2">
              <Target className="h-4 w-4 text-brand-600" />
              Trip Intelligence Score
            </CardTitle>
          </CardHeader>
          <div className="flex flex-col items-center">
            <ScoreGauge
              score={es.overall_score}
              grade={es.grade}
              label="Trip Efficiency"
            />
            {es.explanation && (
              <p className="text-xs text-content-secondary mt-4 text-center max-w-xs">
                {es.explanation}
              </p>
            )}
            {/* Sub-scores */}
            {es.sub_scores && es.sub_scores.length > 0 && (
              <div className="w-full mt-5 space-y-2.5">
                {es.sub_scores.map(s => (
                  <SubScoreBar
                    key={s.name}
                    label={s.label}
                    score={s.has_data ? s.score : null}
                  />
                ))}
              </div>
            )}
          </div>
        </Card>

        {/* Why did this trip underperform? */}
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle className="text-base flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 text-amber-500" />
              {data.profit_loss_contributors.length > 0
                ? 'Why did this trip underperform?'
                : 'Trip Performance Summary'
              }
            </CardTitle>
          </CardHeader>

          {data.profit_loss_contributors.length > 0 ? (
            <div className="space-y-3">
              {data.profit_loss_contributors.map((c, i) => (
                <div
                  key={i}
                  className="flex items-start gap-3 p-3 rounded-lg bg-surface-secondary border border-border"
                >
                  <span className="ti-rank-badge flex-shrink-0">
                    {c.rank}
                  </span>
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="text-sm font-medium text-content">{c.title}</span>
                      {c.is_estimate && (
                        <Badge variant="neutral" size="sm">Est.</Badge>
                      )}
                    </div>
                    <p className="text-xs text-content-secondary mt-0.5 line-clamp-2">
                      {c.description}
                    </p>
                  </div>
                  {c.impact_amount != null && (
                    <div className="flex-shrink-0 text-right">
                      <span className="text-sm font-bold text-red-600">
                        ₹{c.impact_amount.toLocaleString('en-IN')}
                      </span>
                      <p className="text-[10px] text-content-muted">impact</p>
                    </div>
                  )}
                </div>
              ))}

              {/* Total avoidable cost */}
              {data.profit_loss_contributors.some(c => c.impact_amount) && (
                <div className="flex justify-between items-center pt-2 border-t border-border">
                  <span className="text-xs font-medium text-content-secondary">
                    Estimated avoidable cost
                  </span>
                  <span className="text-sm font-bold text-red-600">
                    ₹{data.profit_loss_contributors
                      .reduce((sum, c) => sum + (c.impact_amount || 0), 0)
                      .toLocaleString('en-IN')}
                  </span>
                </div>
              )}
            </div>
          ) : (
            <div className="flex flex-col items-center py-8 text-center">
              <CheckCircle className="h-10 w-10 text-green-500 mb-3" />
              <p className="text-sm font-medium text-content">No significant anomalies detected</p>
              <p className="text-xs text-content-secondary mt-1">
                {fs.has_sufficient_data
                  ? 'This trip performed within expected parameters.'
                  : 'Add more trip data (revenue, expenses) for deeper analysis.'
                }
              </p>
            </div>
          )}
        </Card>
      </div>

      {/* ══════ Section 3: Cost Breakdown ══════ */}
      {data.cost_breakdown.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base flex items-center gap-2">
              <BarChart3 className="h-4 w-4 text-brand-600" />
              Cost Breakdown — Where did the money go?
            </CardTitle>
          </CardHeader>
          <CostBreakdownBar items={data.cost_breakdown} revenue={fs.revenue} />
        </Card>
      )}

      {/* ══════ Section 4: Planned vs Actual ══════ */}
      {data.planned_vs_actual.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base flex items-center gap-2">
              <Target className="h-4 w-4 text-brand-600" />
              Planned vs Actual
            </CardTitle>
          </CardHeader>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border">
                  <th className="text-left py-2 text-xs font-medium text-content-secondary">Metric</th>
                  <th className="text-right py-2 text-xs font-medium text-content-secondary">Planned</th>
                  <th className="text-right py-2 text-xs font-medium text-content-secondary">Actual</th>
                  <th className="text-right py-2 text-xs font-medium text-content-secondary">Variance</th>
                  <th className="py-2 text-xs font-medium text-content-secondary pl-4">Indicator</th>
                </tr>
              </thead>
              <tbody>
                {data.planned_vs_actual.map((item) => (
                  <tr key={item.metric} className="border-b border-border/50 last:border-0">
                    <td className="py-3 font-medium text-content">{item.metric_label}</td>
                    <td className="py-3 text-right text-content-secondary">
                      {item.planned != null
                        ? `${item.unit === '₹' ? '₹' : ''}${item.planned.toLocaleString('en-IN')}${item.unit !== '₹' ? ` ${item.unit}` : ''}`
                        : '—'}
                    </td>
                    <td className="py-3 text-right font-medium text-content">
                      {item.actual != null
                        ? `${item.unit === '₹' ? '₹' : ''}${item.actual.toLocaleString('en-IN')}${item.unit !== '₹' ? ` ${item.unit}` : ''}`
                        : '—'}
                    </td>
                    <td className="py-3 text-right">
                      {item.has_data && item.variance_pct != null ? (
                        <span className={`text-xs font-medium ${
                          item.severity === 'CRITICAL' ? 'text-red-600' :
                          item.severity === 'WARNING' ? 'text-amber-600' :
                          'text-content-secondary'
                        }`}>
                          {item.variance_pct > 0 ? '+' : ''}{item.variance_pct}%
                        </span>
                      ) : (
                        <span className="text-xs text-content-muted">—</span>
                      )}
                    </td>
                    <td className="py-3 pl-4">
                      {item.has_data ? (
                        <VarianceBar
                          value={item.variance_pct}
                          severity={item.severity}
                          unit="%"
                        />
                      ) : (
                        <span className="text-xs text-content-muted">Insufficient data</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {/* ══════ Section 5: Intelligence Insights ══════ */}
      {data.insights.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base flex items-center gap-2">
              <Lightbulb className="h-4 w-4 text-brand-600" />
              Intelligence Insights
            </CardTitle>
          </CardHeader>
          <div className="space-y-3">
            {data.insights.map((insight, i) => (
              <InsightCard
                key={i}
                insight={insight}
                isExpanded={expandedInsight === i}
                onToggle={() => setExpandedInsight(expandedInsight === i ? null : i)}
              />
            ))}
          </div>
        </Card>
      )}

      {/* ══════ Section 6: Historical Comparisons ══════ */}
      {data.historical_comparisons.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base flex items-center gap-2">
              <History className="h-4 w-4 text-brand-600" />
              Historical Comparison
            </CardTitle>
          </CardHeader>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
            {data.historical_comparisons.map((comp, i) => (
              <div key={i} className="p-3 rounded-lg bg-surface-secondary border border-border">
                <p className="text-xs text-content-secondary mb-2">{comp.metric_label}</p>
                <div className="flex items-baseline gap-2">
                  <span className="text-lg font-bold text-content">
                    {comp.unit === '₹' ? `₹${comp.current_value?.toLocaleString('en-IN')}` :
                     comp.unit === '₹/km' ? `₹${comp.current_value?.toLocaleString('en-IN')}/km` :
                     `${comp.current_value?.toLocaleString('en-IN')} ${comp.unit}`}
                  </span>
                  {comp.variance_pct != null && (
                    <Badge
                      variant={comp.is_favorable ? 'success' : 'danger'}
                      size="sm"
                    >
                      {comp.variance_pct > 0 ? '+' : ''}{comp.variance_pct}%
                    </Badge>
                  )}
                </div>
                <p className="text-[11px] text-content-muted mt-1">
                  vs {comp.unit === '₹' ? `₹${comp.comparison_value?.toLocaleString('en-IN')}` :
                      comp.unit === '₹/km' ? `₹${comp.comparison_value?.toLocaleString('en-IN')}/km` :
                      `${comp.comparison_value?.toLocaleString('en-IN')} ${comp.unit}`} — {comp.comparison_label}
                </p>
              </div>
            ))}
          </div>
        </Card>
      )}

      {/* ══════ Section 7: Recommendations ══════ */}
      {data.recommendations.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base flex items-center gap-2">
              <CheckCircle className="h-4 w-4 text-brand-600" />
              Recommended Actions
            </CardTitle>
          </CardHeader>
          <div className="space-y-3">
            {data.recommendations.map((rec, i) => (
              <div key={i} className="flex items-start gap-3 p-3 rounded-lg border border-border hover:bg-surface-secondary transition-colors">
                <span className="flex items-center justify-center w-6 h-6 rounded-full bg-brand-100 text-brand-700 text-xs font-bold flex-shrink-0">
                  {rec.priority}
                </span>
                <div>
                  <p className="text-sm font-medium text-content">{rec.title}</p>
                  <p className="text-xs text-content-secondary mt-0.5">{rec.description}</p>
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}

      {/* ══════ Data Sources Footer ══════ */}
      <div className="flex items-center gap-2 text-[10px] text-content-muted pt-2">
        <FileText className="h-3 w-3" />
        <span>Data sources: {data.data_sources_used.join(', ')}</span>
        <span className="mx-1">•</span>
        <span>Data quality: {data.data_quality}</span>
      </div>
    </div>
  );
}


/* ═══════════════════════════════════════════════════════════════
   Sub-Components
   ═══════════════════════════════════════════════════════════════ */

function KPICard({ label, value, format, icon, color = 'gray' }) {
  const colorClasses = {
    blue: 'bg-blue-50 text-blue-600 border-blue-200',
    green: 'bg-green-50 text-green-600 border-green-200',
    red: 'bg-red-50 text-red-600 border-red-200',
    orange: 'bg-orange-50 text-orange-600 border-orange-200',
    purple: 'bg-purple-50 text-purple-600 border-purple-200',
    teal: 'bg-teal-50 text-teal-600 border-teal-200',
    gray: 'bg-gray-50 text-gray-600 border-gray-200',
  };

  const formatValue = () => {
    if (value == null) return '—';
    if (format === 'currency') return `₹${value.toLocaleString('en-IN')}`;
    if (format === 'percent') return `${value}%`;
    return value.toLocaleString('en-IN');
  };

  return (
    <div className={`rounded-xl border p-3 ${colorClasses[color]}`}>
      <div className="flex items-center gap-1.5 mb-1.5 opacity-80">
        {icon}
        <span className="text-[10px] font-medium uppercase tracking-wider">{label}</span>
      </div>
      <p className="text-lg font-bold leading-tight">
        {formatValue()}
      </p>
    </div>
  );
}


function InsightCard({ insight, isExpanded, onToggle }) {
  const severityConfig = {
    CRITICAL: {
      bg: 'bg-red-50',
      border: 'border-red-200',
      icon: <AlertTriangle className="h-4 w-4 text-red-500" />,
      badge: 'danger',
    },
    WARNING: {
      bg: 'bg-amber-50',
      border: 'border-amber-200',
      icon: <AlertTriangle className="h-4 w-4 text-amber-500" />,
      badge: 'warning',
    },
    INFO: {
      bg: 'bg-blue-50',
      border: 'border-blue-200',
      icon: <Info className="h-4 w-4 text-blue-500" />,
      badge: 'info',
    },
  };

  const config = severityConfig[insight.severity] || severityConfig.INFO;

  return (
    <div className={`rounded-lg border ${config.border} ${config.bg} overflow-hidden`}>
      <button
        className="w-full flex items-start gap-3 p-3 text-left"
        onClick={onToggle}
      >
        <span className="flex-shrink-0 mt-0.5">{config.icon}</span>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-sm font-medium text-content">{insight.title}</span>
            <Badge variant={config.badge} size="sm">{insight.severity}</Badge>
            {insight.impact_amount != null && (
              <span className="text-xs font-semibold text-red-600">
                ₹{insight.impact_amount.toLocaleString('en-IN')} impact
                {insight.is_estimate && ' (est.)'}
              </span>
            )}
          </div>
          <p className="text-xs text-content-secondary mt-1">{insight.description}</p>
        </div>
        <span className="flex-shrink-0 text-content-muted">
          {isExpanded ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
        </span>
      </button>

      {/* Evidence panel */}
      {isExpanded && insight.evidence && insight.evidence.length > 0 && (
        <div className="border-t border-border/50 px-3 py-2.5 space-y-1.5">
          <p className="text-[10px] font-semibold uppercase tracking-wider text-content-muted">Evidence</p>
          {insight.evidence.map((ev, i) => (
            <div key={i} className="flex items-start gap-2 text-xs">
              <FileText className="h-3 w-3 text-content-muted flex-shrink-0 mt-0.5" />
              <div>
                <span className="font-medium text-content">{ev.label}</span>
                {ev.detail && (
                  <span className="text-content-secondary ml-1">— {ev.detail}</span>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
