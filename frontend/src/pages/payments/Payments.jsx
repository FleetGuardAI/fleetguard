import React, { useState, useEffect, useMemo, useRef } from 'react';
import {
  CreditCard, Plus, Eye, Edit, CheckCircle, Search, Compass, FileText, Check, X,
  DollarSign, TrendingUp, AlertTriangle, ShieldCheck, UserCheck, ArrowUpRight,
  Clock, RefreshCw, Upload, Download, CheckCircle2, XCircle, AlertCircle,
  Building2, Users, FileCheck, Layers, PieChart as PieIcon, ArrowRightLeft,
  Calendar, FileSpreadsheet, ExternalLink, Image as ImageIcon, Trash2,
  ArrowDownCircle, Phone, Mail, Hash, ShieldAlert
} from 'lucide-react';
import {
  getPaymentAnalytics,
  getTransactions,
  getTransactionById,
  createTransaction,
  uploadTransactionProof,
  getPayoutRequests,
  createPayoutRequest,
  reviewPayoutRequest,
  approvePayoutRequest,
  rejectPayoutRequest,
  getDriverAdvances,
  createDriverAdvance,
  settleDriverAdvance,
  getVendors,
  createVendor,
  updateVendor,
  verifyVendorKyc,
  suspendVendor,
  getReconciliationRecords,
  importReconciliationRecords
} from '@/api/paymentApi';
import { Table } from '@/components/ui/Table';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { SearchBox } from '@/components/shared/SearchBox';
import { SkeletonTable } from '@/components/ui/Skeleton';
import { EmptyState } from '@/components/shared/EmptyState';
import { useToast } from '@/components/ui/Toast';
import { Modal } from '@/components/ui/Modal';
import { Input, Select } from '@/components/ui/Input';
import { KhataSubNav } from '@/components/shared/WorkspaceSubNav';
import { cn } from '@/utils/cn';

// ─── SAFE FORMATTING HELPERS (Defensive against non-primitives / React Error 31) ────

const safeText = (val, fallback = '—') => {
  if (val === null || val === undefined) return fallback;
  if (typeof val === 'string') return val.trim() || fallback;
  if (typeof val === 'number' || typeof val === 'boolean') return String(val);
  if (typeof val === 'object') {
    if (val.name) return safeText(val.name, fallback);
    if (val.label) return safeText(val.label, fallback);
    if (val.title) return safeText(val.title, fallback);
    if (val.value) return safeText(val.value, fallback);
    try {
      return JSON.stringify(val);
    } catch {
      return fallback;
    }
  }
  return fallback;
};

const safeNum = (val, fallback = 0) => {
  if (typeof val === 'number' && !isNaN(val)) return val;
  const parsed = parseFloat(val);
  return isNaN(parsed) ? fallback : parsed;
};

const normalizeList = (res) => {
  if (Array.isArray(res)) return res;
  if (Array.isArray(res?.items)) return res.items;
  if (Array.isArray(res?.data)) return res.data;
  return [];
};

const getHttpErrorTitle = (err, fallback = 'Request Failed') => {
  if (!err) return fallback;
  if (err.isNetworkError || err.status === 0) return 'Network Connection Error';
  switch (err.status) {
    case 400: return 'Bad Request (400)';
    case 401: return 'Session Expired (401)';
    case 403: return 'Permission Denied (403)';
    case 404: return 'Endpoint / Record Not Found (404)';
    case 409: return 'Duplicate / Conflict (409)';
    case 422: return 'Validation Error (422)';
    default: return err.status >= 500 ? `Server Error (${err.status})` : fallback;
  }
};

class TabErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, error: null };
  }
  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }
  componentDidCatch(error, info) {
    console.error(`TabErrorBoundary [${this.props.name}]:`, error, info);
  }
  render() {
    if (this.state.hasError) {
      return (
        <Card className="p-6 border-l-4 border-l-amber-500">
          <div className="flex items-start gap-3">
            <AlertTriangle className="w-5 h-5 text-amber-600 mt-0.5 flex-shrink-0" />
            <div className="flex-1">
              <h4 className="font-semibold text-content text-sm">
                Unable to display {this.props.name || 'this section'}
              </h4>
              <p className="text-xs text-content-secondary mt-1">
                {this.state.error?.message || 'A data formatting issue occurred while rendering this tab.'}
              </p>
              <Button
                variant="outline"
                size="sm"
                className="mt-3 text-xs"
                onClick={() => this.setState({ hasError: false, error: null })}
              >
                Retry Section
              </Button>
            </div>
          </div>
        </Card>
      );
    }
    return this.props.children;
  }
}

const PAYMENT_METHODS = ['UPI', 'NEFT', 'IMPS', 'RTGS', 'BANK_TRANSFER', 'CASH', 'CHEQUE'];

const TRANSACTION_TYPES = [
  { value: 'VENDOR_SETTLEMENT', label: 'Vendor Settlement' },
  { value: 'DRIVER_ADVANCE', label: 'Driver Advance' },
  { value: 'DRIVER_SETTLEMENT', label: 'Driver Settlement' },
  { value: 'EXPENSE_REIMBURSEMENT', label: 'Expense Reimbursement' },
  { value: 'FUEL_PAYMENT', label: 'Fuel Payment' },
  { value: 'MAINTENANCE_PAYMENT', label: 'Maintenance Payment' },
  { value: 'TOLL_PAYMENT', label: 'Toll Payment' },
  { value: 'TRIP_PAYMENT', label: 'Trip Payment' },
  { value: 'OTHER_PAYMENT', label: 'Other Payment' }
];

const VENDOR_CATEGORIES = [
  'FUEL_STATION', 'WORKSHOP', 'SPARE_PARTS', 'TYRE_SUPPLIER', 'TOWING', 'TOLL_FASTAG', 'INSURANCE', 'LOGISTICS_PARTNER', 'OTHER'
];

export default function Payments() {
  const { success, error, info } = useToast();
  const fileInputRef = useRef(null);
  const csvFileInputRef = useRef(null);

  // Active Tab
  const [activeTab, setActiveTab] = useState('transactions'); // transactions, vendors, approvals, advances, reconciliation, reports

  // Data states
  const [analytics, setAnalytics] = useState(null);
  const [transactions, setTransactions] = useState([]);
  const [vendors, setVendors] = useState([]);
  const [approvals, setApprovals] = useState([]);
  const [advances, setAdvances] = useState([]);
  const [reconciliation, setReconciliation] = useState([]);

  // Loading & error states
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [loadError, setLoadError] = useState(null);
  const loadRequestSeqRef = useRef(0);

  // Search & Filters
  const [search, setSearch] = useState('');
  const [typeFilter, setTypeFilter] = useState('ALL');
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [reportDateRange, setReportDateRange] = useState('THIS_MONTH');

  // Modals
  const [newPayoutModalOpen, setNewPayoutModalOpen] = useState(false);
  const [payoutDetailsModalOpen, setPayoutDetailsModalOpen] = useState(false);
  const [selectedTransaction, setSelectedTransaction] = useState(null);

  const [addVendorModalOpen, setAddVendorModalOpen] = useState(false);
  const [editVendorModalOpen, setEditVendorModalOpen] = useState(false);
  const [viewVendorModalOpen, setViewVendorModalOpen] = useState(false);
  const [selectedVendor, setSelectedVendor] = useState(null);

  const [issueAdvanceModalOpen, setIssueAdvanceModalOpen] = useState(false);
  const [settleAdvanceModalOpen, setSettleAdvanceModalOpen] = useState(false);
  const [viewAdvanceModalOpen, setViewAdvanceModalOpen] = useState(false);
  const [selectedAdvance, setSelectedAdvance] = useState(null);

  const [approvalModalOpen, setApprovalModalOpen] = useState(false);
  const [viewApprovalModalOpen, setViewApprovalModalOpen] = useState(false);
  const [selectedApproval, setSelectedApproval] = useState(null);
  const [approvalDecision, setApprovalDecision] = useState('APPROVE'); // APPROVE, REJECT, CORRECTION
  const [approvalRemarks, setApprovalRemarks] = useState('');
  const [approvalReference, setApprovalReference] = useState('');

  const [reconcileModalOpen, setReconcileModalOpen] = useState(false);
  const [csvContent, setCsvContent] = useState('');

  // Form states: New Payout
  const [recipientType, setRecipientType] = useState('VENDOR');
  const [recipientName, setRecipientName] = useState('');
  const [payoutType, setPayoutType] = useState('VENDOR_SETTLEMENT');
  const [grossAmount, setGrossAmount] = useState('');
  const [deductions, setDeductions] = useState('0');
  const [adjustments, setAdjustments] = useState('0');
  const [paymentMethod, setPaymentMethod] = useState('UPI');
  const [paymentReference, setPaymentReference] = useState('');
  const [proofFile, setProofFile] = useState(null);
  const [proofPreview, setProofPreview] = useState(null);
  const [description, setDescription] = useState('');
  const [submitting, setSubmitting] = useState(false);

  // Form states: Add / Edit Vendor
  const [vendorLegalName, setVendorLegalName] = useState('');
  const [vendorDisplayName, setVendorDisplayName] = useState('');
  const [vendorCategory, setVendorCategory] = useState('FUEL_STATION');
  const [vendorContact, setVendorContact] = useState('');
  const [vendorPhone, setVendorPhone] = useState('');
  const [vendorGstin, setVendorGstin] = useState('');
  const [vendorPan, setVendorPan] = useState('');
  const [vendorBankHolder, setVendorBankHolder] = useState('');
  const [vendorBankAcc, setVendorBankAcc] = useState('');
  const [vendorBankName, setVendorBankName] = useState('');
  const [vendorBankIfsc, setVendorBankIfsc] = useState('');
  const [vendorUpi, setVendorUpi] = useState('');

  // Form states: Issue Advance
  const [advanceDriverId, setAdvanceDriverId] = useState('');
  const [advanceAmount, setAdvanceAmount] = useState('');
  const [advancePurpose, setAdvancePurpose] = useState('TRIP_EXPENSES');
  const [advanceMethod, setAdvanceMethod] = useState('CASH');
  const [advanceRemarks, setAdvanceRemarks] = useState('');

  // Form states: Settle Advance
  const [settleAmount, setSettleAmount] = useState('');
  const [settleRemarks, setSettleRemarks] = useState('');

  // Proof requirement check
  const requiresProof = useMemo(() => {
    return paymentMethod.toUpperCase() !== 'CASH';
  }, [paymentMethod]);

  const netAmount = useMemo(() => {
    const g = parseFloat(grossAmount) || 0;
    const d = parseFloat(deductions) || 0;
    const a = parseFloat(adjustments) || 0;
    return Math.max(0, g - d + a);
  }, [grossAmount, deductions, adjustments]);

  // Load all financial records without masking failures as empty datasets
  const loadData = async () => {
    const seq = ++loadRequestSeqRef.current;
    setLoading(true);
    setLoadError(null);
    try {
      const results = await Promise.allSettled([
        getPaymentAnalytics(),
        getTransactions({ search: search || undefined, page: 1, limit: 100 }),
        getVendors({ page: 1, limit: 100 }),
        getPayoutRequests({ page: 1, limit: 100 }),
        getDriverAdvances({ page: 1, limit: 100 }),
        getReconciliationRecords()
      ]);

      if (seq !== loadRequestSeqRef.current) return;

      const [analyticsRes, txRes, venRes, apprRes, advRes, recRes] = results;
      const errors = [];

      if (analyticsRes.status === 'fulfilled') {
        if (analyticsRes.value) setAnalytics(analyticsRes.value);
      } else {
        errors.push(`Analytics: ${analyticsRes.reason?.message || 'failed'}`);
      }

      if (txRes.status === 'fulfilled') {
        setTransactions(normalizeList(txRes.value));
      } else {
        errors.push(`Transactions: ${txRes.reason?.message || 'failed'}`);
      }

      if (venRes.status === 'fulfilled') {
        setVendors(normalizeList(venRes.value));
      } else {
        errors.push(`Vendors: ${venRes.reason?.message || 'failed'}`);
      }

      if (apprRes.status === 'fulfilled') {
        setApprovals(normalizeList(apprRes.value));
      } else {
        errors.push(`Approvals: ${apprRes.reason?.message || 'failed'}`);
      }

      if (advRes.status === 'fulfilled') {
        setAdvances(normalizeList(advRes.value));
      } else {
        errors.push(`Advances: ${advRes.reason?.message || 'failed'}`);
      }

      if (recRes.status === 'fulfilled') {
        setReconciliation(normalizeList(recRes.value));
      } else {
        errors.push(`Reconciliation: ${recRes.reason?.message || 'failed'}`);
      }

      if (errors.length > 0) {
        const firstRejected = results.find(r => r.status === 'rejected')?.reason;
        const summaryMsg = errors[0];
        setLoadError({
          title: getHttpErrorTitle(firstRejected, 'Financial Data Sync Failed'),
          message: errors.length === results.length
            ? (firstRejected?.message || 'Unable to load payment modules from backend.')
            : summaryMsg
        });
        error(
          getHttpErrorTitle(firstRejected, 'Data Load Error'),
          firstRejected?.message || summaryMsg
        );
      }
    } catch (e) {
      if (seq !== loadRequestSeqRef.current) return;
      setLoadError({
        title: getHttpErrorTitle(e, 'Data Load Error'),
        message: e.message || 'Failed to retrieve authoritative financial records.'
      });
      error(getHttpErrorTitle(e, 'Data Load Error'), e.message || 'Failed to retrieve authoritative financial records.');
    } finally {
      if (seq === loadRequestSeqRef.current) {
        setLoading(false);
        setRefreshing(false);
      }
    }
  };

  useEffect(() => {
    loadData();
  }, [search, activeTab]);

  // Handle Proof File Change & Preview
  const handleProofChange = (file) => {
    if (!file) {
      setProofFile(null);
      setProofPreview(null);
      return;
    }
    setProofFile(file);
    if (file.type.startsWith('image/')) {
      const reader = new FileReader();
      reader.onload = (e) => setProofPreview(e.target.result);
      reader.readAsDataURL(file);
    } else {
      setProofPreview(null);
    }
  };

  // Handlers: New Payout
  const handleCreatePayout = async (e) => {
    e.preventDefault();
    if (submitting) return;
    if (!recipientName.trim()) {
      error('Validation Error', 'Recipient name is required.');
      return;
    }
    if (!grossAmount || parseFloat(grossAmount) <= 0) {
      error('Validation Error', 'Gross amount must be strictly greater than zero.');
      return;
    }
    if (requiresProof && !proofFile && !paymentReference.trim()) {
      error('FinTech Compliance', `Proof of payment or UTR/Reference is required for ${paymentMethod} transfers.`);
      return;
    }

    setSubmitting(true);
    try {
      const payload = {
        transaction_type: payoutType,
        recipient_type: recipientType,
        recipient_name: recipientName.trim(),
        gross_amount: parseFloat(grossAmount),
        deductions: parseFloat(deductions) || 0,
        adjustments: parseFloat(adjustments) || 0,
        net_amount: netAmount,
        payment_method: paymentMethod,
        payment_reference: paymentReference.trim() || undefined,
        remarks: description.trim() || undefined
      };

      const newTx = await createTransaction(payload);

      // If proof file attached, upload proof to backend storage
      if (proofFile && (newTx?.id || newTx?.business_id)) {
        const targetId = newTx.id || newTx.business_id;
        const formData = new FormData();
        formData.append('file', proofFile);
        try {
          await uploadTransactionProof(targetId, formData);
        } catch (err) {
          error('Proof Upload Failed', err.message || 'Transaction saved, but Proof of Payment could not be uploaded.');
        }
      }

      success('Payment Disbursed', `Transaction #${newTx?.business_id || newTx?.id} recorded with double-entry ledger.`);
      setNewPayoutModalOpen(false);
      resetPayoutForm();
      loadData();
    } catch (e) {
      error(getHttpErrorTitle(e, 'Execution Failed'), e.message || 'Failed to disburse payout.');
    } finally {
      setSubmitting(false);
    }
  };

  const resetPayoutForm = () => {
    setRecipientName('');
    setGrossAmount('');
    setDeductions('0');
    setAdjustments('0');
    setPaymentReference('');
    setProofFile(null);
    setProofPreview(null);
    setDescription('');
    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  // Handlers: Add Vendor
  const handleCreateVendor = async (e) => {
    e.preventDefault();
    if (submitting) return;
    if (!vendorDisplayName.trim()) {
      error('Validation Error', 'Vendor Display Name is required.');
      return;
    }

    setSubmitting(true);
    try {
      const payload = {
        legal_name: vendorLegalName.trim() || vendorDisplayName.trim(),
        display_name: vendorDisplayName.trim(),
        category: vendorCategory,
        contact_person: vendorContact.trim() || undefined,
        mobile_number: vendorPhone.trim() || undefined,
        gstin: vendorGstin.trim().toUpperCase() || undefined,
        pan: vendorPan.trim().toUpperCase() || undefined,
        bank_account_holder: vendorBankHolder.trim() || undefined,
        bank_account_number: vendorBankAcc.trim() || undefined,
        bank_name: vendorBankName.trim() || undefined,
        bank_ifsc: vendorBankIfsc.trim().toUpperCase() || undefined,
        upi_id: vendorUpi.trim().toLowerCase() || undefined
      };

      const res = await createVendor(payload);
      success('Vendor Registered', `Vendor "${vendorDisplayName}" registered successfully (ID: ${res?.business_id || res?.id || 'OK'}).`);
      setAddVendorModalOpen(false);
      resetVendorForm();
      loadData();
    } catch (e) {
      error(getHttpErrorTitle(e, 'Vendor Onboarding Failed'), e.message || 'Could not register vendor.');
    } finally {
      setSubmitting(false);
    }
  };

  // Handlers: Edit Vendor
  const handleOpenEditVendor = (v) => {
    setSelectedVendor(v);
    setVendorDisplayName(v.display_name || '');
    setVendorLegalName(v.legal_name || '');
    setVendorCategory(v.category || 'FUEL_STATION');
    setVendorContact(v.contact_person || '');
    setVendorPhone(v.mobile_number || '');
    setVendorGstin(v.gstin || '');
    setVendorPan(v.pan || '');
    setVendorBankHolder(v.bank_account_holder || '');
    setVendorBankName(v.bank_name || '');
    setVendorBankIfsc(v.bank_ifsc || '');
    setVendorBankAcc('');
    setVendorUpi(v.upi_id || '');
    setEditVendorModalOpen(true);
  };

  const handleUpdateVendorSubmit = async (e) => {
    e.preventDefault();
    if (submitting) return;
    if (!selectedVendor?.id) return;
    if (!vendorDisplayName.trim()) {
      error('Validation Error', 'Vendor Display Name is required.');
      return;
    }

    setSubmitting(true);
    try {
      const payload = {
        legal_name: vendorLegalName.trim() || vendorDisplayName.trim(),
        display_name: vendorDisplayName.trim(),
        category: vendorCategory,
        contact_person: vendorContact.trim() || undefined,
        mobile_number: vendorPhone.trim() || undefined,
        gstin: vendorGstin.trim().toUpperCase() || undefined,
        pan: vendorPan.trim().toUpperCase() || undefined,
        bank_account_holder: vendorBankHolder.trim() || undefined,
        bank_account_number: vendorBankAcc.trim() || undefined,
        bank_name: vendorBankName.trim() || undefined,
        bank_ifsc: vendorBankIfsc.trim().toUpperCase() || undefined,
        upi_id: vendorUpi.trim().toLowerCase() || undefined
      };

      await updateVendor(selectedVendor.id, payload);
      success('Vendor Updated', `Vendor "${vendorDisplayName}" details saved.`);
      setEditVendorModalOpen(false);
      resetVendorForm();
      loadData();
    } catch (e) {
      error(getHttpErrorTitle(e, 'Update Failed'), e.message || 'Could not update vendor details.');
    } finally {
      setSubmitting(false);
    }
  };

  const resetVendorForm = () => {
    setSelectedVendor(null);
    setVendorLegalName('');
    setVendorDisplayName('');
    setVendorContact('');
    setVendorPhone('');
    setVendorGstin('');
    setVendorPan('');
    setVendorBankHolder('');
    setVendorBankAcc('');
    setVendorBankName('');
    setVendorBankIfsc('');
    setVendorUpi('');
  };

  // Handlers: KYC Verification / Suspension
  const handleVerifyKyc = async (vendorId, status) => {
    if (submitting) return;
    setSubmitting(true);
    try {
      await verifyVendorKyc(vendorId, { status, notes: `KYC updated to ${status} via dashboard` });
      success('KYC Updated', `Vendor KYC status changed to ${status}.`);
      loadData();
    } catch (e) {
      error(getHttpErrorTitle(e, 'KYC Action Failed'), e.message || 'Could not update KYC status.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleSuspendVendor = async (vendorId) => {
    if (submitting) return;
    setSubmitting(true);
    try {
      await suspendVendor(vendorId, 'Suspended by fleet manager');
      success('Vendor Suspended', 'Vendor has been marked as suspended and deactivated.');
      loadData();
    } catch (e) {
      error(getHttpErrorTitle(e, 'Suspension Failed'), e.message || 'Could not suspend vendor.');
    } finally {
      setSubmitting(false);
    }
  };

  // Handlers: Issue Advance
  const handleIssueAdvance = async (e) => {
    e.preventDefault();
    if (submitting) return;
    if (!advanceDriverId) {
      error('Validation Error', 'Please specify a Driver ID.');
      return;
    }
    if (!advanceAmount || parseFloat(advanceAmount) <= 0) {
      error('Validation Error', 'Advance amount must be strictly greater than zero.');
      return;
    }

    setSubmitting(true);
    try {
      await createDriverAdvance({
        driver_id: parseInt(advanceDriverId),
        amount: parseFloat(advanceAmount),
        purpose: advancePurpose,
        payment_method: advanceMethod,
        remarks: advanceRemarks.trim() || undefined
      });
      success('Advance Disbursed', `Driver advance of ₹${advanceAmount} issued.`);
      setIssueAdvanceModalOpen(false);
      setAdvanceDriverId('');
      setAdvanceAmount('');
      setAdvanceRemarks('');
      loadData();
    } catch (e) {
      error(getHttpErrorTitle(e, 'Advance Failed'), e.message || 'Could not disburse driver advance.');
    } finally {
      setSubmitting(false);
    }
  };

  // Handlers: Settle Advance
  const handleSettleAdvanceSubmit = async (e) => {
    e.preventDefault();
    if (submitting) return;
    if (!selectedAdvance || !settleAmount || parseFloat(settleAmount) <= 0) {
      error('Validation Error', 'Please provide a valid settlement amount.');
      return;
    }

    setSubmitting(true);
    try {
      await settleDriverAdvance(selectedAdvance.id, {
        settle_amount: parseFloat(settleAmount),
        remarks: settleRemarks.trim() || undefined
      });
      success('Advance Settled', `Settled ₹${settleAmount} against Advance #${selectedAdvance.business_id}.`);
      setSettleAdvanceModalOpen(false);
      setSelectedAdvance(null);
      setSettleAmount('');
      setSettleRemarks('');
      loadData();
    } catch (e) {
      error(getHttpErrorTitle(e, 'Settlement Failed'), e.message || 'Could not settle driver advance.');
    } finally {
      setSubmitting(false);
    }
  };

  // Handlers: Review Payout Approval Request
  const handleReviewApprovalSubmit = async (e) => {
    e.preventDefault();
    if (submitting) return;
    if (!selectedApproval) return;

    if (approvalDecision === 'REJECT' && !approvalRemarks.trim()) {
      error('Validation Error', 'A rejection reason is mandatory.');
      return;
    }
    if (approvalDecision === 'CORRECTION' && !approvalRemarks.trim()) {
      error('Validation Error', 'Please provide correction remarks for the submitter.');
      return;
    }

    setSubmitting(true);
    try {
      if (approvalDecision === 'APPROVE') {
        await approvePayoutRequest(selectedApproval.id, {
          payment_reference: approvalReference.trim() || undefined,
          remarks: approvalRemarks.trim() || undefined
        });
        success('Payout Approved & Executed', `Request #${selectedApproval.business_id} executed and ledger updated.`);
      } else if (approvalDecision === 'CORRECTION') {
        await reviewPayoutRequest(selectedApproval.id, {
          decision: 'REQUEST_CORRECTION',
          remarks: approvalRemarks.trim()
        });
        info('Correction Requested', `Request #${selectedApproval.business_id} marked for correction.`);
      } else {
        await rejectPayoutRequest(selectedApproval.id, approvalRemarks.trim() || 'Rejected by manager');
        info('Payout Rejected', `Request #${selectedApproval.business_id} was rejected.`);
      }
      setApprovalModalOpen(false);
      setSelectedApproval(null);
      setApprovalRemarks('');
      setApprovalReference('');
      loadData();
    } catch (e) {
      error(getHttpErrorTitle(e, 'Decision Failed'), e.message || 'Could not process approval decision.');
    } finally {
      setSubmitting(false);
    }
  };

  // Handlers: Bank Reconciliation Import & File Select
  const handleCsvFileSelect = (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (event) => {
      setCsvContent(event.target.result || '');
      success('Statement Loaded', `Loaded ${file.name}. Review entries below and click Auto-Match.`);
    };
    reader.readAsText(file);
  };

  const handleImportReconciliation = async (e) => {
    e.preventDefault();
    if (submitting) return;
    if (!csvContent.trim()) {
      error('Validation Error', 'Please upload or paste CSV statement lines.');
      return;
    }

    setSubmitting(true);
    try {
      const lines = csvContent.trim().split('\n');
      const records = [];
      for (const line of lines) {
        const parts = line.split(',').map(p => p.trim());
        if (parts.length >= 2) {
          records.push({
            external_reference: parts[0],
            amount: parseFloat(parts[1]) || 0,
            description: parts[2] || 'Bank transaction line'
          });
        }
      }

      if (records.length === 0) {
        error('Invalid Format', 'Could not parse CSV records. Use: RefNo, Amount, Description');
        return;
      }

      const res = await importReconciliationRecords({ records });
      success('Statement Imported', `Processed ${res.imported_count || records.length} statement records.`);
      setReconcileModalOpen(false);
      setCsvContent('');
      if (csvFileInputRef.current) csvFileInputRef.current.value = '';
      loadData();
    } catch (e) {
      error(getHttpErrorTitle(e, 'Import Failed'), e.message || 'Failed to import reconciliation statement.');
    } finally {
      setSubmitting(false);
    }
  };

  // Handlers: Export Financial Report (CSV)
  const handleExportReport = () => {
    try {
      const headers = ['Transaction ID', 'Date', 'Recipient', 'Type', 'Category', 'Net Amount', 'Method', 'UTR / Ref', 'Status', 'Proof Status'];
      const rows = (transactions || []).map(t => [
        `"${safeText(t.business_id || `TXN-${t.id}`).replace(/"/g, '""')}"`,
        `"${t.transaction_date ? new Date(t.transaction_date).toISOString() : ''}"`,
        `"${safeText(t.recipient_name).replace(/"/g, '""')}"`,
        `"${safeText(t.recipient_type).replace(/"/g, '""')}"`,
        `"${safeText(t.transaction_type).replace(/"/g, '""')}"`,
        safeNum(t.net_amount),
        `"${safeText(t.payment_method).replace(/"/g, '""')}"`,
        `"${safeText(t.payment_reference, '').replace(/"/g, '""')}"`,
        `"${safeText(t.status).replace(/"/g, '""')}"`,
        `"${safeText(t.proof_status).replace(/"/g, '""')}"`
      ]);

      const csvString = [headers.join(','), ...rows.map(e => e.join(','))].join('\n');
      const blob = new Blob([csvString], { type: 'text/csv;charset=utf-8;' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.setAttribute('href', url);
      link.setAttribute('download', `financial_settlements_report_${new Date().toISOString().slice(0, 10)}.csv`);
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);
      success('Report Exported', 'Financial settlements report downloaded as CSV.');
    } catch (err) {
      error('Export Error', 'Could not generate report file.');
    }
  };

  // ─── TABLE COLUMNS ────────────────────────────────────────────────────────

  // Table Columns: Transactions
  const transactionColumns = [
    {
      key: 'id',
      label: 'TXN ID',
      render: (item) => (
        <div>
          <div className="font-semibold text-content text-sm">{safeText(item.business_id, `TXN-${item.id}`)}</div>
          <div className="text-[10px] text-content-secondary font-mono">
            {item.transaction_date ? new Date(item.transaction_date).toLocaleString() : '—'}
          </div>
        </div>
      )
    },
    {
      key: 'recipient_name',
      label: 'Recipient',
      render: (item) => (
        <div>
          <div className="font-medium text-content">{safeText(item.recipient_name)}</div>
          <span className="text-[10px] font-semibold uppercase tracking-wider text-content-secondary px-1.5 py-0.5 bg-slate-100 rounded">
            {safeText(item.recipient_type)}
          </span>
        </div>
      )
    },
    {
      key: 'transaction_type',
      label: 'Category',
      render: (item) => (
        <span className="text-xs font-medium text-slate-700">
          {safeText(item.transaction_type).replace(/_/g, ' ')}
        </span>
      )
    },
    {
      key: 'net_amount',
      label: 'Net Amount',
      render: (item) => (
        <div className="font-bold text-slate-900">
          ₹{safeNum(item.net_amount).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
        </div>
      )
    },
    {
      key: 'payment_method',
      label: 'Method',
      render: (item) => (
        <span className="text-xs px-2 py-0.5 bg-emerald-50 text-emerald-700 font-mono font-medium rounded border border-emerald-200">
          {safeText(item.payment_method)}
        </span>
      )
    },
    {
      key: 'proof_status',
      label: 'Proof (PoP)',
      render: (item) => {
        const ps = safeText(item.proof_status).toUpperCase();
        if (ps === 'UPLOADED' || ps === 'VERIFIED') {
          return (
            <Badge variant="success" className="gap-1">
              <FileCheck className="w-3 h-3" /> VERIFIED
            </Badge>
          );
        }
        if (ps === 'NOT_REQUIRED') {
          return <span className="text-[11px] text-content-secondary font-medium">N/A (Cash)</span>;
        }
        return (
          <Badge variant="warning" className="gap-1">
            <Upload className="w-3 h-3" /> PENDING
          </Badge>
        );
      }
    },
    {
      key: 'status',
      label: 'Status',
      render: (item) => {
        const st = safeText(item.status).toUpperCase();
        if (st === 'COMPLETED' || st === 'PAID') {
          return <Badge variant="success" dot>COMPLETED</Badge>;
        }
        if (st === 'FAILED' || st === 'REJECTED') {
          return <Badge variant="danger" dot>FAILED</Badge>;
        }
        return <Badge variant="warning" dot>{st || 'PENDING'}</Badge>;
      }
    },
    {
      key: 'actions',
      label: 'Actions',
      className: 'text-right',
      render: (item) => (
        <div className="flex justify-end gap-1">
          <Button
            variant="ghost"
            size="sm"
            icon={<Eye className="h-4 w-4" />}
            title="View Transaction Details"
            onClick={() => {
              setSelectedTransaction(item);
              setPayoutDetailsModalOpen(true);
            }}
          />
        </div>
      )
    }
  ];

  // Table Columns: Vendors
  const vendorColumns = [
    {
      key: 'name',
      label: 'Vendor Name',
      render: (v) => (
        <div>
          <div className="font-semibold text-content">{safeText(v.display_name)}</div>
          {v.legal_name !== v.display_name && (
            <div className="text-[10px] text-content-secondary">{safeText(v.legal_name)}</div>
          )}
        </div>
      )
    },
    {
      key: 'category',
      label: 'Category',
      render: (v) => (
        <span className="text-xs px-2 py-0.5 bg-slate-100 rounded text-slate-700 font-medium">
          {safeText(v.category).replace(/_/g, ' ')}
        </span>
      )
    },
    {
      key: 'contact',
      label: 'Contact',
      render: (v) => (
        <div className="text-xs">
          <div>{safeText(v.contact_person, 'N/A')}</div>
          <div className="text-content-secondary">{safeText(v.mobile_number, 'No phone')}</div>
        </div>
      )
    },
    {
      key: 'bank_account',
      label: 'Bank Account (Masked)',
      render: (v) => (
        <div className="font-mono text-xs">
          <div>{safeText(v.bank_name, 'Bank')}</div>
          <div className="text-content-secondary font-bold">{safeText(v.bank_account_masked, '••••')}</div>
        </div>
      )
    },
    {
      key: 'kyc_status',
      label: 'KYC Status',
      render: (v) => {
        const ks = safeText(v.kyc_status).toUpperCase();
        if (ks === 'VERIFIED') return <Badge variant="success">VERIFIED</Badge>;
        if (ks === 'REJECTED') return <Badge variant="danger">REJECTED</Badge>;
        if (ks === 'SUSPENDED') return <Badge variant="danger">SUSPENDED</Badge>;
        if (ks === 'DRAFT') return <Badge variant="default">DRAFT</Badge>;
        return <Badge variant="warning">PENDING</Badge>;
      }
    },
    {
      key: 'total_paid',
      label: 'Disbursed',
      render: (v) => (
        <span className="font-bold text-slate-800">
          ₹{safeNum(v.total_paid).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
        </span>
      )
    },
    {
      key: 'actions',
      label: 'Actions',
      className: 'text-right',
      render: (v) => (
        <div className="flex justify-end gap-1.5">
          <Button
            variant="ghost"
            size="sm"
            icon={<Eye className="h-3.5 w-3.5" />}
            title="View Vendor Details"
            onClick={() => {
              setSelectedVendor(v);
              setViewVendorModalOpen(true);
            }}
          />
          <Button
            variant="ghost"
            size="sm"
            icon={<Edit className="h-3.5 w-3.5 text-blue-600" />}
            title="Edit Vendor"
            onClick={() => handleOpenEditVendor(v)}
          />
          {safeText(v.kyc_status).toUpperCase() !== 'VERIFIED' ? (
            <Button
              variant="outline"
              size="sm"
              className="text-emerald-700 border-emerald-300 hover:bg-emerald-50 text-xs"
              onClick={() => handleVerifyKyc(v.id, 'VERIFIED')}
            >
              Verify KYC
            </Button>
          ) : (
            <Button
              variant="ghost"
              size="sm"
              className="text-rose-600 hover:bg-rose-50 text-xs"
              onClick={() => handleSuspendVendor(v.id)}
            >
              Suspend
            </Button>
          )}
        </div>
      )
    }
  ];

  // Table Columns: Approvals Queue
  const approvalColumns = [
    {
      key: 'id',
      label: 'Request ID',
      render: (item) => (
        <div>
          <span className="font-semibold text-content">{safeText(item.business_id, `REQ-${item.id}`)}</span>
          <div className="text-[10px] text-content-secondary">
            {item.requested_at ? new Date(item.requested_at).toLocaleDateString() : '—'}
          </div>
        </div>
      )
    },
    {
      key: 'type',
      label: 'Request Type',
      render: (item) => (
        <span className="text-xs font-medium text-slate-700">
          {safeText(item.request_type).replace(/_/g, ' ')}
        </span>
      )
    },
    {
      key: 'recipient',
      label: 'Recipient',
      render: (item) => (
        <div>
          <div className="font-medium text-content">{safeText(item.recipient_name)}</div>
          <div className="text-[10px] text-content-secondary uppercase">{safeText(item.recipient_type)}</div>
        </div>
      )
    },
    {
      key: 'amount',
      label: 'Amount',
      render: (item) => (
        <span className="font-bold text-slate-900 text-sm">
          ₹{safeNum(item.amount).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
        </span>
      )
    },
    {
      key: 'priority',
      label: 'Priority',
      render: (item) => {
        const pr = safeText(item.priority, 'NORMAL');
        return (
          <span className={cn(
            "text-[10px] font-bold px-2 py-0.5 rounded uppercase tracking-wider",
            pr === 'HIGH' ? "bg-rose-100 text-rose-700" : "bg-slate-100 text-slate-700"
          )}>
            {pr}
          </span>
        );
      }
    },
    {
      key: 'status',
      label: 'Status',
      render: (item) => {
        const st = safeText(item.status);
        return (
          <Badge variant={st === 'PENDING' ? 'warning' : st === 'EXECUTED' || st === 'APPROVED' ? 'success' : 'danger'} dot>
            {st}
          </Badge>
        );
      }
    },
    {
      key: 'actions',
      label: 'Review',
      className: 'text-right',
      render: (item) => (
        <div className="flex justify-end gap-1.5">
          <Button
            variant="ghost"
            size="sm"
            icon={<Eye className="h-4 w-4" />}
            title="View Details"
            onClick={() => {
              setSelectedApproval(item);
              setViewApprovalModalOpen(true);
            }}
          />
          {safeText(item.status) === 'PENDING' ? (
            <Button
              variant="primary"
              size="sm"
              onClick={() => {
                setSelectedApproval(item);
                setApprovalDecision('APPROVE');
                setApprovalRemarks('');
                setApprovalReference('');
                setApprovalModalOpen(true);
              }}
            >
              Review
            </Button>
          ) : (
            <span className="text-xs text-content-secondary italic self-center">Processed</span>
          )}
        </div>
      )
    }
  ];

  // Table Columns: Driver Advances
  const advanceColumns = [
    {
      key: 'id',
      label: 'Advance ID',
      render: (item) => (
        <div>
          <span className="font-semibold text-content">{safeText(item.business_id, `ADV-${item.id}`)}</span>
          <div className="text-[10px] text-content-secondary">
            {item.created_at ? new Date(item.created_at).toLocaleDateString() : '—'}
          </div>
        </div>
      )
    },
    {
      key: 'driver',
      label: 'Driver Name',
      render: (item) => (
        <div>
          <div className="font-medium text-content">{safeText(item.driver_name, `Driver #${item.driver_id}`)}</div>
          <div className="text-[10px] text-content-secondary">{safeText(item.driver_phone || item.vehicle_plate, 'Unassigned')}</div>
        </div>
      )
    },
    {
      key: 'purpose',
      label: 'Purpose',
      render: (item) => (
        <span className="text-xs font-medium text-slate-700">
          {safeText(item.purpose).replace(/_/g, ' ')}
        </span>
      )
    },
    {
      key: 'amount',
      label: 'Disbursed',
      render: (item) => (
        <span className="font-bold text-slate-900">
          ₹{safeNum(item.disbursed_amount || item.amount).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
        </span>
      )
    },
    {
      key: 'settled',
      label: 'Settled',
      render: (item) => (
        <span className="font-semibold text-emerald-700">
          ₹{safeNum(item.settled_amount).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
        </span>
      )
    },
    {
      key: 'remaining',
      label: 'Remaining Balance',
      render: (item) => (
        <span className="font-extrabold text-amber-600">
          ₹{safeNum(item.remaining_balance).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
        </span>
      )
    },
    {
      key: 'status',
      label: 'Status',
      render: (item) => {
        const st = safeText(item.status).toUpperCase();
        if (st === 'SETTLED') return <Badge variant="success">SETTLED</Badge>;
        if (st === 'PARTIALLY_SETTLED') return <Badge variant="warning">PARTIAL</Badge>;
        return <Badge variant="default">ACTIVE</Badge>;
      }
    },
    {
      key: 'actions',
      label: 'Actions',
      className: 'text-right',
      render: (item) => (
        <div className="flex justify-end gap-1.5">
          <Button
            variant="ghost"
            size="sm"
            icon={<Eye className="h-3.5 w-3.5" />}
            title="View Advance History"
            onClick={() => {
              setSelectedAdvance(item);
              setViewAdvanceModalOpen(true);
            }}
          />
          {safeNum(item.remaining_balance) > 0 ? (
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                setSelectedAdvance(item);
                setSettleAmount(String(item.remaining_balance));
                setSettleRemarks('');
                setSettleAdvanceModalOpen(true);
              }}
            >
              Settle
            </Button>
          ) : (
            <span className="text-xs text-emerald-600 font-semibold flex items-center gap-1 self-center">
              <CheckCircle2 className="w-3.5 h-3.5" /> Cleared
            </span>
          )}
        </div>
      )
    }
  ];

  // Table Columns: Bank Reconciliation
  const reconciliationColumns = [
    {
      key: 'external_reference',
      label: 'External UTR / Ref',
      render: (r) => <span className="font-mono text-xs font-semibold">{safeText(r.external_reference)}</span>
    },
    {
      key: 'statement_date',
      label: 'Statement Date',
      render: (r) => <span>{r.statement_date ? new Date(r.statement_date).toLocaleDateString() : '—'}</span>
    },
    {
      key: 'amount',
      label: 'Amount',
      render: (r) => (
        <span className="font-bold text-slate-900">
          ₹{safeNum(r.amount).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
        </span>
      )
    },
    {
      key: 'description',
      label: 'Narration / Description',
      render: (r) => <span className="text-xs text-content-secondary line-clamp-1">{safeText(r.description, 'N/A')}</span>
    },
    {
      key: 'match_status',
      label: 'Reconciliation Status',
      render: (r) => {
        const ms = safeText(r.match_status).toUpperCase();
        if (ms === 'MATCHED') {
          return (
            <Badge variant="success" className="gap-1">
              <CheckCircle className="w-3 h-3" /> MATCHED
            </Badge>
          );
        }
        if (ms === 'DISCREPANCY') {
          return (
            <Badge variant="danger" className="gap-1">
              <AlertCircle className="w-3 h-3" /> DISCREPANCY
            </Badge>
          );
        }
        return <Badge variant="warning">UNRECONCILED</Badge>;
      }
    }
  ];

  // Filtered Transactions
  const filteredTransactions = useMemo(() => {
    return (transactions || []).filter(t => {
      const matchType = typeFilter === 'ALL' || t.transaction_type === typeFilter;
      const matchStatus = statusFilter === 'ALL' || safeText(t.status).toUpperCase() === statusFilter;
      return matchType && matchStatus;
    });
  }, [transactions, typeFilter, statusFilter]);

  return (
    <div className="space-y-6 font-v2">
      <KhataSubNav />
      {/* ─── Top Header ─── */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <h1 className="text-2xl font-semibold text-[#1C1F22]">Payments &amp; Settlements</h1>
            <span className="text-xs px-2.5 py-0.5 rounded-[5px] font-medium bg-[#ECEAE4] text-[#1C1F22] border border-[#E2DFD7]">
              Enterprise FinTech
            </span>
          </div>
          <p className="text-sm text-content-secondary mt-1">
            Authoritative fleet treasury, driver advances, vendor settlements, proof validation & automated reconciliation.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            icon={<RefreshCw className={cn("h-4 w-4", refreshing && "animate-spin")} />}
            onClick={() => {
              setRefreshing(true);
              loadData();
            }}
          >
            Refresh
          </Button>
          <Button
            variant="primary"
            icon={<Plus className="h-4 w-4" />}
            onClick={() => setNewPayoutModalOpen(true)}
          >
            New Payout
          </Button>
        </div>
      </div>

      {/* ─── Error Banner (surfaces API failures instead of hiding them) ─── */}
      {loadError && (
        <div className="p-4 rounded-xl border border-rose-300 bg-rose-50 text-rose-900 flex items-center justify-between gap-4">
          <div className="flex items-start gap-3">
            <AlertTriangle className="w-5 h-5 text-rose-600 mt-0.5 flex-shrink-0" />
            <div>
              <div className="font-bold text-sm">{loadError.title}</div>
              <div className="text-xs text-rose-800 mt-0.5">{loadError.message}</div>
            </div>
          </div>
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              setRefreshing(true);
              loadData();
            }}
          >
            Retry
          </Button>
        </div>
      )}

      {/* ─── Executive KPI Cards (6 Cards) ─── */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-4">
        <Card className="p-4 border-l-4 border-l-emerald-500 shadow-sm">
          <div className="flex items-center justify-between text-content-secondary">
            <span className="text-[10px] font-bold uppercase tracking-wider">Disbursed (Today)</span>
            <DollarSign className="w-4 h-4 text-emerald-600" />
          </div>
          <h3 className="text-xl font-extrabold text-content mt-2">
            ₹{safeNum(analytics?.disbursed_today).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
          </h3>
          <span className="text-[10px] text-emerald-600 font-semibold flex items-center gap-0.5 mt-1">
            <CheckCircle2 className="w-3 h-3" /> Live Verified
          </span>
        </Card>

        <Card className="p-4 border-l-4 border-l-blue-500 shadow-sm">
          <div className="flex items-center justify-between text-content-secondary">
            <span className="text-[10px] font-bold uppercase tracking-wider">Disbursed (Month)</span>
            <Calendar className="w-4 h-4 text-blue-600" />
          </div>
          <h3 className="text-xl font-extrabold text-content mt-2">
            ₹{safeNum(analytics?.disbursed_this_month).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
          </h3>
          <span className="text-[10px] text-content-secondary mt-1">Current Calendar Month</span>
        </Card>

        <Card className="p-4 border-l-4 border-l-amber-500 shadow-sm">
          <div className="flex items-center justify-between text-content-secondary">
            <span className="text-[10px] font-bold uppercase tracking-wider">Pending Approvals</span>
            <Clock className="w-4 h-4 text-amber-600" />
          </div>
          <h3 className="text-xl font-extrabold text-content mt-2">
            ₹{safeNum(analytics?.pending_approvals_amount).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
          </h3>
          <span className="text-[10px] text-amber-700 font-bold mt-1">
            {safeNum(analytics?.pending_approvals_count)} Requests in Queue
          </span>
        </Card>

        <Card className="p-4 border-l-4 border-l-rose-500 shadow-sm">
          <div className="flex items-center justify-between text-content-secondary">
            <span className="text-[10px] font-bold uppercase tracking-wider">Total Liability</span>
            <AlertTriangle className="w-4 h-4 text-rose-600" />
          </div>
          <h3 className="text-xl font-extrabold text-content mt-2">
            ₹{safeNum(analytics?.total_outstanding_amount).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
          </h3>
          <span className="text-[10px] text-rose-600 font-semibold mt-1">Pending Liabilities</span>
        </Card>

        <Card className="p-4 border-l-4 border-l-purple-500 shadow-sm">
          <div className="flex items-center justify-between text-content-secondary">
            <span className="text-[10px] font-bold uppercase tracking-wider">Driver Advances</span>
            <Users className="w-4 h-4 text-purple-600" />
          </div>
          <h3 className="text-xl font-extrabold text-content mt-2">
            ₹{safeNum(analytics?.active_advances_amount).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
          </h3>
          <span className="text-[10px] text-purple-700 font-bold mt-1">
            {safeNum(analytics?.active_advances_count)} Active Balances
          </span>
        </Card>

        <Card className="p-4 border-l-4 border-l-teal-500 shadow-sm">
          <div className="flex items-center justify-between text-content-secondary">
            <span className="text-[10px] font-bold uppercase tracking-wider">Active Vendors</span>
            <Building2 className="w-4 h-4 text-teal-600" />
          </div>
          <h3 className="text-xl font-extrabold text-content mt-2">
            {safeNum(analytics?.verified_vendors_count)} <span className="text-sm font-normal text-content-secondary">/ {safeNum(analytics?.total_vendors_count)}</span>
          </h3>
          <span className="text-[10px] text-teal-700 font-bold mt-1">Verified KYC Partners</span>
        </Card>
      </div>

      {/* ─── Navigation Tabs ─── */}
      <div className="flex border-b border-border space-x-6 overflow-x-auto">
        {[
          { id: 'transactions', label: 'Settlements & Transactions', icon: Layers, count: (transactions || []).length },
          { id: 'vendors', label: 'Vendor Directory', icon: Building2, count: (vendors || []).length },
          { id: 'approvals', label: 'Approval Requests', icon: Clock, count: (approvals || []).filter(a => safeText(a.status) === 'PENDING').length },
          { id: 'advances', label: 'Driver Advances', icon: Users, count: (advances || []).length },
          { id: 'reconciliation', label: 'Bank Reconciliation', icon: ArrowRightLeft, count: (reconciliation || []).length },
          { id: 'reports', label: 'Financial Reports', icon: PieIcon }
        ].map((tab) => {
          const Icon = tab.icon;
          const isActive = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={cn(
                "flex items-center gap-2 py-3 px-1 border-b-2 font-medium text-sm transition-colors whitespace-nowrap",
                isActive
                  ? "border-emerald-600 text-emerald-700 font-bold"
                  : "border-transparent text-content-secondary hover:text-content hover:border-border"
              )}
            >
              <Icon className="w-4 h-4" />
              <span>{tab.label}</span>
              {tab.count !== undefined && (
                <span className={cn(
                  "text-xs px-2 py-0.5 rounded-full",
                  isActive ? "bg-emerald-100 text-emerald-800" : "bg-slate-100 text-slate-600"
                )}>
                  {tab.count}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* ─── Tab 1: Transactions ─── */}
      {activeTab === 'transactions' && (
        <TabErrorBoundary name="Settlements & Transactions">
          <Card className="p-6">
            <div className="flex flex-col sm:flex-row justify-between items-center gap-4 mb-6">
              <div className="w-full sm:w-80">
                <SearchBox
                  value={search}
                  onChange={setSearch}
                  placeholder="Search recipient, UTR, ref #..."
                />
              </div>
              <div className="flex items-center gap-2 w-full sm:w-auto">
                <Select
                  value={typeFilter}
                  onChange={(e) => setTypeFilter(e.target.value)}
                  className="w-44 text-xs"
                >
                  <option value="ALL">All Categories</option>
                  {TRANSACTION_TYPES.map(t => (
                    <option key={t.value} value={t.value}>{t.label}</option>
                  ))}
                </Select>

                <Select
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value)}
                  className="w-36 text-xs"
                >
                  <option value="ALL">All Statuses</option>
                  <option value="COMPLETED">Completed</option>
                  <option value="PENDING">Pending</option>
                  <option value="FAILED">Failed</option>
                </Select>
              </div>
            </div>

            {loading ? (
              <SkeletonTable columns={7} rows={6} />
            ) : filteredTransactions.length === 0 ? (
              <EmptyState
                icon={<CreditCard className="w-8 h-8 text-content-muted" />}
                title="No Financial Transactions Found"
                description="Disburse a new vendor settlement or driver advance to record authoritative ledger transactions."
                action={
                  <Button variant="primary" onClick={() => setNewPayoutModalOpen(true)}>
                    New Payout
                  </Button>
                }
              />
            ) : (
              <Table
                columns={transactionColumns}
                data={filteredTransactions}
                keyExtractor={(item, idx) => item.business_id || item.id || `txn-${idx}`}
              />
            )}
          </Card>
        </TabErrorBoundary>
      )}

      {/* ─── Tab 2: Vendor Directory ─── */}
      {activeTab === 'vendors' && (
        <TabErrorBoundary name="Vendor Directory">
          <Card className="p-6">
            <div className="flex flex-col sm:flex-row justify-between items-center gap-4 mb-6">
              <div className="w-full sm:w-80">
                <SearchBox
                  value={search}
                  onChange={setSearch}
                  placeholder="Search vendor name, GSTIN, PAN..."
                />
              </div>
              <Button
                variant="primary"
                icon={<Plus className="w-4 h-4" />}
                onClick={() => {
                  resetVendorForm();
                  setAddVendorModalOpen(true);
                }}
              >
                Add Vendor
              </Button>
            </div>

            {loading ? (
              <SkeletonTable columns={7} rows={5} />
            ) : (vendors || []).length === 0 ? (
              <EmptyState
                icon={<Building2 className="w-8 h-8 text-content-muted" />}
                title="No Vendors Registered"
                description="Onboard fuel stations, workshops, parts suppliers and logistics partners."
                action={
                  <Button variant="primary" onClick={() => {
                    resetVendorForm();
                    setAddVendorModalOpen(true);
                  }}>
                    Add First Vendor
                  </Button>
                }
              />
            ) : (
              <Table
                columns={vendorColumns}
                data={vendors}
                keyExtractor={(v, idx) => v.id || v.business_id || `ven-${idx}`}
              />
            )}
          </Card>
        </TabErrorBoundary>
      )}

      {/* ─── Tab 3: Approval Requests ─── */}
      {activeTab === 'approvals' && (
        <TabErrorBoundary name="Approval Requests">
          <Card className="p-6">
            <div className="flex justify-between items-center mb-6">
              <div>
                <h3 className="font-bold text-lg text-content">Centralized Approval Queue</h3>
                <p className="text-xs text-content-secondary">Segregated review for driver advances, settlements, and expense claims.</p>
              </div>
            </div>

            {loading ? (
              <SkeletonTable columns={7} rows={4} />
            ) : (approvals || []).length === 0 ? (
              <EmptyState
                icon={<CheckCircle2 className="w-8 h-8 text-content-muted" />}
                title="Approval Queue is Clear"
                description="All pending payouts and driver requests have been processed."
              />
            ) : (
              <Table
                columns={approvalColumns}
                data={approvals}
                keyExtractor={(a, idx) => a.business_id || a.id || `appr-${idx}`}
              />
            )}
          </Card>
        </TabErrorBoundary>
      )}

      {/* ─── Tab 4: Driver Advances ─── */}
      {activeTab === 'advances' && (
        <TabErrorBoundary name="Driver Advances">
          <Card className="p-6">
            <div className="flex justify-between items-center mb-6">
              <div>
                <h3 className="font-bold text-lg text-content">Driver Cash & Fuel Advances</h3>
                <p className="text-xs text-content-secondary">Track disbursed advances, settled expenses, and remaining wallet balance.</p>
              </div>
              <Button
                variant="primary"
                icon={<Plus className="w-4 h-4" />}
                onClick={() => setIssueAdvanceModalOpen(true)}
              >
                Issue Advance
              </Button>
            </div>

            {loading ? (
              <SkeletonTable columns={8} rows={4} />
            ) : (advances || []).length === 0 ? (
              <EmptyState
                icon={<Users className="w-8 h-8 text-content-muted" />}
                title="No Driver Advances Recorded"
                description="Issue cash or fuel advances to drivers for on-road trips and operational expenses."
                action={
                  <Button variant="primary" onClick={() => setIssueAdvanceModalOpen(true)}>
                    Issue First Advance
                  </Button>
                }
              />
            ) : (
              <Table
                columns={advanceColumns}
                data={advances}
                keyExtractor={(adv, idx) => adv.business_id || adv.id || `adv-${idx}`}
              />
            )}
          </Card>
        </TabErrorBoundary>
      )}

      {/* ─── Tab 5: Bank Reconciliation ─── */}
      {activeTab === 'reconciliation' && (
        <TabErrorBoundary name="Bank Reconciliation">
          <div className="space-y-6">
            <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
              <Card className="p-4 border-l-4 border-l-emerald-500">
                <span className="text-[10px] font-bold uppercase text-content-secondary">Matched Transactions</span>
                <h3 className="text-2xl font-extrabold text-content mt-1">
                  {(reconciliation || []).filter(r => safeText(r.match_status).toUpperCase() === 'MATCHED').length}
                </h3>
                <span className="text-xs text-emerald-600 font-semibold">100% Reconciled to Ledger</span>
              </Card>

              <Card className="p-4 border-l-4 border-l-rose-500">
                <span className="text-[10px] font-bold uppercase text-content-secondary">Discrepancies</span>
                <h3 className="text-2xl font-extrabold text-content mt-1">
                  {(reconciliation || []).filter(r => safeText(r.match_status).toUpperCase() === 'DISCREPANCY').length}
                </h3>
                <span className="text-xs text-rose-600 font-semibold">Requires Investigation</span>
              </Card>

              <Card className="p-4 border-l-4 border-l-amber-500">
                <span className="text-[10px] font-bold uppercase text-content-secondary">Unmatched Records</span>
                <h3 className="text-2xl font-extrabold text-content mt-1">
                  {(reconciliation || []).filter(r => safeText(r.match_status).toUpperCase() === 'UNRECONCILED').length}
                </h3>
                <span className="text-xs text-amber-700 font-semibold">Awaiting Statement Matching</span>
              </Card>
            </div>

            <Card className="p-6">
              <div className="flex justify-between items-center mb-6">
                <div>
                  <h3 className="font-bold text-lg text-content">Bank Statement Matching</h3>
                  <p className="text-xs text-content-secondary">Import bank CSV statements to auto-match UTR references against internal disbursements.</p>
                </div>
                <Button
                  variant="outline"
                  icon={<FileSpreadsheet className="w-4 h-4" />}
                  onClick={() => setReconcileModalOpen(true)}
                >
                  Import Statement
                </Button>
              </div>

              {(reconciliation || []).length === 0 ? (
                <EmptyState
                  icon={<FileSpreadsheet className="w-8 h-8 text-content-muted" />}
                  title="No Bank Statements Imported"
                  description="Import your bank or payment gateway statements to automatically reconcile disbursed payments."
                  action={
                    <Button variant="primary" onClick={() => setReconcileModalOpen(true)}>
                      Import Statement
                    </Button>
                  }
                />
              ) : (
                <Table
                  columns={reconciliationColumns}
                  data={reconciliation}
                  keyExtractor={(r, idx) => r.id || r.external_reference || `rec-${idx}`}
                />
              )}
            </Card>
          </div>
        </TabErrorBoundary>
      )}

      {/* ─── Tab 6: Financial Reports ─── */}
      {activeTab === 'reports' && (
        <TabErrorBoundary name="Financial Reports">
          <div className="space-y-6">
            <div className="flex flex-col sm:flex-row justify-between items-center gap-4 bg-white p-4 rounded-xl border border-border shadow-sm">
              <div className="flex items-center gap-3">
                <Calendar className="w-5 h-5 text-emerald-600" />
                <div>
                  <h4 className="font-bold text-sm text-content">Reporting Period</h4>
                  <p className="text-xs text-content-secondary">Filter financial metrics and export ledger distributions.</p>
                </div>
              </div>
              <div className="flex items-center gap-2">
                <Select
                  value={reportDateRange}
                  onChange={(e) => setReportDateRange(e.target.value)}
                  className="w-40 text-xs"
                >
                  <option value="THIS_MONTH">This Month</option>
                  <option value="7D">Last 7 Days</option>
                  <option value="30D">Last 30 Days</option>
                  <option value="ALL_TIME">All Time</option>
                </Select>
                <Button
                  variant="primary"
                  icon={<Download className="w-4 h-4" />}
                  onClick={handleExportReport}
                >
                  Export Report (CSV)
                </Button>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <Card className="p-6">
                <h3 className="font-bold text-base text-content mb-4 flex items-center gap-2">
                  <PieIcon className="w-4 h-4 text-emerald-600" /> Payment Method Breakdown
                </h3>
                <div className="space-y-3">
                  {Object.entries(analytics?.method_distribution || {}).map(([method, amt]) => (
                    <div key={method} className="flex justify-between items-center p-2 rounded bg-slate-50 border border-slate-100">
                      <span className="font-mono text-xs font-bold text-slate-700">{safeText(method)}</span>
                      <span className="font-bold text-slate-900">₹{safeNum(amt).toLocaleString('en-IN', { minimumFractionDigits: 2 })}</span>
                    </div>
                  ))}
                  {Object.keys(analytics?.method_distribution || {}).length === 0 && (
                    <div className="text-xs text-content-secondary italic">No completed payouts recorded yet.</div>
                  )}
                </div>
              </Card>

              <Card className="p-6">
                <h3 className="font-bold text-base text-content mb-4 flex items-center gap-2">
                  <Layers className="w-4 h-4 text-blue-600" /> Category Distribution
                </h3>
                <div className="space-y-3">
                  {Object.entries(analytics?.category_distribution || {}).map(([cat, amt]) => (
                    <div key={cat} className="flex justify-between items-center p-2 rounded bg-slate-50 border border-slate-100">
                      <span className="text-xs font-semibold text-slate-700">{safeText(cat).replace(/_/g, ' ')}</span>
                      <span className="font-bold text-slate-900">₹{safeNum(amt).toLocaleString('en-IN', { minimumFractionDigits: 2 })}</span>
                    </div>
                  ))}
                  {Object.keys(analytics?.category_distribution || {}).length === 0 && (
                    <div className="text-xs text-content-secondary italic">No category data available.</div>
                  )}
                </div>
              </Card>
            </div>

            <Card className="p-6">
              <h3 className="font-bold text-base text-content mb-4 flex items-center gap-2">
                <TrendingUp className="w-4 h-4 text-emerald-600" /> 7-Day Settlement Trend
              </h3>
              <div className="grid grid-cols-2 sm:grid-cols-7 gap-3">
                {(analytics?.recent_trends || []).map((t, idx) => (
                  <div key={idx} className="p-3 bg-slate-50 rounded border border-slate-200 text-center">
                    <div className="text-[10px] text-content-secondary font-semibold">{safeText(t.date)}</div>
                    <div className="text-sm font-extrabold text-slate-900 mt-1">₹{safeNum(t.amount).toLocaleString('en-IN')}</div>
                    <div className="text-[10px] text-emerald-700 font-bold mt-0.5">{safeNum(t.count)} txns</div>
                  </div>
                ))}
                {(analytics?.recent_trends || []).length === 0 && (
                  <div className="col-span-7 text-xs text-content-secondary text-center py-4">No disbursements recorded in the last 7 days.</div>
                )}
              </div>
            </Card>
          </div>
        </TabErrorBoundary>
      )}

      {/* ─── MODAL 1: New Payout / Settlement ─── */}
      <Modal
        open={newPayoutModalOpen}
        isOpen={newPayoutModalOpen}
        onClose={() => setNewPayoutModalOpen(false)}
        title="Disburse Payout / Settlement"
      >
        <form onSubmit={handleCreatePayout} className="space-y-4">
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Recipient Type</label>
              <Select value={recipientType} onChange={(e) => setRecipientType(e.target.value)}>
                <option value="VENDOR">Vendor</option>
                <option value="DRIVER">Driver</option>
                <option value="EMPLOYEE">Employee</option>
                <option value="OTHER">Other</option>
              </Select>
            </div>
            <div>
              <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Transaction Category</label>
              <Select value={payoutType} onChange={(e) => setPayoutType(e.target.value)}>
                {TRANSACTION_TYPES.map(t => (
                  <option key={t.value} value={t.value}>{t.label}</option>
                ))}
              </Select>
            </div>
          </div>

          <div>
            <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Recipient Name</label>
            <Input
              value={recipientName}
              onChange={(e) => setRecipientName(e.target.value)}
              placeholder="e.g. Bharat Petroleum / Driver Name"
              required
            />
          </div>

          <div className="grid grid-cols-3 gap-3">
            <div>
              <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Gross Amount (₹)</label>
              <Input
                type="number"
                step="0.01"
                value={grossAmount}
                onChange={(e) => setGrossAmount(e.target.value)}
                placeholder="0.00"
                required
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Deductions (₹)</label>
              <Input
                type="number"
                step="0.01"
                value={deductions}
                onChange={(e) => setDeductions(e.target.value)}
                placeholder="0.00"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Adjustments (₹)</label>
              <Input
                type="number"
                step="0.01"
                value={adjustments}
                onChange={(e) => setAdjustments(e.target.value)}
                placeholder="0.00"
              />
            </div>
          </div>

          <div className="p-3 bg-emerald-50 border border-emerald-200 rounded-lg flex justify-between items-center">
            <span className="text-xs font-bold text-emerald-900 uppercase">Calculated Net Payout</span>
            <span className="text-lg font-extrabold text-emerald-800">
              ₹{netAmount.toLocaleString('en-IN', { minimumFractionDigits: 2 })}
            </span>
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Payment Method</label>
              <Select value={paymentMethod} onChange={(e) => setPaymentMethod(e.target.value)}>
                {PAYMENT_METHODS.map(m => (
                  <option key={m} value={m}>{m}</option>
                ))}
              </Select>
            </div>
            <div>
              <label className="block text-xs font-bold text-content-secondary uppercase mb-1">UTR / Ref Number</label>
              <Input
                value={paymentReference}
                onChange={(e) => setPaymentReference(e.target.value)}
                placeholder="Bank UTR or Cheque #"
              />
            </div>
          </div>

          {/* Proof of Payment (PoP) Upload Controls */}
          <div className="p-3 bg-slate-50 border border-slate-200 rounded-lg space-y-2">
            <div className="flex justify-between items-center">
              <label className="block text-xs font-bold text-content-secondary uppercase">
                Proof of Payment (PoP)
              </label>
              <span className={cn(
                "text-[10px] font-bold px-2 py-0.5 rounded",
                requiresProof ? "bg-amber-100 text-amber-800" : "bg-slate-200 text-slate-700"
              )}>
                {requiresProof ? "MANDATORY FOR ELECTRONIC" : "OPTIONAL FOR CASH"}
              </span>
            </div>

            <input
              ref={fileInputRef}
              type="file"
              accept=".pdf,.jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp,application/pdf"
              onChange={(e) => handleProofChange(e.target.files?.[0] || null)}
              className="text-xs block w-full text-slate-500 file:mr-3 file:py-1.5 file:px-3 file:rounded-md file:border-0 file:text-xs file:font-semibold file:bg-emerald-100 file:text-emerald-800 hover:file:bg-emerald-200 cursor-pointer"
            />

            {proofFile && (
              <div className="mt-2 p-2 bg-white rounded border border-emerald-200 flex items-center justify-between">
                <div className="flex items-center gap-2">
                  {proofPreview ? (
                    <img src={proofPreview} alt="Preview" className="w-10 h-10 object-cover rounded border" />
                  ) : (
                    <FileText className="w-8 h-8 text-emerald-600" />
                  )}
                  <div>
                    <span className="text-xs font-semibold text-slate-800 block truncate max-w-[200px]">
                      {proofFile.name}
                    </span>
                    <span className="text-[10px] text-content-secondary">
                      {(proofFile.size / 1024).toFixed(1)} KB
                    </span>
                  </div>
                </div>
                <div className="flex items-center gap-1">
                  <Button
                    variant="ghost"
                    size="sm"
                    className="text-slate-600 hover:bg-slate-100 text-xs px-2"
                    onClick={() => fileInputRef.current?.click()}
                  >
                    Replace
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="text-rose-600 hover:bg-rose-50 text-xs px-2"
                    onClick={() => handleProofChange(null)}
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </Button>
                </div>
              </div>
            )}
          </div>

          <div>
            <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Remarks / Ledger Notes</label>
            <Input
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Trip ref, fuel voucher details, workshop job order..."
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" type="button" onClick={() => setNewPayoutModalOpen(false)}>
              Cancel
            </Button>
            <Button variant="primary" type="submit" disabled={submitting}>
              {submitting ? 'Executing & Posting...' : 'Disburse & Post Ledger'}
            </Button>
          </div>
        </form>
      </Modal>

      {/* ─── MODAL 2: Add Vendor ─── */}
      <Modal
        open={addVendorModalOpen}
        isOpen={addVendorModalOpen}
        onClose={() => setAddVendorModalOpen(false)}
        title="Register Fleet Vendor"
      >
        <form onSubmit={handleCreateVendor} className="space-y-4">
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Display Name</label>
              <Input
                value={vendorDisplayName}
                onChange={(e) => setVendorDisplayName(e.target.value)}
                placeholder="e.g. Shri Balaji Tyres"
                required
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Category</label>
              <Select value={vendorCategory} onChange={(e) => setVendorCategory(e.target.value)}>
                {VENDOR_CATEGORIES.map(c => (
                  <option key={c} value={c}>{c.replace(/_/g, ' ')}</option>
                ))}
              </Select>
            </div>
          </div>

          <div>
            <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Legal Business Name</label>
            <Input
              value={vendorLegalName}
              onChange={(e) => setVendorLegalName(e.target.value)}
              placeholder="As per GSTIN / PAN"
            />
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Contact Person</label>
              <Input
                value={vendorContact}
                onChange={(e) => setVendorContact(e.target.value)}
                placeholder="Manager name"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Phone Number</label>
              <Input
                value={vendorPhone}
                onChange={(e) => setVendorPhone(e.target.value)}
                placeholder="+91..."
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-bold text-content-secondary uppercase mb-1">GSTIN</label>
              <Input
                value={vendorGstin}
                onChange={(e) => setVendorGstin(e.target.value)}
                placeholder="22AAAAA0000A1Z5"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-content-secondary uppercase mb-1">PAN Number</label>
              <Input
                value={vendorPan}
                onChange={(e) => setVendorPan(e.target.value)}
                placeholder="ABCDE1234F"
              />
            </div>
          </div>

          <div className="p-3 bg-slate-50 border border-slate-200 rounded-lg space-y-3">
            <span className="text-xs font-bold text-content-secondary uppercase block">Banking Coordinates (Encrypted & Masked)</span>
            <Input
              value={vendorBankHolder}
              onChange={(e) => setVendorBankHolder(e.target.value)}
              placeholder="Bank Account Holder Name"
            />
            <div className="grid grid-cols-2 gap-3">
              <Input
                value={vendorBankName}
                onChange={(e) => setVendorBankName(e.target.value)}
                placeholder="Bank Name (e.g. HDFC)"
              />
              <Input
                value={vendorBankIfsc}
                onChange={(e) => setVendorBankIfsc(e.target.value)}
                placeholder="IFSC Code (e.g. HDFC0001234)"
              />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <Input
                value={vendorBankAcc}
                onChange={(e) => setVendorBankAcc(e.target.value)}
                placeholder="Account Number"
              />
              <Input
                value={vendorUpi}
                onChange={(e) => setVendorUpi(e.target.value)}
                placeholder="UPI ID / VPA"
              />
            </div>
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" type="button" onClick={() => setAddVendorModalOpen(false)}>
              Cancel
            </Button>
            <Button variant="primary" type="submit" disabled={submitting}>
              {submitting ? 'Registering...' : 'Save Vendor'}
            </Button>
          </div>
        </form>
      </Modal>

      {/* ─── MODAL 3: Edit Vendor ─── */}
      <Modal
        open={editVendorModalOpen}
        isOpen={editVendorModalOpen}
        onClose={() => setEditVendorModalOpen(false)}
        title={`Edit Vendor — ${selectedVendor?.display_name || ''}`}
      >
        <form onSubmit={handleUpdateVendorSubmit} className="space-y-4">
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Display Name</label>
              <Input
                value={vendorDisplayName}
                onChange={(e) => setVendorDisplayName(e.target.value)}
                required
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Category</label>
              <Select value={vendorCategory} onChange={(e) => setVendorCategory(e.target.value)}>
                {VENDOR_CATEGORIES.map(c => (
                  <option key={c} value={c}>{c.replace(/_/g, ' ')}</option>
                ))}
              </Select>
            </div>
          </div>

          <div>
            <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Legal Business Name</label>
            <Input
              value={vendorLegalName}
              onChange={(e) => setVendorLegalName(e.target.value)}
            />
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Contact Person</label>
              <Input
                value={vendorContact}
                onChange={(e) => setVendorContact(e.target.value)}
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Phone Number</label>
              <Input
                value={vendorPhone}
                onChange={(e) => setVendorPhone(e.target.value)}
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-bold text-content-secondary uppercase mb-1">GSTIN</label>
              <Input
                value={vendorGstin}
                onChange={(e) => setVendorGstin(e.target.value)}
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-content-secondary uppercase mb-1">PAN Number</label>
              <Input
                value={vendorPan}
                onChange={(e) => setVendorPan(e.target.value)}
              />
            </div>
          </div>

          <div className="p-3 bg-slate-50 border border-slate-200 rounded-lg space-y-3">
            <span className="text-xs font-bold text-content-secondary uppercase block">Banking Coordinates</span>
            <Input
              value={vendorBankHolder}
              onChange={(e) => setVendorBankHolder(e.target.value)}
              placeholder="Account Holder Name"
            />
            <div className="grid grid-cols-2 gap-3">
              <Input
                value={vendorBankName}
                onChange={(e) => setVendorBankName(e.target.value)}
                placeholder="Bank Name"
              />
              <Input
                value={vendorBankIfsc}
                onChange={(e) => setVendorBankIfsc(e.target.value)}
                placeholder="IFSC"
              />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <Input
                value={vendorBankAcc}
                onChange={(e) => setVendorBankAcc(e.target.value)}
                placeholder={selectedVendor?.bank_account_masked ? `Leave blank to keep ${selectedVendor.bank_account_masked}` : 'Account Number'}
              />
              <Input
                value={vendorUpi}
                onChange={(e) => setVendorUpi(e.target.value)}
                placeholder="UPI ID"
              />
            </div>
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" type="button" onClick={() => setEditVendorModalOpen(false)}>
              Cancel
            </Button>
            <Button variant="primary" type="submit" disabled={submitting}>
              {submitting ? 'Saving...' : 'Update Vendor'}
            </Button>
          </div>
        </form>
      </Modal>

      {/* ─── MODAL 4: View Vendor Details ─── */}
      <Modal
        open={viewVendorModalOpen}
        isOpen={viewVendorModalOpen}
        onClose={() => setViewVendorModalOpen(false)}
        title={`Vendor Profile — ${selectedVendor?.display_name || ''}`}
      >
        {selectedVendor && (
          <div className="space-y-4">
            <div className="p-4 bg-slate-50 border border-slate-200 rounded-lg space-y-3">
              <div className="flex justify-between items-center border-b pb-2">
                <div>
                  <div className="font-bold text-content text-base">{selectedVendor.display_name}</div>
                  <span className="text-xs text-content-secondary">{selectedVendor.legal_name || selectedVendor.display_name}</span>
                </div>
                <Badge variant={safeText(selectedVendor.kyc_status).toUpperCase() === 'VERIFIED' ? 'success' : 'warning'}>
                  {safeText(selectedVendor.kyc_status, 'PENDING')}
                </Badge>
              </div>

              <div className="grid grid-cols-2 gap-3 text-xs">
                <div>
                  <span className="text-content-secondary block">Category:</span>
                  <span className="font-medium">{safeText(selectedVendor.category).replace(/_/g, ' ')}</span>
                </div>
                <div>
                  <span className="text-content-secondary block">Total Disbursed:</span>
                  <span className="font-bold text-slate-900">₹{safeNum(selectedVendor.total_paid).toLocaleString('en-IN', { minimumFractionDigits: 2 })}</span>
                </div>
                <div>
                  <span className="text-content-secondary block">Contact Person:</span>
                  <span className="font-medium">{safeText(selectedVendor.contact_person, 'N/A')}</span>
                </div>
                <div>
                  <span className="text-content-secondary block">Phone:</span>
                  <span className="font-medium">{safeText(selectedVendor.mobile_number, 'N/A')}</span>
                </div>
                <div>
                  <span className="text-content-secondary block">GSTIN:</span>
                  <span className="font-mono">{safeText(selectedVendor.gstin, 'N/A')}</span>
                </div>
                <div>
                  <span className="text-content-secondary block">PAN:</span>
                  <span className="font-mono">{safeText(selectedVendor.pan, 'N/A')}</span>
                </div>
              </div>
            </div>

            <div className="p-4 bg-white border border-slate-200 rounded-lg space-y-2 text-xs">
              <span className="font-bold text-content-secondary uppercase block">Banking Coordinates</span>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <span className="text-content-secondary block">Account Holder:</span>
                  <span className="font-semibold">{safeText(selectedVendor.bank_account_holder, 'N/A')}</span>
                </div>
                <div>
                  <span className="text-content-secondary block">Bank:</span>
                  <span className="font-semibold">{safeText(selectedVendor.bank_name, 'N/A')}</span>
                </div>
                <div>
                  <span className="text-content-secondary block">Account:</span>
                  <span className="font-mono font-semibold">{safeText(selectedVendor.bank_account_masked, '••••')}</span>
                </div>
                <div>
                  <span className="text-content-secondary block">IFSC:</span>
                  <span className="font-mono">{safeText(selectedVendor.bank_ifsc, 'N/A')}</span>
                </div>
                <div>
                  <span className="text-content-secondary block">UPI ID:</span>
                  <span className="font-mono">{safeText(selectedVendor.upi_id, 'N/A')}</span>
                </div>
              </div>
            </div>

            <div className="flex justify-end pt-2">
              <Button variant="outline" onClick={() => setViewVendorModalOpen(false)}>
                Close
              </Button>
            </div>
          </div>
        )}
      </Modal>

      {/* ─── MODAL 5: Issue Advance ─── */}
      <Modal
        open={issueAdvanceModalOpen}
        isOpen={issueAdvanceModalOpen}
        onClose={() => setIssueAdvanceModalOpen(false)}
        title="Issue Driver Cash/Fuel Advance"
      >
        <form onSubmit={handleIssueAdvance} className="space-y-4">
          <div>
            <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Driver ID</label>
            <Input
              type="number"
              value={advanceDriverId}
              onChange={(e) => setAdvanceDriverId(e.target.value)}
              placeholder="Enter numeric Driver ID (e.g. 1)"
              required
            />
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Advance Amount (₹)</label>
              <Input
                type="number"
                step="0.01"
                value={advanceAmount}
                onChange={(e) => setAdvanceAmount(e.target.value)}
                placeholder="5000.00"
                required
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Disbursement Mode</label>
              <Select value={advanceMethod} onChange={(e) => setAdvanceMethod(e.target.value)}>
                <option value="CASH">Cash</option>
                <option value="UPI">UPI</option>
                <option value="BANK_TRANSFER">Bank Transfer</option>
              </Select>
            </div>
          </div>

          <div>
            <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Purpose</label>
            <Select value={advancePurpose} onChange={(e) => setAdvancePurpose(e.target.value)}>
              <option value="TRIP_EXPENSES">Trip Expenses</option>
              <option value="FUEL">Fuel</option>
              <option value="TOLL">Toll</option>
              <option value="FOOD_ALLOWANCE">Food Allowance</option>
              <option value="EMERGENCY">Emergency</option>
            </Select>
          </div>

          <div>
            <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Remarks</label>
            <Input
              value={advanceRemarks}
              onChange={(e) => setAdvanceRemarks(e.target.value)}
              placeholder="Trip route, purpose notes..."
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" type="button" onClick={() => setIssueAdvanceModalOpen(false)}>
              Cancel
            </Button>
            <Button variant="primary" type="submit" disabled={submitting}>
              {submitting ? 'Disbursing...' : 'Disburse Advance'}
            </Button>
          </div>
        </form>
      </Modal>

      {/* ─── MODAL 6: Settle Advance ─── */}
      <Modal
        open={settleAdvanceModalOpen}
        isOpen={settleAdvanceModalOpen}
        onClose={() => setSettleAdvanceModalOpen(false)}
        title={`Settle Advance #${selectedAdvance?.business_id || ''}`}
      >
        <form onSubmit={handleSettleAdvanceSubmit} className="space-y-4">
          <div className="p-3 bg-amber-50 border border-amber-200 rounded-lg">
            <div className="text-xs text-amber-900 font-bold uppercase">Active Outstanding Balance</div>
            <div className="text-xl font-extrabold text-amber-800">
              ₹{safeNum(selectedAdvance?.remaining_balance).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
            </div>
          </div>

          <div>
            <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Settlement Amount (₹)</label>
            <Input
              type="number"
              step="0.01"
              value={settleAmount}
              onChange={(e) => setSettleAmount(e.target.value)}
              placeholder="Amount to settle"
              required
            />
          </div>

          <div>
            <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Remarks</label>
            <Input
              value={settleRemarks}
              onChange={(e) => setSettleRemarks(e.target.value)}
              placeholder="Reconciled against verified trip expense bills..."
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" type="button" onClick={() => setSettleAdvanceModalOpen(false)}>
              Cancel
            </Button>
            <Button variant="primary" type="submit" disabled={submitting}>
              {submitting ? 'Settling...' : 'Confirm Settlement'}
            </Button>
          </div>
        </form>
      </Modal>

      {/* ─── MODAL 7: View Advance Details ─── */}
      <Modal
        open={viewAdvanceModalOpen}
        isOpen={viewAdvanceModalOpen}
        onClose={() => setViewAdvanceModalOpen(false)}
        title={`Advance Details — #${selectedAdvance?.business_id || ''}`}
      >
        {selectedAdvance && (
          <div className="space-y-4 text-xs">
            <div className="p-4 bg-slate-50 border border-slate-200 rounded-lg space-y-3">
              <div className="flex justify-between items-center border-b pb-2">
                <div>
                  <span className="text-content-secondary uppercase font-bold text-[10px]">Driver</span>
                  <div className="font-bold text-sm text-content">{safeText(selectedAdvance.driver_name)}</div>
                  <div className="text-content-secondary">{safeText(selectedAdvance.driver_phone || selectedAdvance.vehicle_plate, 'Unassigned')}</div>
                </div>
                <div className="text-right">
                  <span className="text-content-secondary uppercase font-bold text-[10px]">Remaining Balance</span>
                  <div className="font-extrabold text-amber-600 text-base">
                    ₹{safeNum(selectedAdvance.remaining_balance).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-3 gap-2">
                <div>
                  <span className="text-content-secondary block">Disbursed:</span>
                  <span className="font-semibold">₹{safeNum(selectedAdvance.disbursed_amount || selectedAdvance.amount).toLocaleString('en-IN')}</span>
                </div>
                <div>
                  <span className="text-content-secondary block">Settled:</span>
                  <span className="font-semibold text-emerald-700">₹{safeNum(selectedAdvance.settled_amount).toLocaleString('en-IN')}</span>
                </div>
                <div>
                  <span className="text-content-secondary block">Purpose:</span>
                  <span className="font-semibold">{safeText(selectedAdvance.purpose).replace(/_/g, ' ')}</span>
                </div>
              </div>
            </div>

            {selectedAdvance.remarks && (
              <div className="p-3 bg-white border border-slate-200 rounded">
                <span className="font-bold text-content-secondary block mb-1">Remarks</span>
                <p className="text-slate-800">{safeText(selectedAdvance.remarks)}</p>
              </div>
            )}

            <div className="flex justify-end pt-2">
              <Button variant="outline" onClick={() => setViewAdvanceModalOpen(false)}>
                Close
              </Button>
            </div>
          </div>
        )}
      </Modal>

      {/* ─── MODAL 8: Review Approval Request ─── */}
      <Modal
        open={approvalModalOpen}
        isOpen={approvalModalOpen}
        onClose={() => setApprovalModalOpen(false)}
        title={`Review Request #${selectedApproval?.business_id || ''}`}
      >
        <form onSubmit={handleReviewApprovalSubmit} className="space-y-4">
          <div className="p-3 bg-slate-50 border border-slate-200 rounded-lg">
            <div className="flex justify-between items-center">
              <div>
                <span className="text-xs text-content-secondary uppercase font-bold">Recipient</span>
                <div className="font-bold text-content">{safeText(selectedApproval?.recipient_name)}</div>
                <div className="text-[10px] text-content-secondary uppercase">{safeText(selectedApproval?.request_type).replace(/_/g, ' ')}</div>
              </div>
              <div className="text-right">
                <span className="text-xs text-content-secondary uppercase font-bold">Amount</span>
                <div className="font-extrabold text-emerald-800 text-lg">
                  ₹{safeNum(selectedApproval?.amount).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                </div>
              </div>
            </div>
          </div>

          <div className="grid grid-cols-3 gap-2">
            <button
              type="button"
              onClick={() => setApprovalDecision('APPROVE')}
              className={cn(
                "p-3 rounded-lg border text-center font-bold text-xs transition-all",
                approvalDecision === 'APPROVE'
                  ? "border-emerald-600 bg-emerald-50 text-emerald-800"
                  : "border-slate-200 bg-white text-slate-600"
              )}
            >
              <CheckCircle className="w-4 h-4 mx-auto mb-1 text-emerald-600" />
              Approve
            </button>
            <button
              type="button"
              onClick={() => setApprovalDecision('CORRECTION')}
              className={cn(
                "p-3 rounded-lg border text-center font-bold text-xs transition-all",
                approvalDecision === 'CORRECTION'
                  ? "border-amber-600 bg-amber-50 text-amber-800"
                  : "border-slate-200 bg-white text-slate-600"
              )}
            >
              <AlertCircle className="w-4 h-4 mx-auto mb-1 text-amber-600" />
              Correction
            </button>
            <button
              type="button"
              onClick={() => setApprovalDecision('REJECT')}
              className={cn(
                "p-3 rounded-lg border text-center font-bold text-xs transition-all",
                approvalDecision === 'REJECT'
                  ? "border-rose-600 bg-rose-50 text-rose-800"
                  : "border-slate-200 bg-white text-slate-600"
              )}
            >
              <XCircle className="w-4 h-4 mx-auto mb-1 text-rose-600" />
              Reject
            </button>
          </div>

          {approvalDecision === 'APPROVE' && (
            <div>
              <label className="block text-xs font-bold text-content-secondary uppercase mb-1">Bank Reference / UTR</label>
              <Input
                value={approvalReference}
                onChange={(e) => setApprovalReference(e.target.value)}
                placeholder="Enter transaction UTR"
              />
            </div>
          )}

          <div>
            <label className="block text-xs font-bold text-content-secondary uppercase mb-1">
              {approvalDecision === 'APPROVE' ? 'Approval Notes' : approvalDecision === 'CORRECTION' ? 'Correction Remarks (Mandatory)' : 'Rejection Reason (Mandatory)'}
            </label>
            <Input
              value={approvalRemarks}
              onChange={(e) => setApprovalRemarks(e.target.value)}
              placeholder="Notes for audit log..."
              required={approvalDecision !== 'APPROVE'}
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" type="button" onClick={() => setApprovalModalOpen(false)}>
              Cancel
            </Button>
            <Button
              variant={approvalDecision === 'APPROVE' ? 'primary' : approvalDecision === 'CORRECTION' ? 'secondary' : 'danger'}
              type="submit"
              disabled={submitting}
            >
              {submitting ? 'Processing...' : approvalDecision === 'APPROVE' ? 'Execute Approval' : approvalDecision === 'CORRECTION' ? 'Submit Correction' : 'Confirm Rejection'}
            </Button>
          </div>
        </form>
      </Modal>

      {/* ─── MODAL 9: View Approval Details ─── */}
      <Modal
        open={viewApprovalModalOpen}
        isOpen={viewApprovalModalOpen}
        onClose={() => setViewApprovalModalOpen(false)}
        title={`Request Details — #${selectedApproval?.business_id || ''}`}
      >
        {selectedApproval && (
          <div className="space-y-4 text-xs">
            <div className="p-4 bg-slate-50 border border-slate-200 rounded-lg space-y-2">
              <div className="flex justify-between items-center border-b pb-2">
                <div>
                  <div className="font-bold text-sm text-content">{safeText(selectedApproval.recipient_name)}</div>
                  <span className="text-content-secondary">{safeText(selectedApproval.recipient_type)}</span>
                </div>
                <div className="text-right font-extrabold text-emerald-800 text-base">
                  ₹{safeNum(selectedApproval.amount).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2 pt-1">
                <div>
                  <span className="text-content-secondary block">Type:</span>
                  <span className="font-semibold">{safeText(selectedApproval.request_type).replace(/_/g, ' ')}</span>
                </div>
                <div>
                  <span className="text-content-secondary block">Priority:</span>
                  <span className="font-semibold">{safeText(selectedApproval.priority, 'NORMAL')}</span>
                </div>
                <div>
                  <span className="text-content-secondary block">Requested At:</span>
                  <span>{selectedApproval.requested_at ? new Date(selectedApproval.requested_at).toLocaleString() : '—'}</span>
                </div>
                <div>
                  <span className="text-content-secondary block">Status:</span>
                  <Badge variant={safeText(selectedApproval.status) === 'PENDING' ? 'warning' : 'success'}>
                    {safeText(selectedApproval.status)}
                  </Badge>
                </div>
              </div>
            </div>

            {selectedApproval.reviewer_remarks && (
              <div className="p-3 bg-white border border-slate-200 rounded">
                <span className="font-bold text-content-secondary block mb-1">Reviewer Remarks</span>
                <p className="text-slate-800">{safeText(selectedApproval.reviewer_remarks)}</p>
              </div>
            )}

            <div className="flex justify-end pt-2">
              <Button variant="outline" onClick={() => setViewApprovalModalOpen(false)}>
                Close
              </Button>
            </div>
          </div>
        )}
      </Modal>

      {/* ─── MODAL 10: Import Bank Statement ─── */}
      <Modal
        open={reconcileModalOpen}
        isOpen={reconcileModalOpen}
        onClose={() => setReconcileModalOpen(false)}
        title="Import Bank Statement CSV"
      >
        <form onSubmit={handleImportReconciliation} className="space-y-4">
          <div className="p-3 bg-slate-50 border border-slate-200 rounded-lg space-y-2">
            <span className="text-xs font-bold text-content-secondary uppercase block">Option A: Upload Statement File (.csv)</span>
            <input
              ref={csvFileInputRef}
              type="file"
              accept=".csv,.txt"
              onChange={handleCsvFileSelect}
              className="text-xs block w-full text-slate-500 file:mr-3 file:py-1.5 file:px-3 file:rounded-md file:border-0 file:text-xs file:font-semibold file:bg-emerald-100 file:text-emerald-800 hover:file:bg-emerald-200 cursor-pointer"
            />
          </div>

          <div>
            <label className="block text-xs font-bold text-content-secondary uppercase mb-1">
              Option B: Paste CSV Entries (Format: <code>Reference/UTR, Amount, Narration</code> per line)
            </label>
            <textarea
              rows={6}
              value={csvContent}
              onChange={(e) => setCsvContent(e.target.value)}
              placeholder="UTR987654321, 15000.00, HP Petrol Pump Diesel&#10;UTR123456789, 4500.00, Driver Advance"
              className="w-full text-xs font-mono p-3 border border-border rounded-lg focus:outline-none focus:ring-1 focus:ring-emerald-500"
              required
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button variant="outline" type="button" onClick={() => setReconcileModalOpen(false)}>
              Cancel
            </Button>
            <Button variant="primary" type="submit" disabled={submitting}>
              {submitting ? 'Matching...' : 'Auto-Match Transactions'}
            </Button>
          </div>
        </form>
      </Modal>

      {/* ─── MODAL 11: Transaction Details Drawer ─── */}
      <Modal
        open={payoutDetailsModalOpen}
        isOpen={payoutDetailsModalOpen}
        onClose={() => setPayoutDetailsModalOpen(false)}
        title={`Transaction Details — #${selectedTransaction?.business_id || ''}`}
      >
        {selectedTransaction && (
          <div className="space-y-4">
            <div className="p-4 bg-slate-50 border border-slate-200 rounded-lg space-y-3">
              <div className="flex justify-between items-center border-b pb-2">
                <div>
                  <div className="text-xs text-content-secondary uppercase font-bold">Recipient</div>
                  <div className="font-bold text-content text-base">{safeText(selectedTransaction.recipient_name)}</div>
                  <span className="text-[10px] uppercase font-semibold text-content-secondary">{safeText(selectedTransaction.recipient_type)}</span>
                </div>
                <div className="text-right">
                  <div className="text-xs text-content-secondary uppercase font-bold">Net Disbursed</div>
                  <div className="text-xl font-extrabold text-emerald-800">
                    ₹{safeNum(selectedTransaction.net_amount).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-3 gap-2 text-xs">
                <div>
                  <span className="text-content-secondary">Gross Amount:</span>
                  <div className="font-semibold">₹{safeNum(selectedTransaction.gross_amount).toLocaleString('en-IN')}</div>
                </div>
                <div>
                  <span className="text-content-secondary">Deductions:</span>
                  <div className="font-semibold">₹{safeNum(selectedTransaction.deductions).toLocaleString('en-IN')}</div>
                </div>
                <div>
                  <span className="text-content-secondary">Adjustments:</span>
                  <div className="font-semibold">₹{safeNum(selectedTransaction.adjustments).toLocaleString('en-IN')}</div>
                </div>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-4 text-xs">
              <div>
                <span className="text-content-secondary block">Payment Method:</span>
                <span className="font-mono font-bold text-slate-800">{safeText(selectedTransaction.payment_method)}</span>
              </div>
              <div>
                <span className="text-content-secondary block">UTR / Payment Reference:</span>
                <span className="font-mono font-bold text-slate-800">{safeText(selectedTransaction.payment_reference, 'N/A')}</span>
              </div>
              <div>
                <span className="text-content-secondary block">Transaction Date:</span>
                <span className="font-medium text-slate-800">
                  {selectedTransaction.transaction_date ? new Date(selectedTransaction.transaction_date).toLocaleString() : '—'}
                </span>
              </div>
              <div>
                <span className="text-content-secondary block">Ledger Status:</span>
                <Badge variant={safeText(selectedTransaction.status) === 'COMPLETED' ? 'success' : 'warning'}>
                  {safeText(selectedTransaction.status)}
                </Badge>
              </div>
            </div>

            {selectedTransaction.remarks && (
              <div className="p-3 bg-white border border-slate-200 rounded text-xs">
                <span className="text-content-secondary block font-bold mb-1">Remarks / Purpose</span>
                <p className="text-slate-800">{safeText(selectedTransaction.remarks)}</p>
              </div>
            )}

            {/* Proof of Payment (PoP) Documents */}
            <div className="p-3 bg-slate-50 border border-slate-200 rounded-lg">
              <span className="text-xs font-bold text-content-secondary uppercase block mb-2">
                Proof of Payment Documents ({(selectedTransaction.proofs || []).length || safeNum(selectedTransaction.proof_count)})
              </span>
              {selectedTransaction.proofs && selectedTransaction.proofs.length > 0 ? (
                <div className="space-y-2">
                  {selectedTransaction.proofs.map((p, idx) => (
                    <div key={idx} className="flex justify-between items-center p-2 bg-white rounded border border-slate-200 text-xs">
                      <div>
                        <div className="font-semibold text-slate-800">{safeText(p.document_name)}</div>
                        <div className="text-[10px] text-content-secondary">Uploaded by {safeText(p.uploaded_by)}</div>
                      </div>
                      <a
                        href={p.file_url}
                        target="_blank"
                        rel="noreferrer"
                        className="flex items-center gap-1 text-emerald-700 hover:text-emerald-800 font-bold text-xs"
                      >
                        <ExternalLink className="w-3.5 h-3.5" /> View Proof
                      </a>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="text-xs text-content-secondary italic">
                  {safeText(selectedTransaction.payment_method) === 'CASH'
                    ? 'Cash transaction — physical receipt archived.'
                    : 'Pending verification document upload.'}
                </div>
              )}
            </div>

            <div className="flex justify-end pt-2">
              <Button variant="outline" onClick={() => setPayoutDetailsModalOpen(false)}>
                Close
              </Button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
