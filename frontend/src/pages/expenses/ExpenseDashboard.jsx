import React, { useState, useEffect, useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Plus, Eye, Check, X, ShieldAlert, Award, FileText,
  AlertTriangle, PieChart as PieIcon, RefreshCw, CreditCard,
  AlertCircle, DollarSign, TrendingUp, Filter, CheckCircle2,
  Clock, XCircle, ArrowUpRight, HelpCircle, ExternalLink
} from 'lucide-react';
import {
  getExpenses, approveExpense, rejectExpense,
  requestExpenseCorrection, recordExpensePayment, getExpenseAnalytics
} from '@/api/expenseApi';
import { Table } from '@/components/ui/Table';
import { Button } from '@/components/ui/Button';
import { Card, CardHeader, CardTitle } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { SearchBox } from '@/components/shared/SearchBox';
import { Pagination } from '@/components/ui/Pagination';
import { SkeletonTable } from '@/components/ui/Skeleton';
import { ErrorState } from '@/components/shared/ErrorState';
import { EmptyState } from '@/components/shared/EmptyState';
import { useToast } from '@/components/ui/Toast';
import { usePagination } from '@/hooks/usePagination';
import { Modal } from '@/components/ui/Modal';
import { useOwnerWebSocket } from '@/hooks/useOwnerWebSocket';
import { KhataSubNav } from '@/components/shared/WorkspaceSubNav';
import { cn } from '@/utils/cn';

export default function ExpenseDashboard() {
  const navigate = useNavigate();
  const { success, error, info } = useToast();

  const [activeTab, setActiveTab] = useState('claims'); // 'claims' | 'analytics'
  const [expenses, setExpenses] = useState([]);
  const [analytics, setAnalytics] = useState(null);
  const [loading, setLoading] = useState(true);
  const [analyticsLoading, setAnalyticsLoading] = useState(false);
  const [err, setErr] = useState(null);

  // Filters
  const [search, setSearch] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('ALL');
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [paymentFilter, setPaymentFilter] = useState('ALL');

  // Modals & Action States
  const [receiptModalOpen, setReceiptModalOpen] = useState(false);
  const [selectedExpense, setSelectedExpense] = useState(null);
  const [actionLoading, setActionLoading] = useState(false);

  // Approve Modal State (supports partial approved amount & notes)
  const [approveModalOpen, setApproveModalOpen] = useState(false);
  const [approveTarget, setApproveTarget] = useState(null);
  const [approvedAmountInput, setApprovedAmountInput] = useState('');
  const [reviewerNotesInput, setReviewerNotesInput] = useState('');

  // Reject Modal State (mandatory reason)
  const [rejectModalOpen, setRejectModalOpen] = useState(false);
  const [rejectTargetId, setRejectTargetId] = useState(null);
  const [rejectionReason, setRejectionReason] = useState('');

  // Correction Modal State (mandatory notes)
  const [correctionModalOpen, setCorrectionModalOpen] = useState(false);
  const [correctionTargetId, setCorrectionTargetId] = useState(null);
  const [correctionNotes, setCorrectionNotes] = useState('');

  // Payment Modal State
  const [paymentModalOpen, setPaymentModalOpen] = useState(false);
  const [paymentTarget, setPaymentTarget] = useState(null);
  const [paymentReference, setPaymentReference] = useState('');
  const [paymentMethod, setPaymentMethod] = useState('BANK_TRANSFER');
  const [paymentNotes, setPaymentNotes] = useState('');

  // Load Data
  const loadExpenses = async () => {
    setLoading(true);
    setErr(null);
    try {
      const data = await getExpenses({
        search,
        category: categoryFilter,
        status: statusFilter,
        payment_status: paymentFilter,
      });
      setExpenses(data);
    } catch (e) {
      setErr(e);
      error('Load Error', 'Failed to retrieve expense claims.');
    } finally {
      setLoading(false);
    }
  };

  const loadAnalytics = async () => {
    setAnalyticsLoading(true);
    try {
      const data = await getExpenseAnalytics();
      setAnalytics(data);
    } catch (e) {
      console.warn('Failed to load expense analytics:', e);
    } finally {
      setAnalyticsLoading(false);
    }
  };

  useEffect(() => {
    loadExpenses();
    loadAnalytics();
  }, [search, categoryFilter, statusFilter, paymentFilter]);

  useOwnerWebSocket((msg) => {
    if (msg?.type && msg.type.startsWith('expense_')) {
      loadExpenses();
      loadAnalytics();
    }
  });

  // Derived KPI calculations backed by canonical backend analytics keys
  const kpis = useMemo(() => {
    const totalClaims = analytics?.total_claims_count ?? expenses.length;
    const totalClaimedAmount = analytics?.total_claimed ?? analytics?.total_claimed_amount ?? expenses.reduce((s, e) => s + (e.amount || 0), 0);
    const pendingClaims = analytics?.pending_count ?? analytics?.pending_claims_count ??
      expenses.filter(e => ['SUBMITTED', 'PENDING_REVIEW', 'UNDER_REVIEW', 'PENDING'].includes(e.status)).length;
    const approvedClaims = analytics?.approved_count ?? analytics?.approved_claims_count ??
      expenses.filter(e => e.status === 'APPROVED').length;
    const rejectedClaims = analytics?.rejected_count ?? analytics?.rejected_claims_count ??
      expenses.filter(e => e.status === 'REJECTED').length;
    const totalApprovedAmount = analytics?.total_approved ?? analytics?.total_approved_amount ??
      expenses.filter(e => e.status === 'APPROVED').reduce((s, e) => s + (e.approved_amount || e.amount || 0), 0);
    const totalOutstanding = analytics?.total_outstanding_payments ?? analytics?.total_outstanding_amount ??
      expenses.filter(e => e.status === 'APPROVED' && e.payment_status !== 'PAID' && e.payment_status !== 'REIMBURSED')
        .reduce((s, e) => s + (e.approved_amount || e.amount || 0), 0);

    return {
      totalClaims,
      totalClaimedAmount,
      pendingClaims,
      approvedClaims,
      rejectedClaims,
      totalApprovedAmount,
      totalOutstanding,
    };
  }, [analytics, expenses]);

  // Pagination
  const {
    page,
    pageSize,
    totalPages,
    startIndex,
    endIndex,
    goToPage,
    changePageSize
  } = usePagination({ totalItems: expenses.length, initialPageSize: 10 });

  const paginatedExpenses = expenses.slice(startIndex, endIndex);

  // Workflow Handlers
  const openApproveDialog = (expense) => {
    setApproveTarget(expense);
    setApprovedAmountInput(expense.approved_amount || expense.amount || '');
    setReviewerNotesInput('');
    setApproveModalOpen(true);
  };

  const handleConfirmApprove = async () => {
    if (!approveTarget) return;
    setActionLoading(true);
    try {
      const parsedAmount = approvedAmountInput !== '' ? Number(approvedAmountInput) : null;
      const updated = await approveExpense(approveTarget.id, parsedAmount, reviewerNotesInput);
      setExpenses(prev => prev.map(e => e.id === approveTarget.id ? updated : e));
      success('Claim Approved', `Claim #${approveTarget.business_id || approveTarget.id} approved for ₹${(updated.approved_amount || updated.amount).toLocaleString()}.`);
      if (selectedExpense && selectedExpense.id === approveTarget.id) {
        setSelectedExpense(updated);
      }
      setApproveModalOpen(false);
      setApproveTarget(null);
      loadAnalytics();
    } catch (e) {
      error('Approval Failed', e.message || 'Failed to approve claim.');
    } finally {
      setActionLoading(false);
    }
  };

  const openRejectDialog = (id) => {
    setRejectTargetId(id);
    setRejectionReason('');
    setRejectModalOpen(true);
  };

  const handleConfirmReject = async () => {
    if (!rejectionReason.trim()) {
      error('Reason Required', 'Please provide a clear reason for rejecting this claim.');
      return;
    }
    setActionLoading(true);
    try {
      const updated = await rejectExpense(rejectTargetId, rejectionReason.trim());
      setExpenses(prev => prev.map(e => e.id === rejectTargetId ? updated : e));
      info('Claim Rejected', `Rejected claim #${rejectTargetId}.`);
      if (selectedExpense && selectedExpense.id === rejectTargetId) {
        setSelectedExpense(updated);
      }
      setRejectModalOpen(false);
      setRejectTargetId(null);
      setRejectionReason('');
      loadAnalytics();
    } catch (e) {
      error('Action Failed', e.message || 'Failed to reject claim.');
    } finally {
      setActionLoading(false);
    }
  };

  const openCorrectionDialog = (id) => {
    setCorrectionTargetId(id);
    setCorrectionNotes('');
    setCorrectionModalOpen(true);
  };

  const handleConfirmCorrection = async () => {
    if (!correctionNotes.trim()) {
      error('Correction Notes Required', 'Please detail what information or receipt correction is required.');
      return;
    }
    setActionLoading(true);
    try {
      const updated = await requestExpenseCorrection(correctionTargetId, correctionNotes.trim());
      setExpenses(prev => prev.map(e => e.id === correctionTargetId ? updated : e));
      info('Correction Requested', `Requested updates from driver on claim #${correctionTargetId}.`);
      if (selectedExpense && selectedExpense.id === correctionTargetId) {
        setSelectedExpense(updated);
      }
      setCorrectionModalOpen(false);
      setCorrectionTargetId(null);
      setCorrectionNotes('');
      loadAnalytics();
    } catch (e) {
      error('Action Failed', e.message || 'Failed to request correction.');
    } finally {
      setActionLoading(false);
    }
  };

  const openPaymentDialog = (expense) => {
    setPaymentTarget(expense);
    setPaymentReference(`PAY-${Date.now().toString().slice(-6)}`);
    setPaymentMethod('BANK_TRANSFER');
    setPaymentNotes('');
    setPaymentModalOpen(true);
  };

  const handleConfirmPayment = async () => {
    if (!paymentTarget) return;
    setActionLoading(true);
    try {
      const updated = await recordExpensePayment(paymentTarget.id, {
        payment_reference: paymentReference,
        payment_method: paymentMethod,
        payment_notes: paymentNotes,
        payment_status: 'PAID',
      });
      setExpenses(prev => prev.map(e => e.id === paymentTarget.id ? updated : e));
      success('Payment Recorded', `Recorded payment for claim #${paymentTarget.business_id || paymentTarget.id}.`);
      if (selectedExpense && selectedExpense.id === paymentTarget.id) {
        setSelectedExpense(updated);
      }
      setPaymentModalOpen(false);
      setPaymentTarget(null);
      loadAnalytics();
    } catch (e) {
      error('Payment Failed', e.message || 'Failed to record payment.');
    } finally {
      setActionLoading(false);
    }
  };

  const handleViewReceipt = (expense) => {
    setSelectedExpense(expense);
    setReceiptModalOpen(true);
  };

  const getCategoryConfig = (category) => {
    const cat = (category || 'MISCELLANEOUS').toUpperCase();
    switch (cat) {
      case 'FUEL':
        return { label: 'Fuel Filling', badgeClass: 'bg-amber-100 text-amber-800 border-amber-200' };
      case 'MAINTENANCE':
      case 'REPAIR':
        return { label: 'Maintenance & Repair', badgeClass: 'bg-blue-100 text-blue-800 border-blue-200' };
      case 'TOLL':
        return { label: 'Tolls & FASTag', badgeClass: 'bg-purple-100 text-purple-800 border-purple-200' };
      case 'PARKING':
        return { label: 'Parking Fees', badgeClass: 'bg-cyan-100 text-cyan-800 border-cyan-200' };
      case 'FINE':
      case 'CHALLAN':
        return { label: 'Fine / Challan', badgeClass: 'bg-rose-100 text-rose-800 border-rose-200' };
      case 'FOOD':
      case 'ALLOWANCE':
      case 'DRIVER_ALLOWANCE':
        return { label: 'Driver Allowance', badgeClass: 'bg-emerald-100 text-emerald-800 border-emerald-200' };
      case 'ACCOMMODATION':
        return { label: 'Lodging / Hotel', badgeClass: 'bg-indigo-100 text-indigo-800 border-indigo-200' };
      default:
        return { label: 'Miscellaneous', badgeClass: 'bg-slate-100 text-slate-800 border-slate-200' };
    }
  };

  const getStatusBadge = (status) => {
    const s = (status || 'SUBMITTED').toUpperCase();
    switch (s) {
      case 'APPROVED':
        return <Badge variant="success" dot>Approved</Badge>;
      case 'REJECTED':
        return <Badge variant="danger" dot>Rejected</Badge>;
      case 'ACTION_REQUIRED':
      case 'CORRECTION_REQUESTED':
        return <Badge variant="warning" dot>Correction Needed</Badge>;
      case 'UNDER_REVIEW':
        return <Badge variant="info" dot>Under Review</Badge>;
      case 'SUBMITTED':
      case 'PENDING_REVIEW':
      case 'PENDING':
      default:
        return <Badge variant="warning" dot>Pending Review</Badge>;
    }
  };

  const getPaymentBadge = (status) => {
    const s = (status || 'UNPAID').toUpperCase();
    switch (s) {
      case 'PAID':
        return <span className="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-semibold bg-emerald-100 text-emerald-800">Paid</span>;
      case 'REIMBURSED':
        return <span className="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-semibold bg-teal-100 text-teal-800">Reimbursed</span>;
      case 'PARTIALLY_PAID':
        return <span className="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-semibold bg-blue-100 text-blue-800">Partial</span>;
      case 'PAYMENT_PENDING':
        return <span className="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-semibold bg-amber-100 text-amber-800">Processing</span>;
      case 'UNPAID':
      default:
        return <span className="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-medium bg-slate-100 text-slate-600">Unpaid</span>;
    }
  };

  const columns = [
    {
      key: 'id',
      label: 'Claim ID',
      render: (item) => (
        <div>
          <span className="font-mono text-xs font-bold text-content block">
            {item.business_id || `#${item.id}`}
          </span>
          <span className="text-[10px] text-content-secondary">
            {item.date ? new Date(item.date).toLocaleDateString('en-IN', { day: '2-digit', month: 'short' }) : 'N/A'}
          </span>
        </div>
      )
    },
    {
      key: 'truck_plate',
      label: 'Vehicle',
      render: (item) => (
        <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-mono font-medium bg-slate-100 text-slate-800">
          {item.truck_plate || item.vehicle_plate || 'Unassigned'}
        </span>
      )
    },
    {
      key: 'driver_name',
      label: 'Driver',
      render: (item) => (
        <span className="text-xs font-medium text-content block truncate max-w-[120px]">
          {item.driver_name || 'Fleet Driver'}
        </span>
      )
    },
    {
      key: 'category',
      label: 'Category',
      render: (item) => {
        const config = getCategoryConfig(item.category);
        return (
          <span className={cn("inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium border", config.badgeClass)}>
            {config.label}
          </span>
        );
      }
    },
    {
      key: 'title',
      label: 'Title / Description',
      render: (item) => (
        <div className="max-w-[180px]">
          <span className="text-xs font-semibold text-content block truncate" title={item.title}>
            {item.title}
          </span>
          {item.description && item.description !== item.title && (
            <span className="text-[11px] text-content-secondary block truncate" title={item.description}>
              {item.description}
            </span>
          )}
        </div>
      )
    },
    {
      key: 'amount',
      label: 'Claimed Cost',
      render: (item) => (
        <div>
          <span className="font-bold text-sm text-content">₹{Number(item.amount || 0).toLocaleString('en-IN')}</span>
          {item.approved_amount && item.status === 'APPROVED' && item.approved_amount !== item.amount && (
            <span className="text-[10px] text-emerald-600 block font-medium">
              Approved: ₹{Number(item.approved_amount).toLocaleString('en-IN')}
            </span>
          )}
        </div>
      )
    },
    {
      key: 'verification_status',
      label: 'Verification',
      render: (item) => {
        const v = (item.verification_status || 'UNVERIFIED').toUpperCase();
        if (v === 'AI_VERIFIED') {
          return (
            <span className="inline-flex items-center gap-1 text-[11px] font-medium text-emerald-700 bg-emerald-50 px-2 py-0.5 rounded">
              <CheckCircle2 className="h-3 w-3" /> AI Pass
            </span>
          );
        }
        if (v === 'FLAGGED' || item.ai_risk === 'High' || item.ai_risk === 'Critical') {
          return (
            <span className="inline-flex items-center gap-1 text-[11px] font-medium text-rose-700 bg-rose-50 px-2 py-0.5 rounded">
              <AlertTriangle className="h-3 w-3" /> Flagged
            </span>
          );
        }
        return (
          <span className="text-[11px] text-slate-500 font-medium">
            {item.receipt_url ? 'Receipt Ok' : 'Manual'}
          </span>
        );
      }
    },
    {
      key: 'status',
      label: 'Approval',
      render: (item) => (
        <div>
          {getStatusBadge(item.status)}
          {item.status === 'REJECTED' && item.rejection_reason && (
            <span className="text-[10px] text-rose-600 max-w-[120px] truncate block mt-0.5" title={item.rejection_reason}>
              {item.rejection_reason}
            </span>
          )}
        </div>
      )
    },
    {
      key: 'payment_status',
      label: 'Payment',
      render: (item) => getPaymentBadge(item.payment_status)
    },
    {
      key: 'actions',
      label: 'Actions',
      className: 'text-right',
      render: (item) => {
        const s = (item.status || 'SUBMITTED').toUpperCase();
        const p = (item.payment_status || 'UNPAID').toUpperCase();
        const isPending = ['SUBMITTED', 'PENDING_REVIEW', 'UNDER_REVIEW', 'PENDING'].includes(s);
        const isApprovedUnpaid = s === 'APPROVED' && p !== 'PAID' && p !== 'REIMBURSED';

        return (
          <div className="flex justify-end gap-1" onClick={(e) => e.stopPropagation()}>
            <Button
              variant="ghost"
              size="sm"
              icon={<Eye className="h-4 w-4 text-slate-600" />}
              onClick={() => handleViewReceipt(item)}
              title="View Claim Details & Receipt"
            />
            {isPending && (
              <>
                <Button
                  variant="ghost"
                  size="sm"
                  className="text-emerald-600 hover:bg-emerald-50"
                  icon={<Check className="h-4 w-4" />}
                  onClick={() => openApproveDialog(item)}
                  disabled={actionLoading}
                  title="Approve Claim"
                />
                <Button
                  variant="ghost"
                  size="sm"
                  className="text-rose-500 hover:bg-rose-50"
                  icon={<X className="h-4 w-4" />}
                  onClick={() => openRejectDialog(item.id)}
                  disabled={actionLoading}
                  title="Reject Claim"
                />
              </>
            )}
            {isApprovedUnpaid && (
              <Button
                variant="ghost"
                size="sm"
                className="text-emerald-700 hover:bg-emerald-50"
                icon={<CreditCard className="h-4 w-4" />}
                onClick={() => openPaymentDialog(item)}
                disabled={actionLoading}
                title="Record Payment"
              />
            )}
          </div>
        );
      }
    }
  ];

  return (
    <div className="space-y-6 font-v2">
      <KhataSubNav />
      {/* Top Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-[#1C1F22]">Expense Management</h1>
          <p className="text-sm text-content-secondary mt-0.5">
            Audit driver expense logs, OCR verified receipts, multi-stage approval workflows, and financial settlements.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <Button
            variant="outline"
            icon={<RefreshCw className={cn("h-4 w-4", loading && "animate-spin")} />}
            onClick={() => { loadExpenses(); loadAnalytics(); }}
            disabled={loading}
          >
            Refresh
          </Button>
          <Button
            variant="primary"
            icon={<Plus className="h-4 w-4" />}
            onClick={() => navigate('/dashboard/expenses/new')}
          >
            Add Expense
          </Button>
        </div>
      </div>

      {/* 6 High-Impact KPI Metric Cards */}
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3.5">
        <Card className="p-3.5 border-l-4 border-l-blue-500 bg-white shadow-sm">
          <span className="text-[11px] font-semibold text-content-secondary uppercase tracking-wider block">Total Claims</span>
          <div className="mt-1 flex items-baseline justify-between">
            <span className="text-2xl font-extrabold text-content">{kpis.totalClaims}</span>
            <span className="text-[11px] text-slate-500">₹{(kpis.totalClaimedAmount / 1000).toFixed(1)}k</span>
          </div>
        </Card>

        <Card className="p-3.5 border-l-4 border-l-amber-500 bg-white shadow-sm">
          <span className="text-[11px] font-semibold text-amber-700 uppercase tracking-wider block">Pending Review</span>
          <div className="mt-1 flex items-baseline justify-between">
            <span className="text-2xl font-extrabold text-amber-700">{kpis.pendingClaims}</span>
            <span className="text-[11px] text-amber-600 font-medium">Awaiting</span>
          </div>
        </Card>

        <Card className="p-3.5 border-l-4 border-l-emerald-500 bg-white shadow-sm">
          <span className="text-[11px] font-semibold text-emerald-700 uppercase tracking-wider block">Approved Claims</span>
          <div className="mt-1 flex items-baseline justify-between">
            <span className="text-2xl font-extrabold text-emerald-700">{kpis.approvedClaims}</span>
            <CheckCircle2 className="h-4 w-4 text-emerald-500" />
          </div>
        </Card>

        <Card className="p-3.5 border-l-4 border-l-rose-500 bg-white shadow-sm">
          <span className="text-[11px] font-semibold text-rose-700 uppercase tracking-wider block">Rejected Claims</span>
          <div className="mt-1 flex items-baseline justify-between">
            <span className="text-2xl font-extrabold text-rose-700">{kpis.rejectedClaims}</span>
            <XCircle className="h-4 w-4 text-rose-500" />
          </div>
        </Card>

        <Card className="p-3.5 border-l-4 border-l-green-600 bg-white shadow-sm">
          <span className="text-[11px] font-semibold text-green-700 uppercase tracking-wider block">Approved Amount</span>
          <div className="mt-1">
            <span className="text-xl font-extrabold text-green-800">₹{kpis.totalApprovedAmount.toLocaleString('en-IN')}</span>
          </div>
        </Card>

        <Card className="p-3.5 border-l-4 border-l-purple-500 bg-white shadow-sm">
          <span className="text-[11px] font-semibold text-purple-700 uppercase tracking-wider block">Outstanding Due</span>
          <div className="mt-1">
            <span className="text-xl font-extrabold text-purple-800">₹{kpis.totalOutstanding.toLocaleString('en-IN')}</span>
          </div>
        </Card>
      </div>

      {/* Tabs */}
      <div className="flex border-b border-border gap-2 overflow-x-auto pb-px">
        <button
          onClick={() => setActiveTab('claims')}
          className={cn(
            "px-4 py-2 text-sm font-semibold border-b-2 transition-all whitespace-nowrap",
            activeTab === 'claims'
              ? "border-brand-600 text-brand-600"
              : "border-transparent text-content-secondary hover:text-content"
          )}
        >
          Expense Claims Directory
        </button>
        <button
          onClick={() => setActiveTab('analytics')}
          className={cn(
            "px-4 py-2 text-sm font-semibold border-b-2 transition-all whitespace-nowrap",
            activeTab === 'analytics'
              ? "border-brand-600 text-brand-600"
              : "border-transparent text-content-secondary hover:text-content"
          )}
        >
          Expense Category Analytics
        </button>
      </div>

      {activeTab === 'claims' ? (
        <div className="space-y-6">
          {/* Filters Toolbar */}
          <Card className="p-4 flex flex-col md:flex-row gap-4 items-center justify-between">
            <SearchBox
              value={search}
              onChange={setSearch}
              placeholder="Search plate, driver, claim ID, or keyword..."
              className="w-full md:max-w-xs"
            />
            <div className="flex flex-wrap gap-2 w-full md:w-auto">
              <select
                value={categoryFilter}
                onChange={(e) => setCategoryFilter(e.target.value)}
                className="h-10 px-3 border border-border bg-surface text-content text-sm rounded-lg focus:outline-none"
              >
                <option value="ALL">All Categories</option>
                <option value="FUEL">Fuel Fills</option>
                <option value="MAINTENANCE">Maintenance & Repairs</option>
                <option value="TOLL">Tolls & FASTag</option>
                <option value="PARKING">Parking Fees</option>
                <option value="FINE">Fines / Challan</option>
                <option value="FOOD">Driver Food / Allowance</option>
                <option value="ACCOMMODATION">Lodging / Hotels</option>
                <option value="MISCELLANEOUS">Miscellaneous</option>
              </select>

              <select
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="h-10 px-3 border border-border bg-surface text-content text-sm rounded-lg focus:outline-none"
              >
                <option value="ALL">All Approval Statuses</option>
                <option value="PENDING_REVIEW">Pending Review</option>
                <option value="APPROVED">Approved</option>
                <option value="REJECTED">Rejected</option>
                <option value="ACTION_REQUIRED">Correction Needed</option>
              </select>

              <select
                value={paymentFilter}
                onChange={(e) => setPaymentFilter(e.target.value)}
                className="h-10 px-3 border border-border bg-surface text-content text-sm rounded-lg focus:outline-none"
              >
                <option value="ALL">All Payment States</option>
                <option value="UNPAID">Unpaid</option>
                <option value="PAYMENT_PENDING">Payment Pending</option>
                <option value="PAID">Paid</option>
                <option value="REIMBURSED">Reimbursed</option>
              </select>
            </div>
          </Card>

          {/* Claims Table */}
          <Card padding="none" className="overflow-hidden">
            {loading ? (
              <div className="p-6">
                <SkeletonTable rows={5} cols={9} />
              </div>
            ) : err ? (
              <ErrorState
                title="Failed to Load Expenses"
                message={err.message || 'An error occurred loading claims.'}
                onRetry={loadExpenses}
              />
            ) : expenses.length === 0 ? (
              <EmptyState
                title="No Expense Claims Found"
                description="There are no claims matching your current search and filter criteria."
                actionLabel="Create Claim"
                onAction={() => navigate('/dashboard/expenses/new')}
              />
            ) : (
              <>
                <Table
                  columns={columns}
                  data={paginatedExpenses}
                  keyExtractor={(item) => item.id}
                  onRowClick={(item) => handleViewReceipt(item)}
                />
                <div className="border-t border-border px-6">
                  <Pagination
                    page={page}
                    totalPages={totalPages}
                    pageSize={pageSize}
                    totalItems={expenses.length}
                    onPageChange={goToPage}
                    onPageSizeChange={changePageSize}
                  />
                </div>
              </>
            )}
          </Card>
        </div>
      ) : (
        /* Analytics Tab */
        <div className="space-y-6">
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            {/* Category Distributions Breakdown */}
            <Card className="lg:col-span-2 space-y-6 p-6">
              <CardHeader className="p-0">
                <CardTitle className="text-base flex items-center justify-between">
                  <span className="flex items-center gap-2">
                    <PieIcon className="h-5 w-5 text-brand-600" />
                    Authoritative Category Expense Breakdown
                  </span>
                  <span className="text-xs font-normal text-content-secondary">
                    Total: ₹{kpis.totalClaimedAmount.toLocaleString('en-IN')}
                  </span>
                </CardTitle>
              </CardHeader>

              <div className="space-y-4">
                {(analytics?.category_breakdown || analytics?.category_breakdowns || []).length > 0 ? (
                  (analytics?.category_breakdown || analytics?.category_breakdowns || []).map((cat, idx) => {
                    const cfg = getCategoryConfig(cat.category);
                    return (
                      <div key={idx} className="space-y-1.5 text-sm">
                        <div className="flex justify-between items-center">
                          <span className="font-semibold text-content">{cfg.label}</span>
                          <div className="text-right">
                            <span className="font-bold text-content">₹{Number(cat.total_amount ?? cat.total_claimed ?? 0).toLocaleString('en-IN')}</span>
                            <span className="text-content-secondary text-xs ml-2">
                              ({Number(cat.percentage ?? cat.percentage_of_total ?? 0).toFixed(1)}% • {cat.claim_count ?? cat.count ?? 0} claims)
                            </span>
                          </div>
                        </div>
                        <div className="w-full bg-slate-100 h-2.5 rounded-full overflow-hidden">
                          <div
                            className={cn(
                              "h-full transition-all duration-300",
                              cat.category === 'FUEL' ? 'bg-amber-500' :
                              cat.category === 'MAINTENANCE' ? 'bg-blue-500' :
                              cat.category === 'TOLL' ? 'bg-purple-500' :
                              cat.category === 'PARKING' ? 'bg-cyan-500' :
                              cat.category === 'FINE' ? 'bg-rose-500' :
                              cat.category === 'FOOD' ? 'bg-emerald-500' : 'bg-slate-500'
                            )}
                            style={{ width: `${Math.min(100, Math.max(0, Number(cat.percentage ?? cat.percentage_of_total ?? 0)))}%` }}
                          />
                        </div>
                      </div>
                    );
                  })
                ) : (
                  <div className="py-8 text-center text-content-secondary text-sm">
                    No expense data available to aggregate. Submit claims to populate category charts.
                  </div>
                )}
              </div>
            </Card>

            {/* Financial Reconciliation Summary */}
            <Card className="lg:col-span-1 flex flex-col justify-between p-6">
              <div>
                <CardHeader className="p-0 mb-4">
                  <CardTitle className="text-xs font-bold text-content-secondary uppercase tracking-wider">
                    Settlement Status
                  </CardTitle>
                </CardHeader>
                <div className="space-y-3">
                  <div className="flex justify-between items-center py-2 border-b border-border">
                    <span className="text-sm text-content-secondary">Total Approved</span>
                    <span className="text-base font-bold text-emerald-700">₹{kpis.totalApprovedAmount.toLocaleString('en-IN')}</span>
                  </div>
                  <div className="flex justify-between items-center py-2 border-b border-border">
                    <span className="text-sm text-content-secondary">Paid / Settled</span>
                    <span className="text-base font-bold text-content">
                      ₹{Number(analytics?.total_paid_amount || (kpis.totalApprovedAmount - kpis.totalOutstanding)).toLocaleString('en-IN')}
                    </span>
                  </div>
                  <div className="flex justify-between items-center py-2 border-b border-border">
                    <span className="text-sm text-content-secondary">Pending Payout</span>
                    <span className="text-base font-bold text-purple-700">₹{kpis.totalOutstanding.toLocaleString('en-IN')}</span>
                  </div>
                </div>
              </div>

              <div className="mt-6 p-3 bg-brand-50/60 border border-brand-200/60 rounded-xl">
                <div className="flex items-start gap-2">
                  <CheckCircle2 className="h-4 w-4 text-brand-600 mt-0.5 flex-shrink-0" />
                  <p className="text-xs text-brand-900 leading-relaxed">
                    <strong>Zero Double-Counting:</strong> Approved expenses are recorded into company financials with strict transactional idempotency.
                  </p>
                </div>
              </div>
            </Card>
          </div>
        </div>
      )}

      {/* ── View Claim & Receipt Modal ────────────────────────────────────── */}
      <Modal
        open={receiptModalOpen}
        onClose={() => setReceiptModalOpen(false)}
        title={`Expense Claim #${selectedExpense?.business_id || selectedExpense?.id}`}
        description="Audit claim submission details, receipt verification, and review trail."
        closable
        footer={
          selectedExpense && (
            <div className="flex items-center justify-between w-full">
              <div>
                {selectedExpense.status === 'APPROVED' && selectedExpense.payment_status !== 'PAID' && (
                  <Button
                    variant="outline"
                    className="text-emerald-700 border-emerald-300 hover:bg-emerald-50"
                    icon={<CreditCard className="h-4 w-4" />}
                    onClick={() => { setReceiptModalOpen(false); openPaymentDialog(selectedExpense); }}
                  >
                    Record Payment
                  </Button>
                )}
              </div>
              <div className="flex items-center gap-2">
                {['SUBMITTED', 'PENDING_REVIEW', 'UNDER_REVIEW', 'PENDING'].includes(selectedExpense.status) && (
                  <>
                    <Button
                      variant="outline"
                      className="text-purple-600 border-purple-200 hover:bg-purple-50"
                      onClick={() => { setReceiptModalOpen(false); openCorrectionDialog(selectedExpense.id); }}
                    >
                      Request Correction
                    </Button>
                    <Button
                      variant="outline"
                      className="text-rose-600 border-rose-200 hover:bg-rose-50"
                      onClick={() => { setReceiptModalOpen(false); openRejectDialog(selectedExpense.id); }}
                    >
                      Reject Claim
                    </Button>
                    <Button
                      variant="primary"
                      onClick={() => { setReceiptModalOpen(false); openApproveDialog(selectedExpense); }}
                    >
                      Approve Claim
                    </Button>
                  </>
                )}
              </div>
            </div>
          )
        }
      >
        {selectedExpense && (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            {/* Visual Receipt */}
            <div className="space-y-2">
              <span className="text-xs font-bold text-content-secondary block uppercase">Uploaded Receipt</span>
              {selectedExpense.receipt_url ? (
                <div className="border border-border rounded-xl overflow-hidden shadow-sm bg-slate-900 flex flex-col items-center justify-center relative group min-h-[260px]">
                  <img
                    src={selectedExpense.receipt_url}
                    alt="Receipt Bill"
                    className="w-full max-h-[360px] object-contain"
                  />
                  <a
                    href={selectedExpense.receipt_url}
                    target="_blank"
                    rel="noreferrer"
                    className="absolute bottom-2 right-2 px-2.5 py-1 bg-black/70 hover:bg-black text-white text-xs rounded-md flex items-center gap-1 opacity-90"
                  >
                    <ExternalLink className="h-3 w-3" /> Full Size
                  </a>
                </div>
              ) : (
                <div className="border border-dashed border-border rounded-xl min-h-[240px] bg-slate-50 flex flex-col items-center justify-center text-center p-4 text-content-secondary">
                  <FileText className="h-10 w-10 text-content-muted mb-2" />
                  <span className="text-xs font-semibold">No Receipt Attachment</span>
                  <span className="text-[10px] text-content-muted mt-0.5">Submitted without a physical receipt scan.</span>
                </div>
              )}
            </div>

            {/* Audit Details */}
            <div className="space-y-4">
              <div className="p-3.5 bg-slate-50 border border-slate-200 rounded-xl space-y-2">
                <span className="text-xs font-bold text-content-secondary block uppercase">Claim Particulars</span>
                <div className="text-sm space-y-1.5">
                  <div className="flex justify-between">
                    <span className="text-content-secondary">Claim ID:</span>
                    <span className="font-mono font-bold text-content">{selectedExpense.business_id || `#${selectedExpense.id}`}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-content-secondary">Vehicle:</span>
                    <span className="font-semibold text-content">{selectedExpense.truck_plate || selectedExpense.vehicle_plate || 'Unassigned'}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-content-secondary">Driver:</span>
                    <span className="font-semibold text-content">{selectedExpense.driver_name || 'Fleet Driver'}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-content-secondary">Category:</span>
                    <span className="font-medium text-content">{getCategoryConfig(selectedExpense.category).label}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-content-secondary">Claim Amount:</span>
                    <span className="font-bold text-content text-base">₹{Number(selectedExpense.amount || 0).toLocaleString('en-IN')}</span>
                  </div>
                  {selectedExpense.approved_amount && selectedExpense.status === 'APPROVED' && (
                    <div className="flex justify-between">
                      <span className="text-content-secondary">Approved Amount:</span>
                      <span className="font-bold text-emerald-700 text-base">₹{Number(selectedExpense.approved_amount).toLocaleString('en-IN')}</span>
                    </div>
                  )}
                  <div className="flex justify-between items-center pt-1 border-t border-slate-200">
                    <span className="text-content-secondary">Approval Status:</span>
                    <div>{getStatusBadge(selectedExpense.status)}</div>
                  </div>
                  <div className="flex justify-between items-center">
                    <span className="text-content-secondary">Payment Status:</span>
                    <div>{getPaymentBadge(selectedExpense.payment_status)}</div>
                  </div>
                </div>
              </div>

              {/* Review Decision Banner */}
              {selectedExpense.rejection_reason && (
                <div className="p-3 bg-rose-50 border border-rose-200 rounded-xl space-y-1">
                  <span className="text-xs font-bold text-rose-800 block uppercase">Rejection Reason</span>
                  <p className="text-xs text-rose-900">{selectedExpense.rejection_reason}</p>
                </div>
              )}

              {selectedExpense.reviewer_notes && selectedExpense.status === 'APPROVED' && (
                <div className="p-3 bg-emerald-50 border border-emerald-200 rounded-xl space-y-1">
                  <span className="text-xs font-bold text-emerald-800 block uppercase">Reviewer Remarks</span>
                  <p className="text-xs text-emerald-900">{selectedExpense.reviewer_notes}</p>
                </div>
              )}
            </div>
          </div>
        )}
      </Modal>

      {/* ── Approve Modal (Partial Amount & Notes) ─────────────────────────── */}
      <Modal
        open={approveModalOpen}
        onClose={() => { setApproveModalOpen(false); setApproveTarget(null); }}
        title="Approve Expense Claim"
        description="Verify or adjust the approved amount. This will lock the claim and generate financial expense records."
        closable
        footer={
          <>
            <Button
              variant="outline"
              onClick={() => { setApproveModalOpen(false); setApproveTarget(null); }}
              disabled={actionLoading}
            >
              Cancel
            </Button>
            <Button
              variant="primary"
              className="bg-emerald-600 hover:bg-emerald-700"
              onClick={handleConfirmApprove}
              loading={actionLoading}
            >
              Confirm Approval
            </Button>
          </>
        }
      >
        {approveTarget && (
          <div className="space-y-4">
            <div className="p-3 bg-slate-50 rounded-lg text-sm flex justify-between items-center">
              <div>
                <span className="text-content-secondary block text-xs">Original Claimed Amount</span>
                <span className="font-bold text-base text-content">₹{Number(approveTarget.amount || 0).toLocaleString('en-IN')}</span>
              </div>
              <div className="text-right">
                <span className="text-content-secondary block text-xs">Category</span>
                <span className="font-semibold">{getCategoryConfig(approveTarget.category).label}</span>
              </div>
            </div>

            <div>
              <label className="block text-sm font-semibold text-content mb-1">
                Approved Amount (INR) *
              </label>
              <input
                type="number"
                min="0"
                step="0.01"
                className="w-full h-10 px-3 border border-border bg-surface text-content text-sm rounded-lg focus:outline-none focus:ring-2 focus:ring-brand-500"
                value={approvedAmountInput}
                onChange={(e) => setApprovedAmountInput(e.target.value)}
                placeholder="Approved Amount in ₹"
              />
              <span className="text-[11px] text-content-secondary mt-1 block">
                Adjust this amount if approving partial expense or deducting unauthorized items.
              </span>
            </div>

            <div>
              <label className="block text-sm font-semibold text-content mb-1">
                Reviewer Notes (Optional)
              </label>
              <textarea
                className="w-full h-20 p-2.5 border border-border bg-surface text-content text-sm rounded-lg focus:outline-none focus:ring-2 focus:ring-brand-500 resize-none"
                placeholder="e.g. Approved per fuel receipt rate benchmark of ₹98.50/L..."
                value={reviewerNotesInput}
                onChange={(e) => setReviewerNotesInput(e.target.value)}
                maxLength={500}
              />
            </div>
          </div>
        )}
      </Modal>

      {/* ── Reject Modal (Mandatory Reason) ──────────────────────────────── */}
      <Modal
        open={rejectModalOpen}
        onClose={() => { setRejectModalOpen(false); setRejectTargetId(null); setRejectionReason(''); }}
        title="Reject Expense Claim"
        description="Provide a clear, mandatory reason for rejecting this claim. This will be transmitted directly to the driver's mobile app."
        closable
        footer={
          <>
            <Button
              variant="outline"
              onClick={() => { setRejectModalOpen(false); setRejectTargetId(null); setRejectionReason(''); }}
              disabled={actionLoading}
            >
              Cancel
            </Button>
            <Button
              variant="primary"
              className="bg-rose-600 hover:bg-rose-700"
              onClick={handleConfirmReject}
              loading={actionLoading}
              disabled={!rejectionReason.trim()}
            >
              Confirm Rejection
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <label className="block text-sm font-semibold text-content">Rejection Reason *</label>
          <textarea
            className="w-full h-24 p-3 border border-border bg-surface text-content text-sm rounded-lg focus:outline-none focus:ring-2 focus:ring-brand-500 resize-none"
            placeholder="e.g. Receipt unreadable, duplicate fuel slip, or exceeds company meal allowance..."
            value={rejectionReason}
            onChange={(e) => setRejectionReason(e.target.value)}
            maxLength={1000}
          />
          <p className="text-xs text-content-secondary">{rejectionReason.length}/1000 characters</p>
        </div>
      </Modal>

      {/* ── Correction Modal (Mandatory Notes) ───────────────────────────── */}
      <Modal
        open={correctionModalOpen}
        onClose={() => { setCorrectionModalOpen(false); setCorrectionTargetId(null); setCorrectionNotes(''); }}
        title="Request Claim Correction"
        description="Inform the driver of required corrections or clearer receipt documentation without outright rejecting the claim."
        closable
        footer={
          <>
            <Button
              variant="outline"
              onClick={() => { setCorrectionModalOpen(false); setCorrectionTargetId(null); setCorrectionNotes(''); }}
              disabled={actionLoading}
            >
              Cancel
            </Button>
            <Button
              variant="primary"
              className="bg-purple-600 hover:bg-purple-700"
              onClick={handleConfirmCorrection}
              loading={actionLoading}
              disabled={!correctionNotes.trim()}
            >
              Send Request
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <label className="block text-sm font-semibold text-content">Correction Request Details *</label>
          <textarea
            className="w-full h-24 p-3 border border-border bg-surface text-content text-sm rounded-lg focus:outline-none focus:ring-2 focus:ring-brand-500 resize-none"
            placeholder="e.g. Please re-upload a clear photo of the fuel pump display showing liters and price/L..."
            value={correctionNotes}
            onChange={(e) => setCorrectionNotes(e.target.value)}
            maxLength={1000}
          />
        </div>
      </Modal>

      {/* ── Record Payment Modal ─────────────────────────────────────────── */}
      <Modal
        open={paymentModalOpen}
        onClose={() => { setPaymentModalOpen(false); setPaymentTarget(null); }}
        title="Record Expense Payment"
        description="Record driver reimbursement or vendor settlement for this approved claim."
        closable
        footer={
          <>
            <Button
              variant="outline"
              onClick={() => { setPaymentModalOpen(false); setPaymentTarget(null); }}
              disabled={actionLoading}
            >
              Cancel
            </Button>
            <Button
              variant="primary"
              className="bg-emerald-600 hover:bg-emerald-700"
              onClick={handleConfirmPayment}
              loading={actionLoading}
            >
              Mark as Paid
            </Button>
          </>
        }
      >
        {paymentTarget && (
          <div className="space-y-4">
            <div className="p-3 bg-emerald-50 border border-emerald-200 rounded-lg text-sm flex justify-between items-center">
              <div>
                <span className="text-emerald-800 text-xs block">Approved Amount Due</span>
                <span className="font-bold text-lg text-emerald-900">
                  ₹{Number(paymentTarget.approved_amount || paymentTarget.amount || 0).toLocaleString('en-IN')}
                </span>
              </div>
              <div className="text-right">
                <span className="text-emerald-800 text-xs block">Payee Driver</span>
                <span className="font-semibold text-emerald-950">{paymentTarget.driver_name || 'Fleet Driver'}</span>
              </div>
            </div>

            <div>
              <label className="block text-sm font-semibold text-content mb-1">
                Payment Reference / Transaction ID *
              </label>
              <input
                type="text"
                className="w-full h-10 px-3 border border-border bg-surface text-content text-sm rounded-lg focus:outline-none focus:ring-2 focus:ring-brand-500"
                value={paymentReference}
                onChange={(e) => setPaymentReference(e.target.value)}
                placeholder="e.g. UTR-9823412019"
              />
            </div>

            <div>
              <label className="block text-sm font-semibold text-content mb-1">
                Payment Method
              </label>
              <select
                className="w-full h-10 px-3 border border-border bg-surface text-content text-sm rounded-lg focus:outline-none focus:ring-2 focus:ring-brand-500"
                value={paymentMethod}
                onChange={(e) => setPaymentMethod(e.target.value)}
              >
                <option value="BANK_TRANSFER">Bank Transfer (NEFT / IMPS / RTGS)</option>
                <option value="UPI">UPI Transfer</option>
                <option value="CASH">Cash Advance Settlement</option>
                <option value="PETRO_CARD">Fuel / Fleet Petro Card</option>
                <option value="FASTAG_AUTO">FASTag Auto-Debit</option>
              </select>
            </div>

            <div>
              <label className="block text-sm font-semibold text-content mb-1">
                Payment Notes
              </label>
              <input
                type="text"
                className="w-full h-10 px-3 border border-border bg-surface text-content text-sm rounded-lg focus:outline-none focus:ring-2 focus:ring-brand-500"
                value={paymentNotes}
                onChange={(e) => setPaymentNotes(e.target.value)}
                placeholder="Optional payment or reconciliation remark"
              />
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
