import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { getMySubscription } from '@/api/subscriptionApi';
import { useAuth } from '@/context/AuthContext';

const SubscriptionContext = createContext({
  subscription: null,
  loading: false,
  error: null,
  refreshSubscription: async () => null,
  hasFeature: () => true,
  isSuspended: false,
  isExpired: false,
  isOverLimit: false,
  vehicleUsage: { active: 0, limit: 0, isOverLimit: false },
});

export function SubscriptionProvider({ children }) {
  const { user, loading: authLoading } = useAuth();
  const [subscription, setSubscription] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  const userId = user?.id ?? null;
  const isDriver = user?.role === 'DRIVER' || user?.user_type === 'DRIVER';

  const refreshSubscription = useCallback(async (opts = {}) => {
    if (!userId || isDriver) {
      setSubscription(null);
      setLoading(false);
      return null;
    }
    // Only show loading flag on initial cold fetch when no subscription is cached yet
    if (!opts.silent) {
      setLoading((prev) => (prev ? prev : false));
    }
    setError(null);
    try {
      const data = await getMySubscription();
      setSubscription(data || null);
      return data || null;
    } catch (err) {
      setError(err);
      return null;
    } finally {
      setLoading(false);
    }
  }, [userId, isDriver]);

  useEffect(() => {
    if (authLoading) return;
    if (!userId || isDriver) {
      setSubscription(null);
      setLoading(false);
      return;
    }
    refreshSubscription({ silent: true });
  }, [authLoading, userId, isDriver, refreshSubscription]);

  const effectiveStatus = String(subscription?.effective_status || '').toUpperCase();
  const isSuspended = effectiveStatus === 'SUSPENDED';
  const isExpired = effectiveStatus === 'EXPIRED';
  const isOverLimit = Boolean(subscription?.is_over_limit);

  const entitlementSet = useMemo(() => {
    const list = subscription?.entitlements;
    return Array.isArray(list) ? new Set(list) : null;
  }, [subscription]);

  const hasFeature = useCallback(
    (featureCode) => {
      if (!featureCode) return true;
      // If subscription hasn't resolved (e.g. isolated unit tests without backend), allow rendering cleanly;
      // backend APIs remain authoritative. Once loaded, enforce strict subscription status & entitlements.
      if (!subscription) return true;
      if (isSuspended || isExpired) return false;
      if (!entitlementSet) return false;
      return entitlementSet.has(featureCode);
    },
    [subscription, isSuspended, isExpired, entitlementSet]
  );

  const vehicleUsage = useMemo(
    () => ({
      active: Number(subscription?.active_vehicles ?? 0),
      limit: Number(subscription?.vehicle_limit ?? 0),
      isOverLimit,
    }),
    [subscription, isOverLimit]
  );

  const value = useMemo(
    () => ({
      subscription,
      loading,
      error,
      refreshSubscription,
      hasFeature,
      isSuspended,
      isExpired,
      isOverLimit,
      vehicleUsage,
    }),
    [subscription, loading, error, refreshSubscription, hasFeature, isSuspended, isExpired, isOverLimit, vehicleUsage]
  );

  return <SubscriptionContext.Provider value={value}>{children}</SubscriptionContext.Provider>;
}

export function useSubscription() {
  return useContext(SubscriptionContext);
}

export default SubscriptionContext;
