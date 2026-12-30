import React, { useState, useEffect, useRef } from 'react';
import {
  FileText, Eye, Upload, Download, Trash2, Truck, User, FileBadge,
  Calendar, ShieldCheck, CheckCircle, AlertTriangle, XCircle, Plus,
  Edit2, Building2, ExternalLink, Clock, Check, X, Search, Filter,
  RefreshCw, ChevronRight, File, ArrowLeft, AlertCircle, FileCheck
} from 'lucide-react';
import {
  getDocuments,
  getDocumentCategories,
  getPermitEntities,
  createPermitEntity,
  updatePermitEntity,
  deletePermitEntity,
  verifyDocument,
  uploadDocument,
  deleteDocument,
  updateDocumentMetadata,
  getExpirySummary,
  getExpiryConfig,
  updateExpiryConfig,
  triggerExpirySweep
} from '@/api/documentApi';
import { getVehicles } from '@/api/vehicleApi';
import { getDrivers } from '@/api/driverApi';
import { getStoredUser } from '@/api/authApi';
import { Table } from '@/components/ui/Table';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { SearchBox } from '@/components/shared/SearchBox';
import { SkeletonTable } from '@/components/ui/Skeleton';
import { ErrorState } from '@/components/shared/ErrorState';
import { EmptyState } from '@/components/shared/EmptyState';
import { useToast } from '@/components/ui/Toast';
import { Modal } from '@/components/ui/Modal';
import { Input, Select, TextArea } from '@/components/ui/Input';
import { FleetSubNav } from '@/components/shared/WorkspaceSubNav';
import { cn } from '@/utils/cn';

const MAX_FILE_SIZE = 10 * 1024 * 1024; // 10MB
const ALLOWED_EXTENSIONS = ['pdf', 'jpg', 'jpeg', 'png', 'webp'];

export default function Documents() {
  const { success, error } = useToast();
  const currentUser = getStoredUser();
  const isDriver = currentUser?.role?.toLowerCase() === 'driver';

  const [activeTab, setActiveTab] = useState('vehicles'); // 'vehicles' | 'drivers' | 'permits'
  const [vehicles, setVehicles] = useState([]);
  const [drivers, setDrivers] = useState([]);
  const [permitEntities, setPermitEntities] = useState([]);
  const [allDocs, setAllDocs] = useState([]);
  const [categoriesMap, setCategoriesMap] = useState({ vehicle: [], driver: [], permit_entity: [] });
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState(null);
  const [search, setSearch] = useState('');

  // Selected Entity Modal (view documents of a vehicle, driver, or permit entity)
  const [entityModalOpen, setEntityModalOpen] = useState(false);
  const [selectedEntity, setSelectedEntity] = useState(null);
  const [entityDocSearch, setEntityDocSearch] = useState('');

  // Upload Modal State
  const [uploadModalOpen, setUploadModalOpen] = useState(false);
  const [uploadTarget, setUploadTarget] = useState(null);
  const [docName, setDocName] = useState('');
  const [category, setCategory] = useState('');
  const [expiryDate, setExpiryDate] = useState('');
  const [documentNumber, setDocumentNumber] = useState('');
  const [issueDate, setIssueDate] = useState('');
  const [issuingAuthority, setIssuingAuthority] = useState('');
  const [isNonExpiring, setIsNonExpiring] = useState(false);
  const [nonExpiringJustification, setNonExpiringJustification] = useState('');
  const [selectedFile, setSelectedFile] = useState(null);
  const [dragOver, setDragOver] = useState(false);
  const [fileError, setFileError] = useState(null);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [submitting, setSubmitting] = useState(false);
  const fileInputRef = useRef(null);

  // Expiry Dashboard & Reminder Settings State
  const [expirySummary, setExpirySummary] = useState(null);
  const [reminderModalOpen, setReminderModalOpen] = useState(false);
  const [reminderDaysInput, setReminderDaysInput] = useState('30, 15, 7, 1, 0');
  const [autoNotifyDriver, setAutoNotifyDriver] = useState(true);
  const [autoNotifyOwner, setAutoNotifyOwner] = useState(true);
  const [editExpiryDoc, setEditExpiryDoc] = useState(null);
  const [editExpiryDateVal, setEditExpiryDateVal] = useState('');
  const [editDocNumberVal, setEditDocNumberVal] = useState('');

  // Document Preview Modal State
  const [previewModalOpen, setPreviewModalOpen] = useState(false);
  const [previewDoc, setPreviewDoc] = useState(null);
  const [previewImgError, setPreviewImgError] = useState(false);

  const isSafePreviewUrl = (url) => {
    if (!url || typeof url !== 'string') return false;
    const trimmed = url.trim();
    if (trimmed.startsWith('/')) return true;
    try {
      const parsed = new URL(trimmed, window.location.origin);
      return parsed.protocol === 'https:' || parsed.protocol === 'http:' || parsed.protocol === 'blob:';
    } catch {
      return false;
    }
  };

  // Document Rejection Dialog State
  const [rejectModalOpen, setRejectModalOpen] = useState(false);
  const [rejectDoc, setRejectDoc] = useState(null);
  const [rejectionReason, setRejectionReason] = useState('');
  const [rejectSubmitting, setRejectSubmitting] = useState(false);

  // Entity Management Modal State (for Permits & Licenses)
  const [entityManageModalOpen, setEntityManageModalOpen] = useState(false);
  const [editingEntity, setEditingEntity] = useState(null);
  const [entityForm, setEntityForm] = useState({
    name: '',
    entity_type: 'Branch',
    registration_number: '',
    description: '',
    contact_person: '',
    contact_number: '',
    address: '',
    expiry_date: '',
    status: 'ACTIVE',
  });
  const [entitySubmitting, setEntitySubmitting] = useState(false);

  // --- Initial Data Load ---
  const loadData = async () => {
    setLoading(true);
    setErr(null);
    try {
      const [vData, dData, pData, docsData, catsVehicle, catsDriver, catsPermit, expSum, expCfg] = await Promise.all([
        getVehicles().catch(e => { console.warn('getVehicles failed:', e); return []; }),
        getDrivers().catch(e => { console.warn('getDrivers failed:', e); return []; }),
        getPermitEntities().catch(e => { console.warn('getPermitEntities failed:', e); return []; }),
        getDocuments({ limit: 1000 }).catch(e => { console.warn('getDocuments failed:', e); return []; }),
        getDocumentCategories('vehicle').catch(() => null),
        getDocumentCategories('driver').catch(() => null),
        getDocumentCategories('permit_entity').catch(() => null),
        getExpirySummary().catch(() => null),
        getExpiryConfig().catch(() => null),
      ]);

      setVehicles(Array.isArray(vData) ? vData : []);
      setDrivers(Array.isArray(dData) ? dData : []);
      setPermitEntities(Array.isArray(pData) ? pData : []);
      setAllDocs(Array.isArray(docsData) ? docsData : []);
      if (expSum) setExpirySummary(expSum);
      if (expCfg) {
        setReminderDaysInput((expCfg.reminder_days || [30, 15, 7, 1, 0]).join(', '));
        setAutoNotifyDriver(Boolean(expCfg.auto_notify_driver));
        setAutoNotifyOwner(Boolean(expCfg.auto_notify_owner));
      }
      setCategoriesMap({
        vehicle: catsVehicle?.vehicle || catsVehicle?.categories || [],
        driver: catsDriver?.driver || catsDriver?.categories || [],
        permit_entity: catsPermit?.permit_entity || catsPermit?.categories || [],
      });
    } catch (e) {
      console.error('Error loading documents module:', e);
      setErr(e);
      error('Load Error', 'Failed to retrieve documents directory.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  // --- Dynamic Category Catalog Helper ---
  const getCategoriesForType = (typeKey) => {
    const norm = (typeKey || '').toLowerCase();
    if (norm === 'vehicle') {
      if (categoriesMap.vehicle?.length) return categoriesMap.vehicle;
      return [
        { key: 'rc', label: 'RC (Registration Certificate)', default_title: 'Registration Certificate (RC)' },
        { key: 'vehicle_insurance', label: 'Vehicle Insurance', default_title: 'Commercial Vehicle Insurance' },
        { key: 'national_permit', label: 'National Permit', default_title: 'National Goods Permit' },
        { key: 'state_permit', label: 'State Permit', default_title: 'State Goods Permit' },
        { key: 'fitness_certificate', label: 'Fitness Certificate', default_title: 'Vehicle Fitness Certificate' },
        { key: 'puc', label: 'Pollution Certificate (PUC)', default_title: 'Pollution Under Control (PUC)' },
        { key: 'road_tax_receipt', label: 'Road Tax Receipt', default_title: 'Road Tax Receipt' },
        { key: 'vehicle_authorization', label: 'Vehicle Authorization', default_title: 'Vehicle Authorization' },
        { key: 'other', label: 'Other', default_title: 'Vehicle Document' },
      ];
    }
    if (norm === 'driver') {
      if (categoriesMap.driver?.length) return categoriesMap.driver;
      return [
        { key: 'aadhaar_card', label: 'Aadhaar Card', default_title: 'Driver Aadhaar Card' },
        { key: 'driving_license', label: 'Driving License', default_title: 'Commercial Driving License' },
        { key: 'driver_selfie', label: 'Driver Profile Selfie', default_title: 'Driver Profile Selfie' },
        { key: 'pan_card', label: 'PAN Card', default_title: 'Driver PAN Card' },
        { key: 'passport', label: 'Passport', default_title: 'Driver Passport' },
        { key: 'voter_id', label: 'Voter ID', default_title: 'Driver Voter ID' },
        { key: 'medical_fitness_certificate', label: 'Medical Fitness Certificate', default_title: 'Medical Fitness Certificate' },
        { key: 'police_verification', label: 'Police Verification', default_title: 'Police Verification Certificate' },
        { key: 'driver_agreement', label: 'Driver Agreement', default_title: 'Driver Employment Agreement' },
        { key: 'other', label: 'Other', default_title: 'Driver Document' },
      ];
    }
    // permit or permit_entity or company
    if (categoriesMap.permit_entity?.length) return categoriesMap.permit_entity;
    return [
      { key: 'company_registration_certificate', label: 'Company Registration Certificate', default_title: 'Company Registration Certificate' },
      { key: 'gst_certificate', label: 'GST Certificate', default_title: 'GST Registration Certificate' },
      { key: 'pan_certificate', label: 'PAN Certificate', default_title: 'Company PAN Certificate' },
      { key: 'transport_license', label: 'Transport License', default_title: 'Transport Business License' },
      { key: 'national_permit', label: 'National Permit', default_title: 'Fleet National Permit' },
      { key: 'state_permit', label: 'State Permit', default_title: 'Fleet State Permit' },
      { key: 'trade_license', label: 'Trade License', default_title: 'Trade License' },
      { key: 'business_authorization', label: 'Business Authorization', default_title: 'Business Authorization' },
      { key: 'other', label: 'Other', default_title: 'Corporate Permit / License' },
    ];
  };

  // --- Entity-Document Matching Engine ---
  const getEntityDocuments = (item, entityType) => {
    if (!item) return [];
    const type = (entityType || '').toLowerCase().trim();
    const idStr = String(item.id ?? '').toLowerCase().trim();
    const altIds = [
      idStr,
      item.license_plate,
      item.registration_number,
      item.name,
      item.employee_id,
    ].filter(Boolean).map(s => String(s).toLowerCase().trim());

    const TRIP_ONLY_CATS = new Set([
      'LR', 'LORRY_RECEIPT', 'LR_PDF', 'DISPATCH_CHALLAN', 'DELIVERY_CHALLAN', 'CHALLAN',
      'DRIVER_TRIP_SHEET', 'FREIGHT_INVOICE', 'TAX_INVOICE', 'INVOICE', 'RECEIPT',
      'EXPENSE_REPORT', 'TRIP_SELFIE', 'DRIVER_SIGNATURE', 'SIGNATURE', 'RECEIVER_SIGNATURE',
      'CUSTOMER_SIGNATURE', 'POD', 'POD_CERTIFICATE', 'POD_PDF', 'PROOF_OF_DELIVERY',
      'POD_PHOTO', 'DELIVERY_PHOTO', 'DELIVERY_PHOTOS', 'LOADING_PHOTO', 'LOADING_PHOTOS',
      'UNLOADING_PHOTO', 'LOADING_REPORT', 'LOADING_UNLOADING_REPORT', 'TRIP_SUMMARY',
      'EWAY_BILL', 'E_WAY_BILL', 'TRIP_VEHICLE_ATTACHMENT', 'TRIP_DOCUMENT',
    ]);

    return allDocs.filter(d => {
      const docType = (d.target_type || '').toLowerCase().trim();
      if (type === 'driver') {
        const catNorm = (d.category || '').trim().toUpperCase().replace(/[\s\-/]+/g, '_');
        if (d.trip_id || d.needs_manual_review || TRIP_ONLY_CATS.has(catNorm)) {
          return false;
        }
      }
      const typeMatch = (docType === type) ||
        ((type === 'permit' || type === 'permit_entity' || type === 'company') &&
         (docType === 'permit' || docType === 'permit_entity' || docType === 'company'));
      if (!typeMatch) return false;

      const docTargetId = String(d.target_id ?? '').toLowerCase().trim();
      if (altIds.includes(docTargetId)) return true;
      if ((type === 'permit' || type === 'permit_entity' || type === 'company') &&
          (item.id === 0 || item.id === '0' || item.id === 'company') &&
          ['company', '0', 'none', '', 'null', 'undefined'].includes(docTargetId)) {
        return true;
      }
      return false;
    });
  };

  // --- Expiration Status Computation ---
  const getExpiryStatus = (expiryDateStr, isNonExpiringFlag = false) => {
    if (isNonExpiringFlag) {
      return { status: 'non_expiring', label: 'Non-Expiring (Authorized)', variant: 'neutral', days: null };
    }
    if (!expiryDateStr || expiryDateStr === 'N/A' || expiryDateStr === 'null') {
      return { status: 'none', label: 'Missing Expiry Date', variant: 'warning', days: null };
    }
    const expDate = new Date(expiryDateStr);
    if (isNaN(expDate.getTime())) {
      return { status: 'none', label: 'No Expiration Date', variant: 'neutral', days: null };
    }
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    const diffTime = expDate.getTime() - today.getTime();
    const diffDays = Math.ceil(diffTime / (1000 * 60 * 60 * 24));

    if (diffDays < 0) {
      return { status: 'expired', label: `Expired (${Math.abs(diffDays)}d ago)`, variant: 'danger', days: diffDays };
    }
    if (diffDays <= 30) {
      return { status: 'expiring_soon', label: `Expiring Soon (${diffDays}d)`, variant: 'warning', days: diffDays };
    }
    return { status: 'valid', label: `Valid (${diffDays}d left)`, variant: 'success', days: diffDays };
  };

  // --- Verification Status Badge Helper ---
  const getVerificationBadge = (doc) => {
    const status = (doc.verification_status || 'PENDING').toUpperCase();
    if (status === 'APPROVED') {
      return (
        <Badge variant="success" dot className="font-semibold text-xs">
          Approved
        </Badge>
      );
    }
    if (status === 'REJECTED') {
      return (
        <Badge variant="danger" dot className="font-semibold text-xs" title={doc.rejection_reason || 'Rejected'}>
          Rejected
        </Badge>
      );
    }
    return (
      <Badge variant="warning" dot className="font-semibold text-xs">
        Pending Review
      </Badge>
    );
  };

  // --- Tab Filtering ---
  const getFilteredData = () => {
    const q = search.toLowerCase().trim();
    if (activeTab === 'vehicles') {
      let list = vehicles;
      if (q) {
        list = list.filter(v =>
          (v.license_plate && v.license_plate.toLowerCase().includes(q)) ||
          (v.registration_number && v.registration_number.toLowerCase().includes(q)) ||
          (v.make && v.make.toLowerCase().includes(q)) ||
          (v.model && v.model.toLowerCase().includes(q))
        );
      }
      return list;
    }
    if (activeTab === 'drivers') {
      let list = drivers;
      if (q) {
        list = list.filter(d =>
          (d.name && d.name.toLowerCase().includes(q)) ||
          (d.phone && d.phone.toLowerCase().includes(q)) ||
          (d.license_number && d.license_number.toLowerCase().includes(q)) ||
          (d.employee_id && d.employee_id.toLowerCase().includes(q))
        );
      }
      return list;
    }
    if (activeTab === 'permits') {
      let list = permitEntities.length > 0
        ? permitEntities
        : [{ id: 0, name: 'Company General Permits', entity_type: 'Company', is_default: true }];
      if (q) {
        list = list.filter(p =>
          (p.name && p.name.toLowerCase().includes(q)) ||
          (p.registration_number && p.registration_number.toLowerCase().includes(q)) ||
          (p.entity_type && p.entity_type.toLowerCase().includes(q)) ||
          (p.contact_person && p.contact_person.toLowerCase().includes(q))
        );
      }
      return list;
    }
    return [];
  };

  const currentData = getFilteredData();

  // --- Modal Triggers ---
  const handleOpenEntityDetails = (item) => {
    let type = 'vehicle';
    let displayName = item.license_plate || item.registration_number || `Vehicle #${item.id}`;
    let subtitle = `${item.make || ''} ${item.model || ''}`.trim() || 'Vehicle';

    if (activeTab === 'drivers') {
      type = 'driver';
      displayName = item.name || `Driver #${item.id}`;
      subtitle = item.phone || item.employee_id || 'Driver';
    } else if (activeTab === 'permits') {
      type = 'permit';
      displayName = item.name || 'Permits & Licenses';
      subtitle = item.entity_type ? `${item.entity_type} Entity` : 'Corporate Permit';
    }

    setSelectedEntity({
      ...item,
      type,
      displayName,
      subtitle,
    });
    setEntityDocSearch('');
    setEntityModalOpen(true);
  };

  const handleOpenUpload = (target = null) => {
    const resolvedTarget = target || selectedEntity || (
      activeTab === 'permits'
        ? (permitEntities[0] || { id: 0, name: 'Company General Permits', type: 'permit', displayName: 'Company General Permits' })
        : null
    );

    if (!resolvedTarget) {
      error('Selection Needed', `Please select a ${activeTab.slice(0, -1)} first.`);
      return;
    }

    const entityType = resolvedTarget.type || (activeTab === 'permits' ? 'permit' : activeTab.slice(0, -1));
    const cats = getCategoriesForType(entityType);
    const firstCat = cats[0] || {};
    const initialCategory = firstCat.code || firstCat.key || 'OTHER';
    const defaultTitle = firstCat.default_title || firstCat.label || `${resolvedTarget.displayName || resolvedTarget.name} Document`;

    setUploadTarget({
      ...resolvedTarget,
      type: entityType,
      displayName: resolvedTarget.displayName || resolvedTarget.name || resolvedTarget.license_plate || 'Entity',
    });
    setCategory(initialCategory);
    setDocName(defaultTitle);
    setExpiryDate('');
    setDocumentNumber('');
    setIssueDate('');
    setIssuingAuthority('');
    setIsNonExpiring(false);
    setNonExpiringJustification('');
    setSelectedFile(null);
    setFileError(null);
    setUploadProgress(0);
    setUploadModalOpen(true);
  };

  const handleCategorySelectChange = (newCatKey) => {
    setCategory(newCatKey);
    const cats = getCategoriesForType(uploadTarget?.type || activeTab);
    const item = cats.find(c => (c.code || c.key) === newCatKey);
    if (item) {
      setDocName(item.default_title || item.label);
    }
  };

  // --- File Selection & Validation ---
  const validateAndSetFile = (file) => {
    setFileError(null);
    if (!file) {
      setSelectedFile(null);
      return;
    }

    const ext = file.name.split('.').pop()?.toLowerCase();
    if (!ALLOWED_EXTENSIONS.includes(ext)) {
      setFileError(`Invalid format (.${ext}). Only PDF, JPG, PNG, and WebP files are accepted.`);
      setSelectedFile(null);
      return;
    }

    if (file.size > MAX_FILE_SIZE) {
      setFileError(`File size exceeds 10MB limit (${(file.size / (1024 * 1024)).toFixed(1)}MB).`);
      setSelectedFile(null);
      return;
    }

    setSelectedFile(file);
  };

  const handleFileChange = (e) => {
    const file = e.target.files?.[0];
    validateAndSetFile(file);
  };

  const handleDrop = (e) => {
    e.preventDefault();
    setDragOver(false);
    const file = e.dataTransfer.files?.[0];
    validateAndSetFile(file);
  };

  // --- Upload Execution (Mandatory Expiry Date Enforced) ---
  const handleUploadSubmit = async (e) => {
    e.preventDefault();
    if (!docName.trim()) {
      error('Validation Failed', 'Please provide a document title name.');
      return;
    }
    if (!isNonExpiring && !expiryDate) {
      error('Expiration Date Required', 'Please provide a mandatory document expiration date (or mark non-expiring with justification).');
      return;
    }
    if (isNonExpiring && nonExpiringJustification.trim().length < 5) {
      error('Justification Required', 'Authorized admins must provide written justification (5+ chars) for non-expiring documents.');
      return;
    }
    if (issueDate && expiryDate && new Date(expiryDate) < new Date(issueDate)) {
      error('Invalid Dates', 'Expiration date cannot be earlier than the issue date.');
      return;
    }
    if (!selectedFile) {
      setFileError('Please select or drop a valid document file.');
      return;
    }

    setSubmitting(true);
    setUploadProgress(20);

    try {
      const progressTimer = setInterval(() => {
        setUploadProgress(prev => (prev < 85 ? prev + 15 : prev));
      }, 150);

      const metadata = {
        name: docName.trim(),
        category: category,
        expiry_date: isNonExpiring ? null : expiryDate,
        document_number: documentNumber.trim() || null,
        issue_date: issueDate || null,
        issuing_authority: issuingAuthority.trim() || null,
        is_non_expiring: isNonExpiring,
        non_expiring_justification: isNonExpiring ? nonExpiringJustification.trim() : null,
        target_id: uploadTarget.id === 'company' ? '0' : String(uploadTarget.id),
        target_type: (uploadTarget.type === 'permit' ? 'PERMIT_ENTITY' : uploadTarget.type).toUpperCase(),
      };

      const newDoc = await uploadDocument(selectedFile, metadata);
      clearInterval(progressTimer);
      setUploadProgress(100);

      setAllDocs(prev => [newDoc, ...prev]);
      getExpirySummary().then(s => s && setExpirySummary(s)).catch(() => {});

      success('Document Uploaded', `"${docName}" has been saved with expiry tracking.`);
      setUploadModalOpen(false);

      setSelectedFile(null);
      setDocName('');
      setCategory('');
      setExpiryDate('');
      setDocumentNumber('');
      setIssueDate('');
      setIssuingAuthority('');
      setIsNonExpiring(false);
      setNonExpiringJustification('');
      setUploadProgress(0);
    } catch (e) {
      error('Upload Failed', e.message || 'Could not upload document to repository.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleSaveReminderConfig = async (e) => {
    e.preventDefault();
    const parsedDays = reminderDaysInput
      .split(',')
      .map(s => parseInt(s.trim(), 10))
      .filter(n => !isNaN(n) && n >= 0);
    try {
      await updateExpiryConfig({
        reminder_days: parsedDays.length ? parsedDays : [30, 15, 7, 1, 0],
        auto_notify_driver: autoNotifyDriver,
        auto_notify_owner: autoNotifyOwner,
      });
      setReminderModalOpen(false);
      success('Settings Saved', 'Automated document expiry alert thresholds updated.');
      loadData();
    } catch (errCfg) {
      error('Error', errCfg.message || 'Could not save expiry settings.');
    }
  };

  const handleRunExpirySweep = async () => {
    try {
      const res = await triggerExpirySweep();
      success('Expiry Scan Complete', `Dispatched ${res?.alerts_sent || 0} new expiry alert notifications.`);
      loadData();
    } catch {
      error('Scan Failed', 'Could not trigger expiry sweep.');
    }
  };

  const handleSaveEditedExpiry = async (e) => {
    e.preventDefault();
    if (!editExpiryDoc || !editExpiryDateVal) {
      error('Validation', 'Please provide a valid expiration date.');
      return;
    }
    try {
      const updated = await updateDocumentMetadata(editExpiryDoc.id, {
        expiry_date: editExpiryDateVal,
        document_number: editDocNumberVal || undefined,
      });
      setAllDocs(prev => prev.map(d => (d.id === editExpiryDoc.id ? updated : d)));
      setEditExpiryDoc(null);
      success('Updated', 'Document expiration date and compliance status updated.');
      getExpirySummary().then(s => s && setExpirySummary(s)).catch(() => {});
    } catch (errUpd) {
      error('Update Failed', errUpd.message || 'Could not update document expiry.');
    }
  };

  // --- Document Verification (Approve / Reject) ---
  const handleApproveDocument = async (doc, e) => {
    e?.stopPropagation();
    try {
      await verifyDocument(doc.id, 'APPROVED');
      setAllDocs(prev => prev.map(d =>
        d.id === doc.id
          ? { ...d, verification_status: 'APPROVED', rejection_reason: null }
          : d
      ));
      success('Document Approved', `"${doc.name}" has been marked as verified.`);
    } catch (e) {
      error('Verification Error', e.message || 'Failed to approve document.');
    }
  };

  const handleOpenRejectDialog = (doc, e) => {
    e?.stopPropagation();
    setRejectDoc(doc);
    setRejectionReason('');
    setRejectModalOpen(true);
  };

  const handleConfirmReject = async (e) => {
    e.preventDefault();
    if (!rejectionReason.trim()) {
      error('Reason Required', 'Please specify why this document is rejected.');
      return;
    }

    setRejectSubmitting(true);
    try {
      await verifyDocument(rejectDoc.id, 'REJECTED', rejectionReason.trim());
      setAllDocs(prev => prev.map(d =>
        d.id === rejectDoc.id
          ? { ...d, verification_status: 'REJECTED', rejection_reason: rejectionReason.trim() }
          : d
      ));
      success('Document Rejected', `Document has been rejected. Notification dispatched.`);
      setRejectModalOpen(false);
      setRejectDoc(null);
    } catch (e) {
      error('Rejection Error', e.message || 'Failed to reject document.');
    } finally {
      setRejectSubmitting(false);
    }
  };

  // --- Document Deletion ---
  const handleDeleteDoc = async (docId, e) => {
    e?.stopPropagation();
    if (!window.confirm('Are you sure you want to delete this document from the repository?')) return;
    try {
      await deleteDocument(docId);
      setAllDocs(prev => prev.filter(d => d.id !== docId));
      success('Document Deleted', 'Document has been removed from the repository.');
    } catch (e) {
      error('Deletion Failed', e.message || 'Could not remove document.');
    }
  };

  // --- Document Preview Modal ---
  const handleOpenPreview = (doc, e) => {
    e?.stopPropagation();
    setPreviewImgError(false);
    setPreviewDoc(doc);
    setPreviewModalOpen(true);
  };

  // --- Permit Entity Management (Add / Edit / Archive) ---
  const handleOpenCreateEntity = () => {
    setEditingEntity(null);
    setEntityForm({
      name: '',
      entity_type: 'Branch',
      registration_number: '',
      description: '',
      contact_person: '',
      contact_number: '',
      address: '',
      expiry_date: '',
      status: 'ACTIVE',
    });
    setEntityManageModalOpen(true);
  };

  const handleOpenEditEntity = (item, e) => {
    e?.stopPropagation();
    setEditingEntity(item);
    setEntityForm({
      name: item.name || '',
      entity_type: item.entity_type || 'Branch',
      registration_number: item.registration_number || '',
      description: item.description || '',
      contact_person: item.contact_person || '',
      contact_number: item.contact_number || '',
      address: item.address || '',
      expiry_date: item.expiry_date || '',
      status: item.status || 'ACTIVE',
    });
    setEntityManageModalOpen(true);
  };

  const handleSaveEntity = async (e) => {
    e.preventDefault();
    if (!entityForm.name.trim()) {
      error('Validation Failed', 'Entity name is required.');
      return;
    }

    setEntitySubmitting(true);
    try {
      if (editingEntity) {
        const updated = await updatePermitEntity(editingEntity.id, entityForm);
        setPermitEntities(prev => prev.map(p => p.id === editingEntity.id ? { ...p, ...updated } : p));
        success('Entity Updated', `"${entityForm.name}" updated successfully.`);
      } else {
        const created = await createPermitEntity(entityForm);
        setPermitEntities(prev => [...prev, created]);
        success('Entity Created', `"${entityForm.name}" added to permits & licenses.`);
      }
      setEntityManageModalOpen(false);
    } catch (e) {
      error('Entity Action Failed', e.message || 'Could not save entity.');
    } finally {
      setEntitySubmitting(false);
    }
  };

  const handleDeleteEntity = async (item, e) => {
    e?.stopPropagation();
    if (item.is_default || item.id === 0) {
      error('Protected Entity', 'Default corporate permit entity cannot be deleted.');
      return;
    }
    if (!window.confirm(`Are you sure you want to archive entity "${item.name}"?`)) return;

    try {
      await deletePermitEntity(item.id);
      setPermitEntities(prev => prev.filter(p => p.id !== item.id));
      success('Entity Archived', `Entity "${item.name}" has been archived.`);
    } catch (e) {
      error('Archive Failed', e.message || 'Could not archive entity.');
    }
  };

  // --- Table Columns ---
  const columns = [
    {
      key: 'name',
      label: activeTab === 'vehicles' ? 'Vehicle Identifier' : activeTab === 'drivers' ? 'Driver Details' : 'Corporate / Branch Entity',
      render: (item) => {
        let title = item.name || item.license_plate || item.registration_number;
        let subtitle = '';

        if (activeTab === 'vehicles') {
          title = item.license_plate || item.registration_number;
          subtitle = [item.make, item.model, item.vehicle_type].filter(Boolean).join(' • ');
        } else if (activeTab === 'drivers') {
          title = item.name;
          subtitle = [item.phone, item.employee_id && `ID: ${item.employee_id}`].filter(Boolean).join(' • ');
        } else if (activeTab === 'permits') {
          title = item.name;
          subtitle = [item.entity_type, item.registration_number && `Reg: ${item.registration_number}`, item.contact_person].filter(Boolean).join(' • ');
        }

        return (
          <div className="flex items-center gap-3 py-1">
            <div className={cn(
              "p-2.5 rounded-xl border flex items-center justify-center shrink-0",
              activeTab === 'vehicles' ? "bg-emerald-50 text-emerald-700 border-emerald-200" :
              activeTab === 'drivers' ? "bg-blue-50 text-blue-700 border-blue-200" :
              "bg-amber-50 text-amber-700 border-amber-200"
            )}>
              {activeTab === 'vehicles' && <Truck className="h-5 w-5" />}
              {activeTab === 'drivers' && <User className="h-5 w-5" />}
              {activeTab === 'permits' && <Building2 className="h-5 w-5" />}
            </div>
            <div>
              <span className="font-semibold text-content block text-sm hover:text-brand-600 transition-colors">
                {title}
              </span>
              {subtitle && <span className="text-xs text-content-secondary block">{subtitle}</span>}
            </div>
          </div>
        );
      }
    },
    {
      key: 'docs_summary',
      label: 'Repository Status',
      render: (item) => {
        const type = activeTab === 'permits' ? 'permit' : activeTab.slice(0, -1);
        const docs = getEntityDocuments(item, type);
        const count = docs.length;

        const approvedCount = docs.filter(d => (d.verification_status || '').toUpperCase() === 'APPROVED').length;
        const pendingCount = docs.filter(d => (d.verification_status || 'PENDING').toUpperCase() === 'PENDING').length;
        const rejectedCount = docs.filter(d => (d.verification_status || '').toUpperCase() === 'REJECTED').length;

        // Check for any expired
        const expiredCount = docs.filter(d => getExpiryStatus(d.expiry_date).status === 'expired').length;

        return (
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <Badge variant={count > 0 ? "primary" : "neutral"} className="font-semibold">
                <FileText className="h-3 w-3 mr-1" /> {count} {count === 1 ? 'Document' : 'Documents'}
              </Badge>
              {expiredCount > 0 && (
                <Badge variant="danger" className="text-xs font-semibold">
                  <AlertTriangle className="h-3 w-3 mr-0.5" /> {expiredCount} Expired
                </Badge>
              )}
            </div>
            {count > 0 && (
              <div className="flex items-center gap-2 text-[11px] text-content-secondary">
                <span className="text-emerald-700 font-medium">✓ {approvedCount} Verified</span>
                {pendingCount > 0 && <span className="text-amber-700 font-medium">• {pendingCount} Pending</span>}
                {rejectedCount > 0 && <span className="text-red-700 font-medium">• {rejectedCount} Rejected</span>}
              </div>
            )}
          </div>
        );
      }
    },
    {
      key: 'actions',
      label: 'Actions',
      className: 'text-right',
      render: (item) => {
        const type = activeTab === 'permits' ? 'permit' : activeTab.slice(0, -1);
        const isCustomPermit = activeTab === 'permits' && !item.is_default && item.id !== 0;

        return (
          <div className="flex items-center justify-end gap-2" onClick={e => e.stopPropagation()}>
            <Button
              variant="outline"
              size="sm"
              icon={<Upload className="h-3.5 w-3.5 text-brand-600" />}
              onClick={() => handleOpenUpload({ ...item, type })}
              className="text-xs font-medium"
            >
              Upload
            </Button>
            <Button
              variant="ghost"
              size="sm"
              icon={<Eye className="h-4 w-4 text-brand-600" />}
              onClick={() => handleOpenEntityDetails(item)}
              title="View Documents"
            />
            {isCustomPermit && !isDriver && (
              <>
                <Button
                  variant="ghost"
                  size="sm"
                  icon={<Edit2 className="h-3.5 w-3.5 text-content-secondary" />}
                  onClick={(e) => handleOpenEditEntity(item, e)}
                  title="Edit Entity"
                />
                <Button
                  variant="ghost"
                  size="sm"
                  icon={<Trash2 className="h-3.5 w-3.5 text-red-500" />}
                  onClick={(e) => handleDeleteEntity(item, e)}
                  title="Archive Entity"
                />
              </>
            )}
          </div>
        );
      }
    }
  ];

  // Documents inside Selected Entity Modal (filtered by entity doc search)
  const currentEntityDocs = selectedEntity
    ? getEntityDocuments(selectedEntity, selectedEntity.type).filter(d => {
        if (!entityDocSearch.trim()) return true;
        const q = entityDocSearch.toLowerCase();
        return (
          (d.name && d.name.toLowerCase().includes(q)) ||
          (d.category && d.category.toLowerCase().includes(q)) ||
          (d.original_filename && d.original_filename.toLowerCase().includes(q))
        );
      })
    : [];

  return (
    <div className="space-y-6 font-v2">
      <FleetSubNav />
      {/* Page Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-2xl font-semibold text-[#1C1F22] tracking-tight">Documents Repository</h1>
            <Badge variant="brand" className="text-xs font-medium">Central Vault</Badge>
          </div>
          <p className="text-sm text-content-secondary mt-1">
            Secure multi-tenant repository for Vehicle compliance, Driver KYC records, and Corporate Permits.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {!isDriver && (
            <>
              <Button variant="outline" size="sm" icon={<Clock className="h-4 w-4" />} onClick={() => setReminderModalOpen(true)}>
                Expiry Settings
              </Button>
              <Button variant="outline" size="sm" icon={<AlertTriangle className="h-4 w-4 text-amber-600" />} onClick={handleRunExpirySweep}>
                Run Expiry Scan
              </Button>
            </>
          )}
          <Button
            variant="outline"
            icon={<RefreshCw className={cn("h-4 w-4", loading && "animate-spin")} />}
            onClick={loadData}
            disabled={loading}
            size="sm"
          >
            Refresh
          </Button>
          {activeTab === 'permits' && !isDriver && (
            <Button
              variant="primary"
              icon={<Plus className="h-4 w-4" />}
              onClick={handleOpenCreateEntity}
              size="sm"
            >
              Add Entity
            </Button>
          )}
        </div>
      </div>

      {/* Compliance & Expiry Monitoring KPI Bar */}
      {expirySummary && (
        <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
          <Card className="p-3.5">
            <span className="text-[11px] font-semibold uppercase text-content-secondary">Tracked Docs</span>
            <p className="text-xl font-bold text-content mt-1">{expirySummary.total || 0}</p>
          </Card>
          <Card className="p-3.5 border-emerald-200 bg-emerald-50/40">
            <span className="text-[11px] font-semibold uppercase text-emerald-700">Valid Compliance</span>
            <p className="text-xl font-bold text-emerald-700 mt-1">{(expirySummary.valid || 0) + (expirySummary.non_expiring || 0)}</p>
          </Card>
          <Card className="p-3.5 border-amber-200 bg-amber-50/40">
            <span className="text-[11px] font-semibold uppercase text-amber-700">Expiring Soon</span>
            <p className="text-xl font-bold text-amber-700 mt-1">{expirySummary.expiring_soon || 0}</p>
          </Card>
          <Card className="p-3.5 border-red-200 bg-red-50/40">
            <span className="text-[11px] font-semibold uppercase text-red-700">Expired</span>
            <p className="text-xl font-bold text-red-700 mt-1">{expirySummary.expired || 0}</p>
          </Card>
          <Card className="p-3.5">
            <span className="text-[11px] font-semibold uppercase text-content-secondary">Pending Verification</span>
            <p className="text-xl font-bold text-brand-700 mt-1">{expirySummary.pending_verification || 0}</p>
          </Card>
        </div>
      )}

      {/* Tabs Navigation */}
      <div className="flex border-b border-border gap-2 overflow-x-auto pb-px">
        <button
          onClick={() => { setActiveTab('vehicles'); setSearch(''); }}
          className={cn(
            "px-4 py-2.5 text-sm font-semibold border-b-2 transition-all whitespace-nowrap flex items-center gap-2",
            activeTab === 'vehicles'
              ? "border-brand-600 text-brand-600 bg-brand-50/50 rounded-t-lg"
              : "border-transparent text-content-secondary hover:text-content hover:border-gray-200"
          )}
        >
          <Truck className="h-4 w-4" />
          <span>Vehicles</span>
          <span className="ml-1 text-xs px-2 py-0.5 rounded-full bg-surface-secondary text-content-secondary font-medium">
            {vehicles.length}
          </span>
        </button>

        <button
          onClick={() => { setActiveTab('drivers'); setSearch(''); }}
          className={cn(
            "px-4 py-2.5 text-sm font-semibold border-b-2 transition-all whitespace-nowrap flex items-center gap-2",
            activeTab === 'drivers'
              ? "border-brand-600 text-brand-600 bg-brand-50/50 rounded-t-lg"
              : "border-transparent text-content-secondary hover:text-content hover:border-gray-200"
          )}
        >
          <User className="h-4 w-4" />
          <span>Drivers</span>
          <span className="ml-1 text-xs px-2 py-0.5 rounded-full bg-surface-secondary text-content-secondary font-medium">
            {drivers.length}
          </span>
        </button>

        <button
          onClick={() => { setActiveTab('permits'); setSearch(''); }}
          className={cn(
            "px-4 py-2.5 text-sm font-semibold border-b-2 transition-all whitespace-nowrap flex items-center gap-2",
            activeTab === 'permits'
              ? "border-brand-600 text-brand-600 bg-brand-50/50 rounded-t-lg"
              : "border-transparent text-content-secondary hover:text-content hover:border-gray-200"
          )}
        >
          <FileBadge className="h-4 w-4" />
          <span>Permits & Licenses</span>
          <span className="ml-1 text-xs px-2 py-0.5 rounded-full bg-surface-secondary text-content-secondary font-medium">
            {permitEntities.length > 0 ? permitEntities.length : 1}
          </span>
        </button>
      </div>

      {/* Main Workspace Body */}
      <div className="space-y-4">
        {/* Search & Actions Bar */}
        <Card className="p-3.5 flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3">
          <SearchBox
            value={search}
            onChange={setSearch}
            placeholder={`Search ${activeTab === 'vehicles' ? 'by license plate or model' : activeTab === 'drivers' ? 'by driver name or phone' : 'by company or branch name'}...`}
            className="w-full sm:max-w-md"
          />
          <div className="text-xs text-content-secondary flex items-center justify-end gap-2 px-1">
            <span>Showing <strong>{currentData.length}</strong> {activeTab}</span>
          </div>
        </Card>

        {/* Directory Table */}
        <Card padding="none" className="overflow-hidden border border-border shadow-sm">
          {loading ? (
            <div className="p-6">
              <SkeletonTable rows={6} cols={3} />
            </div>
          ) : err ? (
            <ErrorState
              title="Failed to Load Data"
              message={err.message || 'An unexpected error occurred while loading the directory.'}
              onRetry={loadData}
            />
          ) : currentData.length === 0 ? (
            <EmptyState
              title={`No ${activeTab} Found`}
              description={search ? `No ${activeTab} match your filter "${search}".` : `There are no ${activeTab} registered in this company yet.`}
              action={
                search ? (
                  <Button variant="outline" size="sm" onClick={() => setSearch('')}>
                    Clear Filter
                  </Button>
                ) : null
              }
            />
          ) : (
            <Table
              columns={columns}
              data={currentData}
              keyExtractor={(item) => String(item.id ?? item.name)}
              onRowClick={handleOpenEntityDetails}
            />
          )}
        </Card>
      </div>

      {/* ───────────────────────────────────────────────────────────── */}
      {/* 1. ENTITY DOCUMENTS DRAWER / MODAL                             */}
      {/* ───────────────────────────────────────────────────────────── */}
      <Modal
        open={entityModalOpen}
        onClose={() => setEntityModalOpen(false)}
        title={selectedEntity ? `${selectedEntity.displayName} Documents` : 'Documents'}
        description={selectedEntity?.subtitle}
        size="xl"
        footer={
          <div className="flex items-center justify-between w-full">
            <span className="text-xs text-content-secondary font-medium">
              {currentEntityDocs.length} {currentEntityDocs.length === 1 ? 'document' : 'documents'} found
            </span>
            <div className="flex items-center gap-2">
              <Button variant="outline" onClick={() => setEntityModalOpen(false)}>
                Close
              </Button>
              <Button
                variant="primary"
                icon={<Upload className="h-4 w-4" />}
                onClick={() => handleOpenUpload(selectedEntity)}
              >
                Upload New Document
              </Button>
            </div>
          </div>
        }
      >
        {selectedEntity && (
          <div className="space-y-4">
            {/* Filter inside Entity Documents */}
            <div className="flex items-center justify-between gap-3 bg-surface-secondary/60 p-2.5 rounded-xl">
              <div className="relative flex-1">
                <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-content-muted" />
                <input
                  type="text"
                  value={entityDocSearch}
                  onChange={(e) => setEntityDocSearch(e.target.value)}
                  placeholder="Filter documents by title or category..."
                  className="w-full h-8 pl-8 pr-3 text-xs rounded-lg border border-border bg-white text-content placeholder:text-content-muted focus:outline-none focus:ring-1 focus:ring-brand-500"
                />
              </div>
              <Badge variant="neutral" className="text-xs shrink-0">
                Type: {selectedEntity.type?.toUpperCase()}
              </Badge>
            </div>

            {/* Document Cards */}
            {currentEntityDocs.length === 0 ? (
              <div className="p-8 text-center border border-dashed border-border rounded-xl bg-surface-secondary/30">
                <FileText className="h-10 w-10 text-content-muted mx-auto mb-2" />
                <p className="text-sm font-semibold text-content">No documents attached yet</p>
                <p className="text-xs text-content-secondary mt-1">
                  Upload registration certificate, insurance, fitness, permit, or identity proof.
                </p>
                <Button
                  variant="outline"
                  size="sm"
                  icon={<Upload className="h-3.5 w-3.5 text-brand-600" />}
                  onClick={() => handleOpenUpload(selectedEntity)}
                  className="mt-4"
                >
                  Upload First Document
                </Button>
              </div>
            ) : (
              <div className="space-y-3 max-h-[480px] overflow-y-auto pr-1">
                {currentEntityDocs.map((doc) => {
                  const expInfo = getExpiryStatus(doc.expiry_date, Boolean(doc.is_non_expiring));
                  const isApproved = (doc.verification_status || '').toUpperCase() === 'APPROVED';
                  const isRejected = (doc.verification_status || '').toUpperCase() === 'REJECTED';

                  return (
                    <div
                      key={doc.id}
                      className="p-4 bg-white border border-border rounded-xl hover:border-brand-200 transition-all shadow-sm space-y-3"
                    >
                      <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3">
                        <div className="flex items-start gap-3">
                          <div className={cn(
                            "p-2.5 rounded-lg shrink-0",
                            isApproved ? "bg-emerald-50 text-emerald-700" :
                            isRejected ? "bg-red-50 text-red-600" :
                            "bg-brand-50 text-brand-600"
                          )}>
                            <FileText className="h-5 w-5" />
                          </div>
                          <div>
                            <h4 className="text-sm font-bold text-content flex items-center gap-2">
                              {doc.name}
                            </h4>
                            <div className="flex flex-wrap items-center gap-2 mt-1.5 text-xs">
                              <span className="bg-surface-secondary px-2 py-0.5 rounded font-medium text-content-secondary border border-border">
                                {doc.category || 'General'}
                              </span>
                              {getVerificationBadge(doc)}
                              <Badge variant={expInfo.variant} className="text-xs font-semibold">
                                {expInfo.status === 'expired' && <AlertTriangle className="h-3 w-3 mr-0.5" />}
                                {expInfo.status === 'expiring_soon' && <Clock className="h-3 w-3 mr-0.5" />}
                                {expInfo.status === 'valid' && <CheckCircle className="h-3 w-3 mr-0.5" />}
                                {expInfo.label}
                              </Badge>
                            </div>
                            {doc.rejection_reason && (
                              <p className="text-xs text-red-600 mt-1.5 bg-red-50 border border-red-200 rounded px-2 py-1 inline-block">
                                <strong>Rejection Reason:</strong> {doc.rejection_reason}
                              </p>
                            )}
                          </div>
                        </div>

                        {/* Document Actions */}
                        <div className="flex items-center gap-1.5 self-end sm:self-start">
                          {doc.storage_path && (
                            <Button
                              variant="outline"
                              size="sm"
                              icon={<Eye className="h-3.5 w-3.5 text-brand-600" />}
                              onClick={(e) => handleOpenPreview(doc, e)}
                              className="text-xs font-medium"
                            >
                              Preview
                            </Button>
                          )}
                          {doc.storage_path && (
                            <a href={doc.storage_path} target="_blank" rel="noreferrer" download title="Open in browser">
                              <Button
                                variant="ghost"
                                size="sm"
                                icon={<ExternalLink className="h-3.5 w-3.5 text-content-secondary" />}
                              />
                            </a>
                          )}
                          {!isDriver && (
                            <>
                              {!String(doc.uploaded_by || '').startsWith('system_') && (
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  className="text-brand-600 hover:bg-brand-50"
                                  icon={<Edit2 className="h-3.5 w-3.5" />}
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    setEditExpiryDoc(doc);
                                    setEditExpiryDateVal(doc.expiry_date || '');
                                    setEditDocNumberVal(doc.document_number || '');
                                  }}
                                  title="Edit Expiry & Metadata"
                                />
                              )}
                              {!isApproved && (
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  className="text-emerald-700 hover:bg-emerald-50"
                                  icon={<Check className="h-3.5 w-3.5" />}
                                  onClick={(e) => handleApproveDocument(doc, e)}
                                  title="Approve Document"
                                />
                              )}
                              {!isRejected && (
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  className="text-amber-700 hover:bg-amber-50"
                                  icon={<XCircle className="h-3.5 w-3.5" />}
                                  onClick={(e) => handleOpenRejectDialog(doc, e)}
                                  title="Reject Document"
                                />
                              )}
                              <Button
                                variant="ghost"
                                size="sm"
                                className="text-red-600 hover:bg-red-50"
                                icon={<Trash2 className="h-3.5 w-3.5" />}
                                onClick={(e) => handleDeleteDoc(doc.id, e)}
                                title="Delete Document"
                              />
                            </>
                          )}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </Modal>

      {/* ───────────────────────────────────────────────────────────── */}
      {/* 2. REDESIGNED UPLOAD DOCUMENT MODAL                            */}
      {/* ───────────────────────────────────────────────────────────── */}
      <Modal
        open={uploadModalOpen}
        onClose={() => !submitting && setUploadModalOpen(false)}
        title="Upload Document to Vault"
        description={uploadTarget ? `Attaching document to ${uploadTarget.displayName}` : ''}
        size="md"
        closable={!submitting}
        footer={
          <>
            <Button
              variant="outline"
              onClick={() => setUploadModalOpen(false)}
              disabled={submitting}
            >
              Cancel
            </Button>
            <Button
              variant="primary"
              onClick={handleUploadSubmit}
              loading={submitting}
              icon={<Upload className="h-4 w-4" />}
            >
              {submitting ? 'Uploading...' : 'Save & Upload'}
            </Button>
          </>
        }
      >
        <form className="space-y-4" onSubmit={handleUploadSubmit}>
          {/* Target Entity Banner */}
          {uploadTarget && (
            <div className="flex items-center justify-between p-3 rounded-xl bg-surface-secondary border border-border">
              <div className="flex items-center gap-2">
                {uploadTarget.type === 'vehicle' && <Truck className="h-4 w-4 text-emerald-600" />}
                {uploadTarget.type === 'driver' && <User className="h-4 w-4 text-blue-600" />}
                {uploadTarget.type === 'permit' && <Building2 className="h-4 w-4 text-amber-600" />}
                <span className="text-sm font-bold text-content">{uploadTarget.displayName}</span>
              </div>
              <Badge variant="neutral" className="text-xs uppercase">
                {uploadTarget.type}
              </Badge>
            </div>
          )}

          {/* Dynamic Category Dropdown + Mandatory Expiry */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <Select
              label="Document Category *"
              options={getCategoriesForType(uploadTarget?.type || activeTab).map(c => ({
                value: c.code || c.key,
                label: c.label,
              }))}
              value={category}
              onChange={(e) => handleCategorySelectChange(e.target.value)}
              required
            />
            <Input
              label={isNonExpiring ? 'Expiration Date (Disabled - Non-Expiring)' : 'Expiration Date *'}
              type="date"
              value={expiryDate}
              disabled={isNonExpiring}
              required={!isNonExpiring}
              onChange={(e) => setExpiryDate(e.target.value)}
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <Input
              label="Document / Policy No."
              placeholder="e.g. DL-042026-9981"
              value={documentNumber}
              onChange={(e) => setDocumentNumber(e.target.value)}
            />
            <Input
              label="Issue Date"
              type="date"
              value={issueDate}
              onChange={(e) => setIssueDate(e.target.value)}
            />
            <Input
              label="Issuing Authority"
              placeholder="e.g. RTO Delhi / HDFC ERGO"
              value={issuingAuthority}
              onChange={(e) => setIssuingAuthority(e.target.value)}
            />
          </div>

          {!isDriver && (
            <div className="p-3 rounded-lg bg-surface-secondary/60 border border-border space-y-2">
              <label className="flex items-center gap-2 text-xs font-semibold text-content cursor-pointer">
                <input
                  type="checkbox"
                  checked={isNonExpiring}
                  onChange={(e) => setIsNonExpiring(e.target.checked)}
                  className="h-4 w-4 accent-brand-600"
                />
                Authorize as Non-Expiring Document (e.g., Permanent Aadhaar / Chassis Registration)
              </label>
              {isNonExpiring && (
                <Input
                  label="Non-Expiring Audit Justification *"
                  placeholder="Explain statutory reason this document does not expire..."
                  value={nonExpiringJustification}
                  onChange={(e) => setNonExpiringJustification(e.target.value)}
                  required
                />
              )}
            </div>
          )}

          {/* Document Title Input */}
          <Input
            label="Document Title Name"
            placeholder="e.g. Commercial Vehicle Insurance 2026-27"
            value={docName}
            onChange={(e) => setDocName(e.target.value)}
            required
          />

          {/* Drag & Drop File Upload Box */}
          <div className="space-y-1.5">
            <span className="block text-sm font-medium text-content-secondary">
              Attach File (PDF, JPG, PNG, WebP — max 10MB)
            </span>
            <div
              onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
              onDragLeave={() => setDragOver(false)}
              onDrop={handleDrop}
              onClick={() => fileInputRef.current?.click()}
              className={cn(
                "border-2 border-dashed rounded-xl p-5 text-center cursor-pointer transition-all",
                dragOver
                  ? "border-brand-600 bg-brand-50"
                  : selectedFile
                  ? "border-emerald-500 bg-emerald-50/30"
                  : "border-border hover:border-brand-400 bg-surface-secondary/40"
              )}
            >
              <input
                type="file"
                ref={fileInputRef}
                onChange={handleFileChange}
                accept=".pdf,.jpg,.jpeg,.png,.webp"
                className="hidden"
              />

              {selectedFile ? (
                <div className="flex items-center justify-between gap-3 text-left">
                  <div className="flex items-center gap-3">
                    <div className="p-2 bg-emerald-100 text-emerald-800 rounded-lg shrink-0">
                      <FileCheck className="h-6 w-6" />
                    </div>
                    <div>
                      <p className="text-sm font-bold text-content truncate max-w-[240px]">
                        {selectedFile.name}
                      </p>
                      <p className="text-xs text-content-secondary">
                        {(selectedFile.size / 1024).toFixed(1)} KB • Ready to upload
                      </p>
                    </div>
                  </div>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={(e) => {
                      e.stopPropagation();
                      setSelectedFile(null);
                    }}
                    icon={<X className="h-4 w-4 text-content-muted hover:text-red-500" />}
                  />
                </div>
              ) : (
                <div className="space-y-1.5">
                  <Upload className="h-8 w-8 text-brand-600 mx-auto" />
                  <p className="text-sm font-medium text-content">
                    Drag and drop file here, or <span className="text-brand-600 font-semibold underline">browse</span>
                  </p>
                  <p className="text-xs text-content-muted">
                    Supported: PDF, JPG, PNG, WebP up to 10MB
                  </p>
                </div>
              )}
            </div>

            {fileError && (
              <p className="text-xs text-red-600 font-medium flex items-center gap-1 mt-1">
                <AlertCircle className="h-3.5 w-3.5 shrink-0" /> {fileError}
              </p>
            )}
          </div>

          {/* Progress Bar during Upload */}
          {submitting && (
            <div className="space-y-1.5 pt-2">
              <div className="flex justify-between text-xs text-content-secondary font-medium">
                <span>Uploading document...</span>
                <span>{uploadProgress}%</span>
              </div>
              <div className="w-full bg-gray-200 rounded-full h-2 overflow-hidden">
                <div
                  className="bg-brand-600 h-2 rounded-full transition-all duration-300"
                  style={{ width: `${uploadProgress}%` }}
                />
              </div>
            </div>
          )}
        </form>
      </Modal>

      {/* ───────────────────────────────────────────────────────────── */}
      {/* 3. DOCUMENT PREVIEW MODAL                                      */}
      {/* ───────────────────────────────────────────────────────────── */}
      <Modal
        open={previewModalOpen}
        onClose={() => setPreviewModalOpen(false)}
        title={previewDoc?.name || 'Document Preview'}
        description={previewDoc?.category ? `Category: ${previewDoc.category}` : ''}
        size="xl"
        footer={
          <div className="flex items-center justify-between w-full">
            <div className="flex items-center gap-2">
              {previewDoc && getVerificationBadge(previewDoc)}
              {previewDoc?.expiry_date && (
                <span className="text-xs text-content-secondary">
                  Expires: <strong>{previewDoc.expiry_date}</strong>
                </span>
              )}
            </div>
            <div className="flex items-center gap-2">
              {previewDoc?.storage_path && isSafePreviewUrl(previewDoc.storage_path) && (
                <a href={previewDoc.storage_path} target="_blank" rel="noopener noreferrer" download>
                  <Button variant="outline" size="sm" icon={<Download className="h-4 w-4" />}>
                    Download
                  </Button>
                </a>
              )}
              <Button variant="primary" size="sm" onClick={() => setPreviewModalOpen(false)}>
                Done
              </Button>
            </div>
          </div>
        }
      >
        {previewDoc && (
          <div className="bg-surface-secondary p-2 rounded-xl flex items-center justify-center min-h-[400px]">
            {!isSafePreviewUrl(previewDoc.storage_path) ? (
              <div className="p-8 text-center text-content-secondary">
                <p className="font-semibold text-sm">Preview Blocked</p>
                <p className="text-xs mt-1">Unsupported or unsafe document URL scheme.</p>
              </div>
            ) : previewDoc.storage_path?.toLowerCase().endsWith('.pdf') ||
              previewDoc.storage_path?.toLowerCase().includes('.pdf') ? (
              <iframe
                src={previewDoc.storage_path}
                title={previewDoc.name}
                sandbox="allow-same-origin"
                className="w-full h-[520px] rounded-lg border border-border bg-white"
              />
            ) : previewImgError ? (
              <div className="p-8 text-center text-content-secondary">
                <p className="font-semibold text-sm">Preview Unavailable</p>
                <p className="text-xs mt-1">Unable to render inline image preview.</p>
                <a
                  href={previewDoc.storage_path}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-xs text-emerald-600 underline font-semibold mt-2 inline-block"
                >
                  Click here to open directly
                </a>
              </div>
            ) : (
              <div className="text-center p-4">
                <img
                  src={previewDoc.storage_path}
                  alt={previewDoc.name}
                  className="max-h-[500px] max-w-full object-contain mx-auto rounded-lg shadow-sm border border-border"
                  onError={() => setPreviewImgError(true)}
                />
              </div>
            )}
          </div>
        )}
      </Modal>

      {/* ───────────────────────────────────────────────────────────── */}
      {/* 4. REJECTION REASON DIALOG MODAL                               */}
      {/* ───────────────────────────────────────────────────────────── */}
      <Modal
        open={rejectModalOpen}
        onClose={() => !rejectSubmitting && setRejectModalOpen(false)}
        title="Reject Document"
        description={rejectDoc ? `Rejecting "${rejectDoc.name}"` : ''}
        size="sm"
        closable={!rejectSubmitting}
        footer={
          <>
            <Button
              variant="outline"
              onClick={() => setRejectModalOpen(false)}
              disabled={rejectSubmitting}
            >
              Cancel
            </Button>
            <Button
              variant="danger"
              onClick={handleConfirmReject}
              loading={rejectSubmitting}
              icon={<XCircle className="h-4 w-4" />}
            >
              Reject Document
            </Button>
          </>
        }
      >
        <form className="space-y-3" onSubmit={handleConfirmReject}>
          <p className="text-xs text-content-secondary">
            Please state the exact reason for rejecting this document. This notice will be visible to the driver or uploader.
          </p>
          <TextArea
            label="Rejection Reason"
            placeholder="e.g. Blurry photo, expired license, name mismatch with registration records..."
            value={rejectionReason}
            onChange={(e) => setRejectionReason(e.target.value)}
            required
            rows={3}
          />
        </form>
      </Modal>

      {/* ───────────────────────────────────────────────────────────── */}
      {/* 5. PERMIT ENTITY MANAGEMENT MODAL                              */}
      {/* ───────────────────────────────────────────────────────────── */}
      <Modal
        open={entityManageModalOpen}
        onClose={() => !entitySubmitting && setEntityManageModalOpen(false)}
        title={editingEntity ? `Edit ${editingEntity.name}` : 'Add Corporate / Branch Entity'}
        description="Organize permits, licenses, and statutory registrations by branch or transport office."
        size="md"
        closable={!entitySubmitting}
        footer={
          <>
            <Button
              variant="outline"
              onClick={() => setEntityManageModalOpen(false)}
              disabled={entitySubmitting}
            >
              Cancel
            </Button>
            <Button
              variant="primary"
              onClick={handleSaveEntity}
              loading={entitySubmitting}
            >
              {editingEntity ? 'Save Changes' : 'Create Entity'}
            </Button>
          </>
        }
      >
        <form className="space-y-3.5" onSubmit={handleSaveEntity}>
          <Input
            label="Entity Name"
            placeholder="e.g. North Zone Logistics Hub, Mumbai Branch Office"
            value={entityForm.name}
            onChange={(e) => setEntityForm(prev => ({ ...prev, name: e.target.value }))}
            required
          />

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <Select
              label="Entity Type"
              options={[
                { value: 'Branch', label: 'Branch Office' },
                { value: 'Transport Office', label: 'Transport Office' },
                { value: 'Business Unit', label: 'Business Unit / Depot' },
                { value: 'Company', label: 'Company Entity' },
                { value: 'Other', label: 'Other Operational Entity' },
              ]}
              value={entityForm.entity_type}
              onChange={(e) => setEntityForm(prev => ({ ...prev, entity_type: e.target.value }))}
              required
            />
            <Input
              label="Registration / License Number"
              placeholder="e.g. DL-TR-2024-9981"
              value={entityForm.registration_number}
              onChange={(e) => setEntityForm(prev => ({ ...prev, registration_number: e.target.value }))}
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <Input
              label="Contact Person"
              placeholder="e.g. Suresh Kumar"
              value={entityForm.contact_person}
              onChange={(e) => setEntityForm(prev => ({ ...prev, contact_person: e.target.value }))}
            />
            <Input
              label="Contact Phone Number"
              placeholder="e.g. +91 98765 43210"
              value={entityForm.contact_number}
              onChange={(e) => setEntityForm(prev => ({ ...prev, contact_number: e.target.value }))}
            />
          </div>

          <Input
            label="Address / Depot Location"
            placeholder="e.g. Warehouse 14, Transport Nagar, Jaipur"
            value={entityForm.address}
            onChange={(e) => setEntityForm(prev => ({ ...prev, address: e.target.value }))}
          />

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <Input
              label="License Expiry Date (Optional)"
              type="date"
              value={entityForm.expiry_date}
              onChange={(e) => setEntityForm(prev => ({ ...prev, expiry_date: e.target.value }))}
            />
            <Select
              label="Operating Status"
              options={[
                { value: 'ACTIVE', label: 'Active' },
                { value: 'INACTIVE', label: 'Inactive' },
              ]}
              value={entityForm.status}
              onChange={(e) => setEntityForm(prev => ({ ...prev, status: e.target.value }))}
            />
          </div>

          <TextArea
            label="Description & Notes (Optional)"
            placeholder="Operational jurisdiction, permit scopes, depot notes..."
            value={entityForm.description}
            onChange={(e) => setEntityForm(prev => ({ ...prev, description: e.target.value }))}
            rows={2}
          />
        </form>
      </Modal>

      {/* EXPIRY REMINDER CONFIGURATION MODAL */}
      <Modal
        open={reminderModalOpen}
        onClose={() => setReminderModalOpen(false)}
        title="Automated Expiry Alert Thresholds"
        size="sm"
      >
        <form onSubmit={handleSaveReminderConfig} className="space-y-4">
          <Input
            label="Reminder Thresholds (days before expiry, comma-separated)"
            value={reminderDaysInput}
            onChange={(e) => setReminderDaysInput(e.target.value)}
            placeholder="30, 15, 7, 1, 0"
          />
          <label className="flex items-center gap-2 text-xs font-medium text-content">
            <input type="checkbox" checked={autoNotifyOwner} onChange={(e) => setAutoNotifyOwner(e.target.checked)} className="h-4 w-4 accent-brand-600" />
            Notify Fleet Owner / Admins on expiry thresholds
          </label>
          <label className="flex items-center gap-2 text-xs font-medium text-content">
            <input type="checkbox" checked={autoNotifyDriver} onChange={(e) => setAutoNotifyDriver(e.target.checked)} className="h-4 w-4 accent-brand-600" />
            Notify Linked Driver in Mobile App
          </label>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setReminderModalOpen(false)}>Cancel</Button>
            <Button type="submit" variant="primary">Save Settings</Button>
          </div>
        </form>
      </Modal>

      {/* EDIT DOCUMENT EXPIRY MODAL */}
      <Modal
        open={Boolean(editExpiryDoc)}
        onClose={() => setEditExpiryDoc(null)}
        title="Update Document Expiry & Number"
        size="sm"
      >
        <form onSubmit={handleSaveEditedExpiry} className="space-y-4">
          <Input
            label="Expiration Date *"
            type="date"
            value={editExpiryDateVal}
            onChange={(e) => setEditExpiryDateVal(e.target.value)}
            required
          />
          <Input
            label="Document / Policy Number"
            value={editDocNumberVal}
            onChange={(e) => setEditDocNumberVal(e.target.value)}
          />
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setEditExpiryDoc(null)}>Cancel</Button>
            <Button type="submit" variant="primary">Save Expiry</Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
