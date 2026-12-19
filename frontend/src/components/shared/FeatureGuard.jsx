import React from 'react';
import { useSubscription } from '@/context/SubscriptionContext';
import { LockedFeatureScreen } from './LockedFeatureScreen';

/**
 * Subscription entitlement route guard.
 * Used alongside RBAC PermissionGuard so BOTH company subscription AND user role permissions must allow access.
 */
export function FeatureGuard({ feature, children, fallback = null }) {
  const { hasFeature } = useSubscription();
  if (!feature || hasFeature(feature)) {
    return children;
  }
  return fallback || <LockedFeatureScreen featureCode={feature} />;
}

export default FeatureGuard;
