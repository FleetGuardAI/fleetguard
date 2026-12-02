import React from 'react';
import { Navigate } from 'react-router-dom';
import { useAuth } from '@/context/AuthContext';
import { Loader } from '@/components/ui/Loader';
import AccessDenied from './AccessDenied';

export function PermissionGuard({ anyOf = [], requireAll = [], children }) {
  const { user, loading, can, canAny } = useAuth();

  if (loading) {
    return (
      <div className="flex items-center justify-center py-24 min-h-[320px]">
        <Loader size="lg" />
      </div>
    );
  }

  if (!user || user.role === 'DRIVER' || user.user_type === 'DRIVER') {
    return <Navigate to="/login" replace />;
  }

  const hasAny = anyOf.length === 0 || canAny(anyOf);
  const hasAll = requireAll.length === 0 || requireAll.every((p) => can(p));

  if (!hasAny || !hasAll) {
    return (
      <AccessDenied
        requiredPermissions={[...anyOf, ...requireAll]}
      />
    );
  }

  return children;
}

export default PermissionGuard;
