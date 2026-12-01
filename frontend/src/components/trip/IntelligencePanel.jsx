import React, { useState, useMemo } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { 
  TrendingUp, TrendingDown, AlertTriangle, CheckCircle, 
  ShieldAlert, Activity, DollarSign, Route, Truck, User, Info, ShieldCheck, Layers,
  Sliders, History
} from 'lucide-react';
import { Card } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { cn } from '@/utils/cn';
import { CostBreakdownBar } from '@/pages/trips/IntelligenceCharts';

export function IntelligencePanel({ intelligence, isLoading, error, benchmark = null, onApplyQuote = null }) {
  const [dieselDelta, setDieselDelta] = useState(0);
  const [mileageDelta, setMileageDelta] = useState(0);
  const [detentionDays, setDetentionDays] = useState(0);

  const simMetrics = useMemo(() => {
    if (!intelligence || !intelligence.expected_total_cost) return null;
    const assump = intelligence.assumptions || [];
    const baseKmpl = assump.find((a) => a.metric === 'Fuel Efficiency')?.value || 4.0;
    const basePrice = assump.find((a) => a.metric === 'Fuel Price')?.value || 100.0;
    const baseLiters = intelligence.expected_fuel_liters || 0;
    const baseFuelCost = intelligence.expected_fuel_cost || 0;
    const distKm = intelligence.expected_distance || (baseLiters * baseKmpl);
    const effKmpl = Math.max(1.0, baseKmpl + mileageDelta);
    const effPrice = Math.max(10.0, basePrice + dieselDelta);
    const newLiters = distKm > 0 ? distKm / effKmpl : baseLiters;
    const newFuelCost = newLiters * effPrice;
    const extraDetentionCost = detentionDays * 1500;
    const otherCost = Math.max(0, intelligence.expected_total_cost - baseFuelCost);
    const simCost = otherCost + newFuelCost + extraDetentionCost;
    const rev = intelligence.expected_revenue;
    const simProfit = rev != null ? rev - simCost : null;
    const simMargin = rev && rev > 0 ? (simProfit / rev) * 100 : null;
    const breakeven = simCost;
    const target10 = simCost / 0.90;
    const take15 = simCost / 0.85;
    return { simCost, simProfit, simMargin, breakeven, target10, take15, effKmpl, effPrice };
  }, [intelligence, dieselDelta, mileageDelta, detentionDays]);
  if (isLoading) {
    return (
      <Card className="p-6 border-brand-200 bg-brand-50/50 animate-pulse">
        <div className="h-6 w-1/3 bg-brand-200 rounded mb-4" />
        <div className="space-y-3">
          <div className="h-4 w-full bg-brand-100 rounded" />
          <div className="h-4 w-5/6 bg-brand-100 rounded" />
          <div className="h-4 w-4/6 bg-brand-100 rounded" />
        </div>
      </Card>
    );
  }

  if (error) {
    return (
      <Card className="p-8 border-dashed border-2 border-red-200 bg-red-50 flex flex-col items-center justify-center text-center h-full min-h-[400px]">
        <AlertTriangle className="w-12 h-12 text-red-400 mb-4" />
        <h3 className="text-lg font-semibold text-red-900 mb-2">Evaluation Failed</h3>
        <p className="text-sm text-red-700 max-w-xs">{error}</p>
      </Card>
    );
  }

  if (!intelligence) {
    return (
      <Card className="p-8 border-dashed border-2 border-border bg-background-elevated flex flex-col items-center justify-center text-center h-full min-h-[400px]">
        <Activity className="w-12 h-12 text-content-muted mb-4 opacity-50" />
        <h3 className="text-lg font-semibold text-content mb-2">Awaiting Route Data</h3>
        <p className="text-sm text-content-muted max-w-xs">
          Enter pickup and destination to calculate distance and begin intelligence evaluation.
        </p>
      </Card>
    );
  }

  const {
    recommendation,
    recommendation_reasons = [],
    risk_level,
    risk_factors = [],
    expected_profit,
    expected_margin_pct,
    expected_total_cost,
    expected_revenue,
    minimum_recommended_freight,
    has_backhaul_scheduled,
    estimated_empty_return_cost,
    round_trip_breakeven_freight,
    cost_breakdown = [],
    vehicle_suitability,
    driver_suitability,
    cargo_suitability,
    qualification_suitability,
    assumptions = [],
    warnings = [],
    confidence_level
  } = intelligence;

  const isTake = recommendation === 'TAKE';
  const isReview = recommendation === 'REVIEW';
  const isAvoid = recommendation === 'AVOID';

  return (
    <div className="space-y-6">
      {/* 1. Main Recommendation Banner */}
      <motion.div 
        initial={{ opacity: 0, y: -10 }}
        animate={{ opacity: 1, y: 0 }}
        className={cn(
          "rounded-2xl p-6 border shadow-sm relative overflow-hidden",
          isTake ? "bg-emerald-50 border-emerald-200 text-emerald-900" :
          isReview ? "bg-amber-50 border-amber-200 text-amber-900" :
          "bg-rose-50 border-rose-200 text-rose-900"
        )}
      >
        <div className="absolute right-0 top-0 opacity-10 pointer-events-none transform translate-x-1/4 -translate-y-1/4">
          {isTake ? <CheckCircle className="w-48 h-48" /> : 
           isReview ? <AlertTriangle className="w-48 h-48" /> : 
           <ShieldAlert className="w-48 h-48" />}
        </div>
        
        <div className="relative z-10">
          <div className="flex items-center gap-3 mb-2">
            {isTake ? <CheckCircle className="w-6 h-6 text-emerald-600" /> : 
             isReview ? <AlertTriangle className="w-6 h-6 text-amber-600" /> : 
             <ShieldAlert className="w-6 h-6 text-rose-600" />}
            <h2 className="text-2xl font-bold tracking-tight">
              {isTake ? "Recommended to Take" : 
               isReview ? "Requires Manual Review" : 
               "Avoid This Trip"}
            </h2>
          </div>
          <p className={cn(
            "text-sm max-w-md",
            isTake ? "text-emerald-700" : isReview ? "text-amber-700" : "text-rose-700"
          )}>
            Based on {confidence_level === 'INSUFFICIENT' ? 'limited inputs' : 'FleetGuard intelligence'}, this trip presents a <span className="font-semibold">{risk_level}</span> operational risk.
          </p>
          {minimum_recommended_freight != null && (
            <div className="mt-3 inline-flex items-center gap-2 px-3 py-1 rounded-lg bg-white/70 border border-black/10 text-xs font-medium">
              <span>Min Recommended Quote (Target Margin):</span>
              <span className="font-bold">₹{Math.round(minimum_recommended_freight).toLocaleString('en-IN')}</span>
            </div>
          )}
        </div>
      </motion.div>

      {/* 2. Warnings (Missing Data) */}
      <AnimatePresence>
        {warnings.length > 0 && (
          <motion.div 
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            className="bg-blue-50/50 border border-blue-100 rounded-xl p-4 text-sm text-blue-800 space-y-2"
          >
            <div className="flex items-center gap-2 font-medium text-blue-900 mb-2">
              <Info className="w-4 h-4" />
              Progressive Evaluation
            </div>
            <ul className="list-disc list-inside space-y-1 text-blue-700">
              {warnings.map((w, i) => <li key={i}>{w}</li>)}
            </ul>
          </motion.div>
        )}
      </AnimatePresence>

      {/* 3. Financial Summary */}
      {expected_total_cost > 0 && (
        <Card className="p-6">
          <h3 className="text-sm font-medium text-content-muted mb-4 uppercase tracking-wider flex items-center gap-2">
            <DollarSign className="w-4 h-4" /> Financial Projections
          </h3>
          
          <div className="grid grid-cols-3 gap-4 mb-6">
            <div className="bg-background rounded-lg p-4 border border-border">
              <p className="text-xs text-content-muted mb-1">Expected Cost</p>
              <p className="text-xl font-bold text-content">₹{expected_total_cost.toLocaleString()}</p>
            </div>
            
            <div className="bg-background rounded-lg p-4 border border-border">
              <p className="text-xs text-content-muted mb-1">Expected Profit</p>
              <p className={cn(
                "text-xl font-bold",
                expected_profit > 0 ? "text-emerald-600" : 
                expected_profit < 0 ? "text-rose-600" : "text-content"
              )}>
                {expected_profit !== null ? `₹${expected_profit.toLocaleString()}` : '—'}
              </p>
            </div>
            
            <div className="bg-background rounded-lg p-4 border border-border">
              <p className="text-xs text-content-muted mb-1">Margin</p>
              <div className="flex items-center gap-2">
                <p className={cn(
                  "text-xl font-bold",
                  expected_margin_pct >= 15 ? "text-emerald-600" : 
                  expected_margin_pct >= 5 ? "text-amber-600" : 
                  expected_margin_pct !== null ? "text-rose-600" : "text-content"
                )}>
                  {expected_margin_pct !== null ? `${expected_margin_pct.toFixed(1)}%` : '—'}
                </p>
                {expected_margin_pct !== null && (
                  expected_margin_pct >= 15 ? <TrendingUp className="w-4 h-4 text-emerald-600" /> :
                  expected_margin_pct < 5 ? <TrendingDown className="w-4 h-4 text-rose-600" /> : null
                )}
              </div>
            </div>
          </div>

          {cost_breakdown.length > 0 && (
            <div className="pt-4 border-t border-border">
              <CostBreakdownBar items={cost_breakdown} revenue={expected_revenue} />
            </div>
          )}

          {has_backhaul_scheduled === false && estimated_empty_return_cost != null && (
            <div className="mt-4 p-3 rounded-lg bg-amber-50/70 border border-amber-200 text-xs text-amber-900 flex flex-wrap items-center justify-between gap-2">
              <div>
                <span className="font-semibold block">Unpaired Empty-Return Risk</span>
                <span className="text-amber-700">
                  No follow-on return load scheduled near destination (+₹{Math.round(estimated_empty_return_cost).toLocaleString('en-IN')} est. empty deadhead).
                </span>
              </div>
              {round_trip_breakeven_freight != null && (
                <div className="text-right shrink-0">
                  <span className="text-[10px] uppercase tracking-wider text-amber-700 block">Round-Trip Breakeven</span>
                  <span className="font-bold text-sm">₹{Math.round(round_trip_breakeven_freight).toLocaleString('en-IN')}</span>
                </div>
              )}
            </div>
          )}
        </Card>
      )}

      {/* 3.5 Freight Pricing & Margin Simulator */}
      {simMetrics && (
        <Card className="p-5 space-y-4">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-xs font-semibold text-content-muted uppercase tracking-wider flex items-center gap-2">
              <Sliders className="w-4 h-4 text-brand-600" /> Freight Pricing &amp; What-If Simulator
            </h3>
            {(dieselDelta !== 0 || mileageDelta !== 0 || detentionDays !== 0) && (
              <button
                type="button"
                className="text-xs text-brand-600 hover:underline font-medium"
                onClick={() => {
                  setDieselDelta(0);
                  setMileageDelta(0);
                  setDetentionDays(0);
                }}
              >
                Reset
              </button>
            )}
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
            <div className="p-2.5 rounded-lg border border-border bg-surface-secondary space-y-1">
              <div className="flex justify-between font-medium">
                <span>Diesel Δ (₹/L)</span>
                <span>{dieselDelta >= 0 ? `+₹${dieselDelta}` : `-₹${Math.abs(dieselDelta)}`} (₹{simMetrics.effPrice.toFixed(0)})</span>
              </div>
              <input
                type="range" min="-10" max="15" step="1"
                value={dieselDelta}
                onChange={(e) => setDieselDelta(Number(e.target.value))}
                className="w-full accent-brand-600"
              />
            </div>
            <div className="p-2.5 rounded-lg border border-border bg-surface-secondary space-y-1">
              <div className="flex justify-between font-medium">
                <span>Mileage Δ (km/L)</span>
                <span>{mileageDelta >= 0 ? `+${mileageDelta}` : mileageDelta} ({simMetrics.effKmpl.toFixed(1)} km/L)</span>
              </div>
              <input
                type="range" min="-1.5" max="2" step="0.5"
                value={mileageDelta}
                onChange={(e) => setMileageDelta(Number(e.target.value))}
                className="w-full accent-brand-600"
              />
            </div>
            <div className="p-2.5 rounded-lg border border-border bg-surface-secondary space-y-1">
              <div className="flex justify-between font-medium">
                <span>Detention Days</span>
                <span>+{detentionDays} day(s)</span>
              </div>
              <input
                type="range" min="0" max="3" step="1"
                value={detentionDays}
                onChange={(e) => setDetentionDays(Number(e.target.value))}
                className="w-full accent-brand-600"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
            <div className="p-2.5 rounded-lg border border-border bg-background">
              <span className="text-content-muted block">Simulated Cost</span>
              <span className="font-bold text-content">₹{Math.round(simMetrics.simCost).toLocaleString('en-IN')}</span>
              {simMetrics.simMargin != null && (
                <span className={cn("block text-[10px] font-semibold", simMetrics.simMargin >= 15 ? "text-emerald-600" : simMetrics.simMargin >= 5 ? "text-amber-600" : "text-rose-600")}>
                  {simMetrics.simMargin.toFixed(1)}% margin
                </span>
              )}
            </div>
            <button
              type="button"
              onClick={() => onApplyQuote && onApplyQuote(simMetrics.breakeven)}
              className="p-2.5 rounded-lg border border-border bg-background hover:border-brand-400 text-left transition-colors"
            >
              <span className="text-content-muted block">Break-Even (0%)</span>
              <span className="font-bold text-content">₹{Math.round(simMetrics.breakeven).toLocaleString('en-IN')}</span>
              {onApplyQuote && <span className="block text-[10px] text-brand-600">Apply quote →</span>}
            </button>
            <button
              type="button"
              onClick={() => onApplyQuote && onApplyQuote(simMetrics.target10)}
              className="p-2.5 rounded-lg border border-border bg-background hover:border-brand-400 text-left transition-colors"
            >
              <span className="text-content-muted block">Target Quote (10%)</span>
              <span className="font-bold text-content">₹{Math.round(simMetrics.target10).toLocaleString('en-IN')}</span>
              {onApplyQuote && <span className="block text-[10px] text-brand-600">Apply quote →</span>}
            </button>
            <button
              type="button"
              onClick={() => onApplyQuote && onApplyQuote(simMetrics.take15)}
              className="p-2.5 rounded-lg border border-emerald-200 bg-emerald-50/40 hover:border-emerald-400 text-left transition-colors"
            >
              <span className="text-emerald-700 block">Strong Quote (15%)</span>
              <span className="font-bold text-emerald-900">₹{Math.round(simMetrics.take15).toLocaleString('en-IN')}</span>
              {onApplyQuote && <span className="block text-[10px] text-emerald-700">Apply quote →</span>}
            </button>
          </div>
        </Card>
      )}

      {/* 3.6 Historical Corridor Benchmark */}
      {benchmark && benchmark.sample_trips > 0 && (
        <Card className="p-5 space-y-3 border-teal-500/20 bg-teal-50/20">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex items-center gap-2 font-semibold text-content">
              <History className="w-4 h-4 text-teal-600" />
              Lane Benchmark ({benchmark.sample_trips} past trips within {benchmark.radius_km} km)
            </div>
            <div className="flex items-center gap-3 text-content-secondary">
              {benchmark.avg_margin_pct != null && <span>Avg Margin: <strong>{benchmark.avg_margin_pct}%</strong></span>}
              {benchmark.avg_duration_hours != null && <span>Avg Transit: <strong>{benchmark.avg_duration_hours}h</strong></span>}
              <span>Detention Risk: <strong>{benchmark.detention_rate_pct}%</strong></span>
            </div>
          </div>
          {benchmark.top_vehicles?.length > 0 && (
            <div className="flex flex-wrap gap-2 text-[11px]">
              {benchmark.top_vehicles.map((v) => (
                <span key={v.vehicle_id} className="px-2 py-1 rounded bg-white border border-border">
                  Best Truck: <strong className="font-mono">{v.registration_number}</strong>
                  {v.avg_margin_pct != null ? ` (${v.avg_margin_pct}% margin)` : ''}
                </span>
              ))}
            </div>
          )}
        </Card>
      )}

      {/* 4. Feasibility & Factors */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {/* Suitability Cards */}
        {vehicle_suitability && (
          <Card className={cn(
            "p-5 border-l-4",
            vehicle_suitability.status === 'SUITABLE' ? "border-l-emerald-500" :
            vehicle_suitability.status === 'UNSUITABLE' ? "border-l-rose-500" : "border-l-amber-500"
          )}>
            <div className="flex items-center gap-2 mb-3">
              <Truck className="w-5 h-5 text-content-muted" />
              <h4 className="font-semibold text-content">Vehicle Suitability</h4>
              <Badge variant={
                vehicle_suitability.status === 'SUITABLE' ? 'success' :
                vehicle_suitability.status === 'UNSUITABLE' ? 'error' : 'warning'
              } className="ml-auto">{vehicle_suitability.status}</Badge>
            </div>
            <ul className="space-y-2 text-sm text-content-muted">
              {vehicle_suitability.reasons.map((r, i) => (
                <li key={i} className="flex items-start gap-2">
                  <span className="mt-1 w-1.5 h-1.5 rounded-full bg-border shrink-0" />
                  <span>{r}</span>
                </li>
              ))}
            </ul>
          </Card>
        )}

        {driver_suitability && (
          <Card className={cn(
            "p-5 border-l-4",
            driver_suitability.status === 'SUITABLE' ? "border-l-emerald-500" :
            driver_suitability.status === 'UNSUITABLE' ? "border-l-rose-500" : "border-l-amber-500"
          )}>
            <div className="flex items-center gap-2 mb-3">
              <User className="w-5 h-5 text-content-muted" />
              <h4 className="font-semibold text-content">Driver Suitability</h4>
              <Badge variant={
                driver_suitability.status === 'SUITABLE' ? 'success' :
                driver_suitability.status === 'UNSUITABLE' ? 'error' : 'warning'
              } className="ml-auto">{driver_suitability.status}</Badge>
            </div>
            <ul className="space-y-2 text-sm text-content-muted">
              {driver_suitability.reasons.map((r, i) => (
                <li key={i} className="flex items-start gap-2">
                  <span className="mt-1 w-1.5 h-1.5 rounded-full bg-border shrink-0" />
                  <span>{r}</span>
                </li>
              ))}
            </ul>
          </Card>
        )}

        {cargo_suitability && (
          <Card className={cn(
            "p-5 border-l-4",
            cargo_suitability.status === 'SUITABLE' ? "border-l-emerald-500" :
            cargo_suitability.status === 'UNSUITABLE' ? "border-l-rose-500" : "border-l-amber-500"
          )}>
            <div className="flex items-center gap-2 mb-3">
              <Layers className="w-5 h-5 text-content-muted" />
              <h4 className="font-semibold text-content">Cargo Compatibility</h4>
              <Badge variant={
                cargo_suitability.status === 'SUITABLE' ? 'success' :
                cargo_suitability.status === 'UNSUITABLE' ? 'error' : 'warning'
              } className="ml-auto">{cargo_suitability.status}</Badge>
            </div>
            <ul className="space-y-2 text-sm text-content-muted">
              {cargo_suitability.reasons.map((r, i) => (
                <li key={i} className="flex items-start gap-2">
                  <span className="mt-1 w-1.5 h-1.5 rounded-full bg-border shrink-0" />
                  <span>{r}</span>
                </li>
              ))}
            </ul>
          </Card>
        )}

        {qualification_suitability && (
          <Card className={cn(
            "p-5 border-l-4",
            qualification_suitability.status === 'SUITABLE' ? "border-l-emerald-500" :
            qualification_suitability.status === 'UNSUITABLE' ? "border-l-rose-500" : "border-l-amber-500"
          )}>
            <div className="flex items-center gap-2 mb-3">
              <ShieldCheck className="w-5 h-5 text-content-muted" />
              <h4 className="font-semibold text-content">Driver Qualifications</h4>
              <Badge variant={
                qualification_suitability.status === 'SUITABLE' ? 'success' :
                qualification_suitability.status === 'UNSUITABLE' ? 'error' : 'warning'
              } className="ml-auto">{qualification_suitability.status}</Badge>
            </div>
            <ul className="space-y-2 text-sm text-content-muted">
              {qualification_suitability.reasons.map((r, i) => (
                <li key={i} className="flex items-start gap-2">
                  <span className="mt-1 w-1.5 h-1.5 rounded-full bg-border shrink-0" />
                  <span>{r}</span>
                </li>
              ))}
            </ul>
          </Card>
        )}
      </div>

      {/* Risk Factors & Assumptions */}
      {(risk_factors.length > 0 || assumptions.length > 0) && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {risk_factors.length > 0 && (
            <Card className="p-5">
              <h3 className="text-xs font-semibold text-content-muted mb-3 uppercase tracking-wider">
                Identified Risk Factors
              </h3>
              <div className="space-y-2.5">
                {risk_factors.map((rf, i) => (
                  <div key={i} className="p-2.5 rounded-lg bg-surface-secondary border border-border text-xs">
                    <div className="flex items-center justify-between gap-2 mb-1">
                      <span className="font-semibold text-content">{rf.factor}</span>
                      <Badge variant={rf.severity === 'HIGH' ? 'error' : rf.severity === 'MEDIUM' ? 'warning' : 'neutral'} size="sm">
                        {rf.severity}
                      </Badge>
                    </div>
                    <p className="text-content-secondary">{rf.description}</p>
                  </div>
                ))}
              </div>
            </Card>
          )}

          {assumptions.length > 0 && (
            <Card className="p-5">
              <h3 className="text-xs font-semibold text-content-muted mb-3 uppercase tracking-wider">
                Model Baselines & Assumptions
              </h3>
              <div className="space-y-2">
                {assumptions.map((a, i) => (
                  <div key={i} className="flex items-center justify-between text-xs py-1.5 border-b border-border/50 last:border-0">
                    <div>
                      <span className="font-medium text-content">{a.metric}</span>
                      <span className="block text-[10px] text-content-muted">
                        Source: {a.source.replace(/_/g, ' ')}{a.sample_size ? ` (${a.sample_size} trips)` : ''}
                      </span>
                    </div>
                    <div className="text-right">
                      <span className="font-semibold text-content">{a.value} {a.unit}</span>
                      <span className="block text-[10px] text-content-muted">{a.confidence} conf.</span>
                    </div>
                  </div>
                ))}
              </div>
            </Card>
          )}
        </div>
      )}

      {/* Decision Factors */}
      {recommendation_reasons.length > 0 && (
        <Card className="p-6">
          <h3 className="text-sm font-medium text-content-muted mb-4 uppercase tracking-wider">
            Decision Factors
          </h3>
          <div className="space-y-3">
            {recommendation_reasons.map((r, i) => (
              <div key={i} className="flex items-start gap-3 p-3 rounded-lg bg-background border border-border">
                {r.factor_type === 'positive' ? (
                  <CheckCircle className="w-5 h-5 text-emerald-500 shrink-0 mt-0.5" />
                ) : (
                  <AlertTriangle className="w-5 h-5 text-rose-500 shrink-0 mt-0.5" />
                )}
                <p className="text-sm text-content">{r.description}</p>
              </div>
            ))}
          </div>
        </Card>
      )}

    </div>
  );
}
