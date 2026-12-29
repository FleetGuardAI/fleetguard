import React, { useState, useEffect, useCallback, useRef } from 'react';
import { Card } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Loader } from '@/components/ui/Loader';
import { getLiveTripIntelligence } from '@/api/tripApi';
import { useFleetWebSocket } from '@/hooks/useFleetWebSocket';
import { Activity, AlertTriangle, TrendingDown, Clock, Route, IndianRupee, RefreshCw } from 'lucide-react';

export default function LiveTripHealthCard({ tripId, externalWsEvent = undefined }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState(null);
  const lastWsRefreshRef = useRef(0);

  const fetchLiveHealth = useCallback(async (isManual = false) => {
    if (isManual) setRefreshing(true);
    setError(null);
    try {
      const result = await getLiveTripIntelligence(tripId);
      setData(result);
    } catch (err) {
      setError(err?.message || 'Failed to load live health data.');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [tripId]);

  useFleetWebSocket(
    (msg) => {
      if (['location_update', 'trip_status_changed', 'obstruction_reported', 'route_deviation_updated'].includes(msg.type)) {
        const nowMs = Date.now();
        if (nowMs - lastWsRefreshRef.current > 5000) {
          lastWsRefreshRef.current = nowMs;
          fetchLiveHealth(false);
        }
      }
    },
    { enabled: Boolean(tripId) && externalWsEvent === undefined }
  );

  useEffect(() => {
    if (!externalWsEvent || !tripId) return;
    if (['location_update', 'trip_status_changed', 'obstruction_reported', 'route_deviation_updated'].includes(externalWsEvent.type)) {
      const nowMs = Date.now();
      if (nowMs - lastWsRefreshRef.current > 5000) {
        lastWsRefreshRef.current = nowMs;
        fetchLiveHealth(false);
      }
    }
  }, [externalWsEvent, tripId, fetchLiveHealth]);

  useEffect(() => {
    fetchLiveHealth(false);
    // Poll every 60 seconds for responsive live tracking
    const interval = setInterval(() => fetchLiveHealth(false), 60 * 1000);
    return () => clearInterval(interval);
  }, [fetchLiveHealth]);

  if (loading) {
    return (
      <Card className="animate-pulse flex items-center justify-center py-12">
        <Loader size="md" />
      </Card>
    );
  }

  if (error || !data) {
    return (
      <Card className="border border-amber-200 bg-amber-50/40 p-4 mt-6 flex items-center justify-between gap-4">
        <div className="flex items-center gap-2 text-sm text-amber-800">
          <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0" />
          <span>{error || 'Live trip health is temporarily unavailable.'}</span>
        </div>
        <Button size="sm" variant="outline" onClick={() => fetchLiveHealth(true)} loading={refreshing}>
          Retry
        </Button>
      </Card>
    );
  }

  // Determine styles based on health
  const isCritical = data.health_status === 'CRITICAL';
  const isAtRisk = data.health_status === 'AT_RISK';
  const headerBg = isCritical ? 'bg-red-500' : isAtRisk ? 'bg-amber-500' : 'bg-green-500';
  const headerText = 'text-white';

  return (
    <Card className="overflow-hidden border border-border mt-6">
      <div className={`${headerBg} ${headerText} px-4 py-3 flex items-center justify-between`}>
        <div className="flex items-center gap-2">
          <Activity className="h-5 w-5" />
          <h3 className="font-semibold tracking-wide">Live Trip Health</h3>
        </div>
        <div className="flex items-center gap-2">
          <span className="font-bold uppercase text-sm tracking-wider px-2 py-0.5 bg-white/20 rounded">
            {data.health_status.replace('_', ' ')}
          </span>
          <button
            type="button"
            onClick={() => fetchLiveHealth(true)}
            disabled={refreshing}
            title="Refresh Live Health"
            className="p-1 rounded bg-white/15 hover:bg-white/25 transition-colors disabled:opacity-50"
          >
            <RefreshCw className={`h-4 w-4 ${refreshing ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </div>
      
      <div className="p-4 space-y-5">
        {!data.snapshot_available && (
          <div className="text-sm text-amber-600 bg-amber-50 dark:bg-amber-900/20 p-2 rounded">
            Pre-trip snapshot unavailable. Live health calculations are limited.
          </div>
        )}

        {/* Profit Projection */}
        {data.expected_profit !== null && (
          <div className="bg-surface-elevated rounded-lg p-4 border border-border">
            <h4 className="text-xs font-semibold text-content-secondary uppercase mb-3 flex items-center gap-1.5">
              <IndianRupee className="h-4 w-4" /> Projected Economics
            </h4>
            
            <div className="grid grid-cols-2 gap-4">
              <div>
                <div className="text-sm text-content-secondary">Expected Profit</div>
                <div className="font-medium text-lg">₹{data.expected_profit.toLocaleString()}</div>
              </div>
              
              <div>
                <div className="text-sm text-content-secondary">Current Projection</div>
                <div className={`font-bold text-lg ${data.profit_erosion > 0 ? 'text-red-500' : 'text-green-500'}`}>
                  ₹{data.projected_profit?.toLocaleString() || '---'}
                </div>
              </div>
            </div>
            
            {data.profit_erosion > 0 && (
              <div className="mt-3 pt-3 border-t border-border flex items-center justify-between">
                <div className="text-sm text-red-500 flex items-center gap-1">
                  <TrendingDown className="h-4 w-4" /> Profit Erosion
                </div>
                <div className="font-medium text-red-500">
                  -₹{data.profit_erosion.toLocaleString()} ({data.profit_erosion_pct?.toFixed(1)}%)
                </div>
              </div>
            )}
          </div>
        )}

        {/* Live Deviations */}
        {data.deviations.length > 0 && (
          <div>
            <h4 className="text-xs font-semibold text-content-secondary uppercase mb-3 flex items-center gap-1.5">
              <AlertTriangle className="h-4 w-4" /> Active Deviations
            </h4>
            <div className="space-y-2">
              {data.deviations.map((dev, idx) => (
                <div key={idx} className={`p-3 rounded border text-sm flex justify-between items-start ${
                  dev.severity === 'CRITICAL' ? 'bg-red-500/10 border-red-500/20 text-red-700 dark:text-red-400' : 
                  'bg-amber-500/10 border-amber-500/20 text-amber-700 dark:text-amber-400'
                }`}>
                  <div>
                    <span className="font-semibold mr-2">{dev.metric}:</span>
                    <span>{dev.description}</span>
                  </div>
                  <span className="font-bold">{dev.variance_pct > 0 ? '+' : ''}{dev.variance_pct?.toFixed(1)}%</span>
                </div>
              ))}
            </div>
          </div>
        )}
        
        {/* Progress Stats */}
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 pt-2 border-t border-border">
            <div>
              <div className="flex items-center gap-1.5 text-xs text-content-secondary mb-1">
                <Clock className="h-3.5 w-3.5" /> Elapsed Time
              </div>
              <div className="font-medium text-content">{data.elapsed_hours?.toFixed(1) || '--'} hrs</div>
              {data.estimated_remaining_hours != null && (
                <div className="text-xs text-content-muted mt-0.5">{data.estimated_remaining_hours.toFixed(1)} hrs left est.</div>
              )}
            </div>

            <div>
              <div className="flex items-center gap-1.5 text-xs text-content-secondary mb-1">
                <Route className="h-3.5 w-3.5" /> Route Progress
              </div>
              <div className="font-medium text-content">
                {data.actual_distance != null ? `${data.actual_distance.toFixed(0)} km` : '--'}
                {data.expected_distance != null ? ` / ${data.expected_distance.toFixed(0)} km` : ''}
              </div>
              {data.actual_distance != null && data.expected_distance > 0 && (
                <div className="text-xs text-content-muted mt-0.5">
                  {Math.min(100, Math.round((data.actual_distance / data.expected_distance) * 100))}% completed
                </div>
              )}
            </div>
            
            <div>
              <div className="flex items-center gap-1.5 text-xs text-content-secondary mb-1">
                <IndianRupee className="h-3.5 w-3.5" /> Approved Cost So Far
              </div>
              <div className="font-medium text-content">₹{data.actual_cost_so_far?.toLocaleString('en-IN') || '0'}</div>
              {data.projected_total_cost != null && (
                <div className="text-xs text-content-muted mt-0.5">₹{data.projected_total_cost.toLocaleString('en-IN')} total est.</div>
              )}
            </div>
        </div>

        {/* Context Warnings (e.g. pending expenses awaiting review) */}
        {data.warnings && data.warnings.length > 0 && (
          <div className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded p-2.5 space-y-1">
            {data.warnings.map((w, i) => (
              <div key={i} className="flex items-start gap-1.5">
                <AlertTriangle className="h-3.5 w-3.5 text-amber-600 shrink-0 mt-0.5" />
                <span>{w}</span>
              </div>
            ))}
          </div>
        )}

      </div>
    </Card>
  );
}
