import React, { useState, useEffect, useCallback, useRef } from 'react';
import {
  FileText,
  Upload,
  Download,
  Eye,
  RefreshCw,
  History,
  Trash2,
  Plus,
  Search,
  Sparkles,
  CheckCircle2,
  Clock,
  Shield,
  FilePlus2,
  AlertTriangle,
} from 'lucide-react';
import {
  getTripDocuments,
  generateTripDocument,
  uploadTripDocument,
} from '@/api/tripApi';
import {
  getDocumentVersions,
  replaceDocument,
  deleteDocument,
  fetchDocumentPreviewBlob,
  downloadDocumentFile,
} from '@/api/documentApi';
import { Button } from '@/components/ui/Button';
import { Card, CardHeader, CardTitle } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Modal } from '@/components/ui/Modal';
import { Input, Select } from '@/components/ui/Input';
import { useToast } from '@/components/ui/Toast';
import { useAuth } from '@/context/AuthContext';

const GROUP_LABELS = {
  DISPATCH: 'Dispatch',
  FINANCIAL: 'Financial',
  DRIVER: 'Driver',
  LOADING: 'Loading',
  DELIVERY: 'Delivery',
  COMPLIANCE: 'Compliance',
};

const UPLOAD_CATEGORY_OPTIONS = [
  { value: 'LR', label: 'Dispatch — Lorry Receipt (External Scan)' },
  { value: 'DISPATCH_CHALLAN', label: 'Dispatch — Dispatch / Delivery Challan' },
  { value: 'FREIGHT_INVOICE', label: 'Financial — Freight Invoice' },
  { value: 'RECEIPT', label: 'Financial — Expense Receipt / Toll Slip' },
  { value: 'TRIP_SELFIE', label: 'Driver — Trip Verification Selfie' },
  { value: 'DRIVER_SIGNATURE', label: 'Driver — Driver Signature' },
  { value: 'LOADING_PHOTO', label: 'Loading — Loading Photograph' },
  { value: 'POD', label: 'Delivery — Signed POD Document' },
  { value: 'RECEIVER_SIGNATURE', label: 'Delivery — Receiver Signature' },
  { value: 'DELIVERY_PHOTO', label: 'Delivery — Delivery Photograph' },
  { value: 'EWAY_BILL', label: 'Compliance — E-Way Bill' },
  { value: 'TRIP_VEHICLE_ATTACHMENT', label: 'Compliance — Weighbridge / Gate Pass / Vehicle Doc' },
  { value: 'OTHER', label: 'Compliance — Other Trip Document' },
];

const REGENERABLE_CATEGORIES = new Set([
  'LR',
  'DISPATCH_CHALLAN',
  'FREIGHT_INVOICE',
  'POD_CERTIFICATE',
  'TRIP_SUMMARY',
  'LOADING_UNLOADING_REPORT',
  'EXPENSE_REPORT',
  'DRIVER_TRIP_SHEET',
]);

const CATEGORY_TO_TEMPLATE = {
  LR: 'LORRY_RECEIPT',
  DISPATCH_CHALLAN: 'DELIVERY_CHALLAN',
  FREIGHT_INVOICE: 'FREIGHT_INVOICE',
  POD_CERTIFICATE: 'POD_CERTIFICATE',
  TRIP_SUMMARY: 'TRIP_SUMMARY',
  LOADING_UNLOADING_REPORT: 'LOADING_UNLOADING_REPORT',
  EXPENSE_REPORT: 'EXPENSE_REPORT',
  DRIVER_TRIP_SHEET: 'DRIVER_TRIP_SHEET',
};

function formatFileSize(bytes) {
  if (!bytes || bytes <= 0) return '—';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function fileTypeLabel(mime) {
  if (!mime) return 'FILE';
  if (mime.includes('pdf')) return 'PDF';
  if (mime.includes('png')) return 'PNG';
  if (mime.includes('jpeg') || mime.includes('jpg')) return 'JPG';
  if (mime.includes('webp')) return 'WEBP';
  return mime.split('/').pop()?.toUpperCase() || 'FILE';
}

function availabilityVariant(status) {
  if (status === 'GENERATED' || status === 'UPLOADED' || status === 'CAPTURED') return 'success';
  return 'neutral';
}

export function TripDocumentsPanel({
  trip,
  compact = false,
  onOpenDocumentsTab = null,
  onTripUpdated = null,
  externalLrTriggerCount = 0,
}) {
  const { success, error } = useToast();
  const { user } = useAuth();
  const role = String(user?.role || '').toUpperCase();
  const canDelete = ['COMPANY_ADMIN', 'ADMIN', 'SUPER_ADMIN', 'FLEET_MANAGER'].includes(role);
  const canManageDocs = ['COMPANY_ADMIN', 'ADMIN', 'SUPER_ADMIN', 'FLEET_MANAGER', 'DISPATCHER', 'ACCOUNTANT'].includes(role);

  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [bundle, setBundle] = useState(null);
  const [search, setSearch] = useState('');
  const [groupFilter, setGroupFilter] = useState('ALL');

  const abortRef = useRef(null);
  const activeTripRequestRef = useRef(null);
  const errorToastShownRef = useRef(false);

  // Preview Modal
  const [previewDoc, setPreviewDoc] = useState(null);
  const [previewBlobUrl, setPreviewBlobUrl] = useState(null);
  const [previewMime, setPreviewMime] = useState('');
  const [previewLoading, setPreviewLoading] = useState(false);

  // Version History Modal
  const [versionsDoc, setVersionsDoc] = useState(null);
  const [versionsList, setVersionsList] = useState([]);
  const [versionsLoading, setVersionsLoading] = useState(false);

  // Upload Modal
  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploadFile, setUploadFile] = useState(null);
  const [uploadCategory, setUploadCategory] = useState('EWAY_BILL');
  const [uploadName, setUploadName] = useState('');
  const [uploadDocNumber, setUploadDocNumber] = useState('');
  const [uploadNotes, setUploadNotes] = useState('');
  const [uploading, setUploading] = useState(false);

  // Replace Attachment Modal
  const [replaceTarget, setReplaceTarget] = useState(null);
  const [replaceFile, setReplaceFile] = useState(null);
  const [replaceNotes, setReplaceNotes] = useState('');
  const [replacing, setReplacing] = useState(false);

  // Generate PDF Modal
  const [generateOpen, setGenerateOpen] = useState(false);
  const [genTemplate, setGenTemplate] = useState('LORRY_RECEIPT');
  const [genPaymentTerms, setGenPaymentTerms] = useState('To Be Billed');
  const [genPackageQty, setGenPackageQty] = useState('');
  const [genWeightUnit, setGenWeightUnit] = useState('MT');
  const [genGoodsDesc, setGenGoodsDesc] = useState('');
  const [genGstRate, setGenGstRate] = useState('0');
  const [genNotes, setGenNotes] = useState('');
  const [genForceNew, setGenForceNew] = useState(false);
  const [generating, setGenerating] = useState(false);

  const loadDocuments = useCallback(async ({ force = false, showErrorToast = false } = {}) => {
    const tripId = trip?.id;
    if (!tripId) return;

    // Prevent duplicate simultaneous loads for the same trip unless explicitly forced
    if (!force && activeTripRequestRef.current === tripId && abortRef.current) {
      return;
    }

    if (abortRef.current) {
      try {
        abortRef.current.abort();
      } catch {
        // ignore abort errors
      }
    }

    const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
    abortRef.current = controller;
    activeTripRequestRef.current = tripId;

    setLoading(true);
    setLoadError(null);
    try {
      const data = await getTripDocuments(
        tripId,
        {},
        controller ? { signal: controller.signal } : {}
      );
      if (abortRef.current !== controller) return;
      setBundle(data);
      setLoadError(null);
      errorToastShownRef.current = false;
    } catch (e) {
      if (e?.name === 'AbortError' || e?.data?.aborted) return;
      if (abortRef.current !== controller) return;
      const message = e?.message || 'Could not load trip documents.';
      setLoadError(message);
      if (showErrorToast && !errorToastShownRef.current) {
        errorToastShownRef.current = true;
        error('Documents Load Failed', message);
      }
    } finally {
      if (abortRef.current === controller) {
        abortRef.current = null;
        activeTripRequestRef.current = null;
        setLoading(false);
      }
    }
  }, [trip?.id, error]);

  useEffect(() => {
    errorToastShownRef.current = false;
    loadDocuments({ force: true, showErrorToast: false });
    return () => {
      if (abortRef.current) {
        try {
          abortRef.current.abort();
        } catch {
          // ignore
        }
        abortRef.current = null;
        activeTripRequestRef.current = null;
      }
    };
  }, [trip?.id, loadDocuments]);

  // Cleanup preview ObjectURL
  useEffect(() => {
    return () => {
      if (previewBlobUrl) URL.revokeObjectURL(previewBlobUrl);
    };
  }, [previewBlobUrl]);

  const openPreview = async (doc) => {
    setPreviewDoc(doc);
    setPreviewLoading(true);
    if (previewBlobUrl) {
      URL.revokeObjectURL(previewBlobUrl);
      setPreviewBlobUrl(null);
    }
    try {
      const { blob, contentType } = await fetchDocumentPreviewBlob(doc.id);
      const url = URL.createObjectURL(blob);
      setPreviewBlobUrl(url);
      setPreviewMime(contentType || doc.mime_type || 'application/pdf');
    } catch (e) {
      error('Preview Error', e.message || 'Unable to load document preview.');
      setPreviewDoc(null);
    } finally {
      setPreviewLoading(false);
    }
  };

  const handleQuickGenerate = async (templateType, forceRegen = false, openAfter = true) => {
    setGenerating(true);
    try {
      const doc = await generateTripDocument(trip.id, {
        template_type: templateType,
        force_regenerate: forceRegen,
      });
      success(
        forceRegen ? 'New Document Version Generated' : 'PDF Ready',
        `${doc.name || templateType} (v${doc.version}) is ready.`
      );
      await loadDocuments({ force: true });
      if (onTripUpdated) onTripUpdated();
      if (openAfter) await openPreview(doc);
    } catch (e) {
      error('PDF Generation Failed', e.message || 'Verify required trip fields before generating.');
    } finally {
      setGenerating(false);
    }
  };

  const [lastHandledTrigger, setLastHandledTrigger] = React.useState(0);

  // Respond to "Dispatch LR" header button from TripDetail once bundle finishes loading
  useEffect(() => {
    if (!loading && bundle && externalLrTriggerCount > lastHandledTrigger && trip?.id) {
      setLastHandledTrigger(externalLrTriggerCount);
      const existingLr = (bundle.documents || []).find(
        (d) => (d.category || '').toUpperCase() === 'LR' && d.is_current
      );
      if (existingLr) {
        openPreview(existingLr);
      } else {
        setGenTemplate('LORRY_RECEIPT');
        setGenForceNew(false);
        setGenerateOpen(true);
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [externalLrTriggerCount, loading, bundle]);

  const handleGenerateSubmit = async (e) => {
    e.preventDefault();
    setGenerating(true);
    try {
      const payload = {
        template_type: genTemplate,
        payment_terms: genPaymentTerms || undefined,
        package_quantity: genPackageQty ? Number(genPackageQty) : undefined,
        weight_unit: genWeightUnit || 'MT',
        goods_description: genGoodsDesc.trim() || undefined,
        gst_rate: genTemplate === 'FREIGHT_INVOICE' && genGstRate ? Number(genGstRate) : undefined,
        notes: genNotes.trim() || undefined,
        force_regenerate: genForceNew,
      };
      const doc = await generateTripDocument(trip.id, payload);
      success('PDF Generated', `${doc.name || genTemplate} (v${doc.version}) generated and stored.`);
      setGenerateOpen(false);
      await loadDocuments({ force: true });
      if (onTripUpdated) onTripUpdated();
      await openPreview(doc);
    } catch (err) {
      error('Generation Failed', err.message || 'Missing required trip information for this PDF.');
    } finally {
      setGenerating(false);
    }
  };

  const handleUploadSubmit = async (e) => {
    e.preventDefault();
    if (!uploadFile) return;
    setUploading(true);
    try {
      await uploadTripDocument(trip.id, uploadFile, {
        category: uploadCategory,
        name: uploadName,
        document_number: uploadDocNumber,
        notes: uploadNotes,
      });
      success('Document Uploaded', 'Document stored and linked to this trip.');
      setUploadOpen(false);
      setUploadFile(null);
      setUploadName('');
      setUploadDocNumber('');
      setUploadNotes('');
      await loadDocuments({ force: true });
    } catch (err) {
      error('Upload Failed', err.message || 'Could not upload trip document.');
    } finally {
      setUploading(false);
    }
  };

  const openVersions = async (doc) => {
    setVersionsDoc(doc);
    setVersionsLoading(true);
    try {
      const list = await getDocumentVersions(doc.id);
      setVersionsList(Array.isArray(list) ? list : []);
    } catch (err) {
      error('History Load Failed', err.message || 'Could not load version history.');
    } finally {
      setVersionsLoading(false);
    }
  };

  const handleReplaceSubmit = async (e) => {
    e.preventDefault();
    if (!replaceTarget || !replaceFile) return;
    setReplacing(true);
    try {
      await replaceDocument(replaceTarget.id, replaceFile, replaceNotes);
      success('Document Replaced', 'New version uploaded; previous version archived in history.');
      setReplaceTarget(null);
      setReplaceFile(null);
      setReplaceNotes('');
      await loadDocuments({ force: true });
    } catch (err) {
      error('Replace Failed', err.message || 'Could not replace document.');
    } finally {
      setReplacing(false);
    }
  };

  const handleDelete = async (doc) => {
    if (!window.confirm(`Delete "${doc.name || doc.original_filename}" (v${doc.version}) from this trip?`)) return;
    try {
      await deleteDocument(doc.id);
      success('Document Deleted', 'Removed document from trip records.');
      await loadDocuments({ force: true });
    } catch (err) {
      error('Delete Denied', err.message || 'You do not have permission to delete this document.');
    }
  };

  const handleDownload = async (doc) => {
    try {
      await downloadDocumentFile(doc.id, doc.original_filename || 'document.pdf');
    } catch (err) {
      error('Download Failed', err.message || 'Could not download document.');
    }
  };

  const availability = bundle?.availability || [];
  const allDocs = bundle?.documents || [];
  const filteredDocs = allDocs.filter((d) => {
    const grp = (d.document_group || 'COMPLIANCE').toUpperCase();
    if (groupFilter !== 'ALL' && grp !== groupFilter) return false;
    if (search.trim()) {
      const q = search.trim().toLowerCase();
      return (
        (d.name || '').toLowerCase().includes(q) ||
        (d.original_filename || '').toLowerCase().includes(q) ||
        (d.category || '').toLowerCase().includes(q) ||
        (d.document_number || '').toLowerCase().includes(q)
      );
    }
    return true;
  });

  // Compact availability card for main Trip Details tab
  if (compact) {
    return (
      <Card>
        <CardHeader className="flex flex-row items-center justify-between gap-3">
          <div>
            <CardTitle className="text-base flex items-center gap-2">
              <FileText className="h-4 w-4 text-brand-600" />
              Trip Documents {bundle?.lr_number ? `· ${bundle.lr_number}` : ''}
            </CardTitle>
            <p className="text-xs text-content-muted mt-0.5">
              Click any available document to preview/download, or generate official PDFs.
            </p>
          </div>
          <div className="flex items-center gap-2">
            {canManageDocs && (
              <Button
                size="sm"
                variant="outline"
                icon={<Sparkles className="h-3.5 w-3.5 text-brand-600" />}
                onClick={() => {
                  setGenTemplate('LORRY_RECEIPT');
                  setGenForceNew(false);
                  setGenerateOpen(true);
                }}
              >
                {availability.find((a) => a.key === 'LR' && a.status !== 'PENDING') ? 'LR PDF' : 'Generate LR'}
              </Button>
            )}
            {onOpenDocumentsTab && (
              <Button size="sm" variant="primary" onClick={onOpenDocumentsTab}>
                Manage Documents
              </Button>
            )}
          </div>
        </CardHeader>
        <div className="p-4 pt-0">
          {loading ? (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
              {[1, 2, 3].map((k) => (
                <div key={k} className="h-14 rounded-lg border border-border bg-surface-secondary/60 animate-pulse" />
              ))}
            </div>
          ) : loadError ? (
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-3 rounded-lg border border-red-200 bg-red-50/70 text-xs">
              <div className="flex items-start gap-2 text-red-700">
                <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
                <span>Unable to load trip documents: {loadError}</span>
              </div>
              <Button
                size="sm"
                variant="outline"
                icon={<RefreshCw className="h-3.5 w-3.5" />}
                onClick={() => loadDocuments({ force: true, showErrorToast: true })}
              >
                Retry
              </Button>
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
              {availability
                .filter((item) =>
                  ['LR', 'POD', 'RECEIVER_SIGNATURE', 'DELIVERY_PHOTO', 'FREIGHT_INVOICE', 'TRIP_SELFIE', 'EWAY_BILL'].includes(item.key) ||
                  item.status !== 'PENDING'
                )
                .map((item) => {
                  const matchedDoc = item.latest_document_id
                    ? allDocs.find((d) => d.id === item.latest_document_id)
                    : null;
                  const countSuffix = item.count > 1 ? ` · ${item.count} files` : '';
                  const statusLabel =
                    item.status === 'GENERATED'
                      ? `Generated (v${item.version || 1})`
                      : item.status === 'UPLOADED'
                      ? `Uploaded${countSuffix}`
                      : item.status === 'CAPTURED'
                      ? 'Captured'
                      : 'Pending';
                  return (
                    <button
                      key={item.key}
                      type="button"
                      onClick={() => {
                        if (matchedDoc) openPreview(matchedDoc);
                        else if (item.can_generate && canManageDocs) {
                          setGenTemplate(item.template_type || 'LORRY_RECEIPT');
                          setGenForceNew(false);
                          setGenerateOpen(true);
                        } else if (onOpenDocumentsTab) {
                          onOpenDocumentsTab();
                        }
                      }}
                      className="flex items-center justify-between p-2.5 rounded-lg border border-border bg-surface-secondary/50 hover:border-brand-500/50 hover:bg-brand-50/30 transition text-left"
                    >
                      <div className="min-w-0 pr-2">
                        <span className="text-xs font-semibold text-content block truncate">{item.label}</span>
                        <span className="text-[11px] text-content-muted">{GROUP_LABELS[item.group] || item.group}</span>
                      </div>
                      <Badge variant={availabilityVariant(item.status)} size="sm">
                        {statusLabel}
                      </Badge>
                    </button>
                  );
                })}
            </div>
          )}
        </div>
        {renderModals()}
      </Card>
    );
  }

  function renderModals() {
    return (
      <>
        {/* Authenticated PDF / Image Preview Modal */}
        <Modal
          open={Boolean(previewDoc)}
          onClose={() => {
            setPreviewDoc(null);
            if (previewBlobUrl) {
              URL.revokeObjectURL(previewBlobUrl);
              setPreviewBlobUrl(null);
            }
          }}
          title={previewDoc?.name || previewDoc?.original_filename || 'Document Preview'}
          description={
            previewDoc
              ? `${previewDoc.category} · Version v${previewDoc.version || 1}${previewDoc.document_number ? ` · ${previewDoc.document_number}` : ''}`
              : ''
          }
          size="xl"
          footer={
            previewDoc && (
              <div className="flex flex-wrap items-center justify-between w-full gap-2">
                <div className="flex items-center gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    icon={<History className="h-3.5 w-3.5" />}
                    onClick={() => openVersions(previewDoc)}
                  >
                    Versions
                  </Button>
                  {canManageDocs && CATEGORY_TO_TEMPLATE[(previewDoc.category || '').toUpperCase()] && (
                    <Button
                      size="sm"
                      variant="outline"
                      icon={<RefreshCw className="h-3.5 w-3.5" />}
                      loading={generating}
                      onClick={() =>
                        handleQuickGenerate(CATEGORY_TO_TEMPLATE[(previewDoc.category || '').toUpperCase()], true, true)
                      }
                    >
                      Regenerate New Version
                    </Button>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <Button
                    size="sm"
                    variant="primary"
                    icon={<Download className="h-3.5 w-3.5" />}
                    onClick={() => handleDownload(previewDoc)}
                  >
                    Download
                  </Button>
                </div>
              </div>
            )
          }
        >
          {previewLoading ? (
            <div className="py-16 text-center text-sm text-content-muted">Loading secure document stream...</div>
          ) : previewBlobUrl ? (
            previewMime.includes('pdf') ? (
              <iframe
                title="PDF Preview"
                src={previewBlobUrl}
                className="w-full h-[68vh] rounded-lg border border-border bg-white"
              />
            ) : (
              <div className="flex justify-center bg-slate-50 rounded-lg p-3 border border-border">
                <img
                  src={previewBlobUrl}
                  alt={previewDoc?.name || 'Document'}
                  className="max-h-[65vh] object-contain rounded"
                />
              </div>
            )
          ) : null}
        </Modal>

        {/* Generate Server-Side PDF Modal */}
        <Modal
          open={generateOpen}
          onClose={() => !generating && setGenerateOpen(false)}
          title="Generate Official Trip PDF"
          description="Generated server-side from verified trip, vehicle, driver & consignee records."
          closable={!generating}
          footer={
            <>
              <Button variant="outline" onClick={() => setGenerateOpen(false)} disabled={generating}>
                Cancel
              </Button>
              <Button variant="primary" onClick={handleGenerateSubmit} loading={generating}>
                Generate PDF
              </Button>
            </>
          }
        >
          <form className="space-y-4" onSubmit={handleGenerateSubmit}>
            <Select
              label="Document Template"
              value={genTemplate}
              onChange={(e) => setGenTemplate(e.target.value)}
            >
              {(bundle?.supported_templates || [
                { template_type: 'LORRY_RECEIPT', label: 'Lorry Receipt (LR)' },
                { template_type: 'DELIVERY_CHALLAN', label: 'Delivery / Dispatch Challan' },
                { template_type: 'FREIGHT_INVOICE', label: 'Tax / Freight Invoice' },
                { template_type: 'POD_CERTIFICATE', label: 'Proof of Delivery (POD)' },
                { template_type: 'TRIP_SUMMARY', label: 'Trip Summary' },
                { template_type: 'LOADING_UNLOADING_REPORT', label: 'Loading & Unloading Report' },
                { template_type: 'EXPENSE_REPORT', label: 'Expense Report' },
                { template_type: 'DRIVER_TRIP_SHEET', label: 'Driver Trip Sheet' },
              ]).map((t) => (
                <option key={t.template_type} value={t.template_type}>
                  {t.label}
                </option>
              ))}
            </Select>

            {['LORRY_RECEIPT', 'DELIVERY_CHALLAN', 'FREIGHT_INVOICE'].includes(genTemplate) && (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <Select
                  label="Payment Terms"
                  value={genPaymentTerms}
                  onChange={(e) => setGenPaymentTerms(e.target.value)}
                >
                  <option value="To Be Billed">To Be Billed</option>
                  <option value="Paid">Paid</option>
                  <option value="To Pay">To Pay</option>
                </Select>
                <Input
                  label="Package Quantity"
                  type="number"
                  min="1"
                  placeholder="Optional"
                  value={genPackageQty}
                  onChange={(e) => setGenPackageQty(e.target.value)}
                />
              </div>
            )}

            {genTemplate === 'LORRY_RECEIPT' && (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <Input
                  label="Weight Unit"
                  value={genWeightUnit}
                  onChange={(e) => setGenWeightUnit(e.target.value)}
                />
                <Input
                  label="Goods Description Override"
                  placeholder={trip.cargo_category || 'Default cargo type'}
                  value={genGoodsDesc}
                  onChange={(e) => setGenGoodsDesc(e.target.value)}
                />
              </div>
            )}

            {genTemplate === 'FREIGHT_INVOICE' && (
              <Input
                label="GST Rate (%)"
                type="number"
                min="0"
                max="28"
                step="0.5"
                value={genGstRate}
                onChange={(e) => setGenGstRate(e.target.value)}
              />
            )}

            <Input
              label="Special Remarks / Instructions"
              placeholder="Optional notes included in PDF"
              value={genNotes}
              onChange={(e) => setGenNotes(e.target.value)}
            />

            <label className="flex items-center gap-2 text-xs text-content-secondary cursor-pointer">
              <input
                type="checkbox"
                checked={genForceNew}
                onChange={(e) => setGenForceNew(e.target.checked)}
              />
              Create new version even if an active version already exists (preserves history)
            </label>
          </form>
        </Modal>

        {/* Upload Trip Document Modal */}
        <Modal
          open={uploadOpen}
          onClose={() => !uploading && setUploadOpen(false)}
          title="Upload Trip Document"
          description={`Attach file directly to trip ${trip.trip_id}. Stored permanently under tenant trip path.`}
          closable={!uploading}
          footer={
            <>
              <Button variant="outline" onClick={() => setUploadOpen(false)} disabled={uploading}>
                Cancel
              </Button>
              <Button variant="primary" onClick={handleUploadSubmit} loading={uploading} disabled={!uploadFile}>
                Upload Document
              </Button>
            </>
          }
        >
          <form className="space-y-4" onSubmit={handleUploadSubmit}>
            <Select
              label="Document Category"
              value={uploadCategory}
              onChange={(e) => setUploadCategory(e.target.value)}
            >
              {UPLOAD_CATEGORY_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </Select>
            <Input
              label="Document Title"
              placeholder="e.g. E-Way Bill #442198"
              value={uploadName}
              onChange={(e) => setUploadName(e.target.value)}
            />
            <Input
              label="Document / Reference Number (Optional)"
              placeholder="e.g. EWB-99887766"
              value={uploadDocNumber}
              onChange={(e) => setUploadDocNumber(e.target.value)}
            />
            <div>
              <label className="block text-sm font-medium text-content-secondary mb-1.5">
                File (PDF, PNG, JPG, WebP · max 20 MB)
              </label>
              <input
                type="file"
                accept=".pdf,.png,.jpg,.jpeg,.webp"
                onChange={(e) => setUploadFile(e.target.files?.[0] || null)}
                className="block w-full text-xs text-content file:mr-3 file:py-2 file:px-3 file:rounded-lg file:border file:border-border file:text-xs file:font-semibold file:bg-surface-secondary hover:file:bg-brand-50"
              />
            </div>
            <Input
              label="Notes (Optional)"
              value={uploadNotes}
              onChange={(e) => setUploadNotes(e.target.value)}
            />
          </form>
        </Modal>

        {/* Replace Attachment Modal */}
        <Modal
          open={Boolean(replaceTarget)}
          onClose={() => !replacing && setReplaceTarget(null)}
          title="Replace Document Version"
          description={replaceTarget ? `Upload new file for ${replaceTarget.name || replaceTarget.original_filename}. Version v${replaceTarget.version} stays in history.` : ''}
          closable={!replacing}
          footer={
            <>
              <Button variant="outline" onClick={() => setReplaceTarget(null)} disabled={replacing}>
                Cancel
              </Button>
              <Button variant="primary" onClick={handleReplaceSubmit} loading={replacing} disabled={!replaceFile}>
                Save New Version
              </Button>
            </>
          }
        >
          <form className="space-y-4" onSubmit={handleReplaceSubmit}>
            <input
              type="file"
              accept=".pdf,.png,.jpg,.jpeg,.webp"
              onChange={(e) => setReplaceFile(e.target.files?.[0] || null)}
              className="block w-full text-xs text-content file:mr-3 file:py-2 file:px-3 file:rounded-lg file:border file:border-border file:text-xs file:font-semibold"
            />
            <Input
              label="Replacement Reason / Notes"
              placeholder="e.g. Updated signed copy from consignee"
              value={replaceNotes}
              onChange={(e) => setReplaceNotes(e.target.value)}
            />
          </form>
        </Modal>

        {/* Version History Modal */}
        <Modal
          open={Boolean(versionsDoc)}
          onClose={() => setVersionsDoc(null)}
          title="Document Version History"
          description={versionsDoc ? `${versionsDoc.name || versionsDoc.original_filename} (${versionsDoc.category})` : ''}
          size="lg"
        >
          {versionsLoading ? (
            <p className="text-sm text-content-muted py-6 text-center">Loading revision history...</p>
          ) : versionsList.length === 0 ? (
            <p className="text-sm text-content-muted py-6 text-center">No version records found.</p>
          ) : (
            <div className="space-y-2.5 max-h-[60vh] overflow-y-auto">
              {versionsList.map((ver) => (
                <div
                  key={ver.id}
                  className="p-3 rounded-lg border border-border bg-surface flex flex-wrap items-center justify-between gap-3"
                >
                  <div>
                    <div className="flex items-center gap-2">
                      <Badge variant={ver.is_current ? 'success' : 'neutral'} size="sm">
                        v{ver.version} {ver.is_current ? '(Current)' : '(Archived)'}
                      </Badge>
                      <span className="text-xs font-semibold text-content">{ver.original_filename}</span>
                    </div>
                    <p className="text-xs text-content-muted mt-1">
                      Created: {ver.created_at ? new Date(ver.created_at).toLocaleString() : '—'}
                      {ver.uploaded_by ? ` · By ${ver.uploaded_by}` : ''}
                      {ver.file_size ? ` · ${formatFileSize(ver.file_size)}` : ''}
                    </p>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <Button size="sm" variant="outline" icon={<Eye className="h-3.5 w-3.5" />} onClick={() => openPreview(ver)}>
                      Preview
                    </Button>
                    <Button size="sm" variant="outline" icon={<Download className="h-3.5 w-3.5" />} onClick={() => handleDownload(ver)}>
                      Download
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </Modal>
      </>
    );
  }

  // Group non-empty categories cleanly (hide empty categories as required!)
  const groupedDocs = {};
  for (const doc of filteredDocs) {
    const grp = (doc.document_group || 'COMPLIANCE').toUpperCase();
    if (!groupedDocs[grp]) groupedDocs[grp] = [];
    groupedDocs[grp].push(doc);
  }
  const visibleGroups = Object.keys(GROUP_LABELS).filter((g) => (groupedDocs[g] || []).length > 0);

  return (
    <div className="space-y-6">
      {/* Top Toolbar */}
      <Card>
        <div className="p-4 flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div className="space-y-1">
            <h3 className="text-base font-semibold text-content flex items-center gap-2">
              <Shield className="h-4 w-4 text-brand-600" />
              Centralized Trip Document Vault {bundle?.lr_number ? `(${bundle.lr_number})` : ''}
            </h3>
            <p className="text-xs text-content-muted">
              All LRs, invoices, PODs, signatures, loading/delivery photos & compliance files scoped exclusively to {trip.trip_id}.
            </p>
          </div>
          {canManageDocs && (
            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                icon={<Upload className="h-4 w-4" />}
                onClick={() => setUploadOpen(true)}
              >
                Upload Document
              </Button>
              <Button
                variant="primary"
                size="sm"
                icon={<FilePlus2 className="h-4 w-4" />}
                onClick={() => {
                  setGenTemplate('LORRY_RECEIPT');
                  setGenForceNew(false);
                  setGenerateOpen(true);
                }}
              >
                Generate PDF
              </Button>
            </div>
          )}
        </div>

        {/* Availability Checklist Chips */}
        {availability.length > 0 && (
          <div className="px-4 pb-4 grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-2">
            {availability.slice(0, 7).map((item) => {
              const docObj = item.latest_document_id ? allDocs.find((d) => d.id === item.latest_document_id) : null;
              return (
                <button
                  key={item.key}
                  type="button"
                  onClick={() => {
                    if (docObj) openPreview(docObj);
                    else if (item.can_generate && canManageDocs) {
                      setGenTemplate(item.template_type || 'LORRY_RECEIPT');
                      setGenForceNew(false);
                      setGenerateOpen(true);
                    }
                  }}
                  className="p-2 rounded-lg border border-border bg-surface-secondary/40 hover:border-brand-500/40 transition text-left"
                >
                  <div className="flex items-center justify-between gap-1 mb-0.5">
                    <span className="text-[11px] font-semibold text-content truncate">{item.label}</span>
                    {item.status !== 'PENDING' ? (
                      <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600 shrink-0" />
                    ) : (
                      <Clock className="h-3.5 w-3.5 text-slate-400 shrink-0" />
                    )}
                  </div>
                  <span className="text-[10px] text-content-muted block">
                    {item.status === 'PENDING'
                      ? 'Pending'
                      : `${item.status}${item.count > 1 ? ` (${item.count})` : item.version ? ` v${item.version}` : ''}`}
                  </span>
                </button>
              );
            })}
          </div>
        )}
      </Card>

      {/* Search & Category Filter */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="flex flex-wrap gap-1.5">
          {['ALL', ...Object.keys(GROUP_LABELS)].map((grp) => (
            <button
              key={grp}
              type="button"
              onClick={() => setGroupFilter(grp)}
              className={`px-3 py-1.5 rounded-full text-xs font-medium border transition ${
                groupFilter === grp
                  ? 'bg-brand-600 text-white border-brand-600'
                  : 'bg-surface text-content-secondary border-border hover:border-brand-500/40'
              }`}
            >
              {grp === 'ALL' ? `All (${allDocs.length})` : GROUP_LABELS[grp]}
            </button>
          ))}
        </div>
        <div className="relative w-full sm:w-64">
          <Search className="h-3.5 w-3.5 text-content-muted absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search trip documents..."
            className="w-full pl-8 pr-3 py-1.5 text-xs rounded-lg border border-border bg-surface text-content focus:outline-none focus:ring-2 focus:ring-brand-500/20"
          />
        </div>
      </div>

      {/* Categorized Sections (Empty categories intentionally hidden) */}
      {loading ? (
        <Card>
          <div className="p-6 space-y-3">
            {[1, 2, 3].map((k) => (
              <div key={k} className="h-16 rounded-lg border border-border bg-surface-secondary/60 animate-pulse" />
            ))}
          </div>
        </Card>
      ) : loadError ? (
        <Card>
          <div className="p-8 text-center space-y-3">
            <AlertTriangle className="h-9 w-9 text-red-500 mx-auto" />
            <p className="text-sm font-semibold text-content">Failed to Load Trip Documents</p>
            <p className="text-xs text-content-muted max-w-md mx-auto">{loadError}</p>
            <div>
              <Button
                size="sm"
                variant="outline"
                icon={<RefreshCw className="h-3.5 w-3.5" />}
                onClick={() => loadDocuments({ force: true, showErrorToast: true })}
              >
                Retry
              </Button>
            </div>
          </div>
        </Card>
      ) : visibleGroups.length === 0 ? (
        <Card>
          <div className="p-10 text-center space-y-3">
            <FileText className="h-10 w-10 text-content-muted mx-auto opacity-40" />
            <p className="text-sm font-medium text-content">No documents attached to this trip yet.</p>
            <p className="text-xs text-content-muted">
              Generate an official Lorry Receipt PDF or upload delivery challans, E-way bills, and loading evidence.
            </p>
            {canManageDocs && (
              <div className="flex justify-center gap-2 pt-2">
                <Button
                  size="sm"
                  variant="outline"
                  icon={<Plus className="h-3.5 w-3.5" />}
                  onClick={() => setUploadOpen(true)}
                >
                  Upload Document
                </Button>
                <Button
                  size="sm"
                  variant="primary"
                  icon={<Sparkles className="h-3.5 w-3.5" />}
                  onClick={() => {
                    setGenTemplate('LORRY_RECEIPT');
                    setGenForceNew(false);
                    setGenerateOpen(true);
                  }}
                >
                  Generate LR PDF
                </Button>
              </div>
            )}
          </div>
        </Card>
      ) : (
        <div className="space-y-4">
          {visibleGroups.map((grp) => (
            <Card key={grp}>
              <CardHeader className="pb-2">
                <CardTitle className="text-sm font-semibold flex items-center justify-between">
                  <span>{GROUP_LABELS[grp] || grp}</span>
                  <Badge variant="neutral" size="sm">{groupedDocs[grp].length}</Badge>
                </CardTitle>
              </CardHeader>
              <div className="divide-y divide-border px-4 pb-2">
                {groupedDocs[grp].map((doc) => {
                  const catUp = (doc.category || '').toUpperCase();
                  const templateForDoc = CATEGORY_TO_TEMPLATE[catUp];
                  return (
                    <div
                      key={doc.id}
                      className="py-3 flex flex-col lg:flex-row lg:items-center justify-between gap-3"
                    >
                      <div className="min-w-0 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-sm font-semibold text-content truncate">
                            {doc.name || doc.original_filename}
                          </span>
                          <Badge variant="neutral" size="sm">{doc.category || 'DOCUMENT'}</Badge>
                          <Badge variant={doc.is_generated ? 'success' : 'info'} size="sm">
                            {doc.document_status || (doc.is_generated ? 'GENERATED' : 'UPLOADED')}
                          </Badge>
                          <Badge variant="neutral" size="sm">v{doc.version || 1}</Badge>
                        </div>
                        <p className="text-xs text-content-muted flex flex-wrap gap-x-3 gap-y-0.5">
                          <span>{fileTypeLabel(doc.mime_type)} · {formatFileSize(doc.file_size)}</span>
                          <span>Date: {doc.created_at ? new Date(doc.created_at).toLocaleString() : '—'}</span>
                          <span>By: {doc.uploaded_by || 'System'}</span>
                          {doc.document_number && <span>Ref: {doc.document_number}</span>}
                        </p>
                      </div>

                      <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                        <Button size="sm" variant="outline" icon={<Eye className="h-3.5 w-3.5" />} onClick={() => openPreview(doc)}>
                          Preview
                        </Button>
                        <Button size="sm" variant="outline" icon={<Download className="h-3.5 w-3.5" />} onClick={() => handleDownload(doc)}>
                          Download
                        </Button>
                        <Button size="sm" variant="outline" icon={<History className="h-3.5 w-3.5" />} onClick={() => openVersions(doc)}>
                          History
                        </Button>
                        {canManageDocs && templateForDoc && REGENERABLE_CATEGORIES.has(catUp) && (
                          <Button
                            size="sm"
                            variant="outline"
                            icon={<RefreshCw className="h-3.5 w-3.5" />}
                            loading={generating}
                            onClick={() => handleQuickGenerate(templateForDoc, true, true)}
                          >
                            Regenerate
                          </Button>
                        )}
                        {canManageDocs && !doc.is_generated && (
                          <Button
                            size="sm"
                            variant="outline"
                            icon={<Upload className="h-3.5 w-3.5" />}
                            onClick={() => setReplaceTarget(doc)}
                          >
                            Replace
                          </Button>
                        )}
                        {canDelete && (
                          <Button
                            size="sm"
                            variant="outline"
                            icon={<Trash2 className="h-3.5 w-3.5 text-red-600" />}
                            onClick={() => handleDelete(doc)}
                          />
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </Card>
          ))}
        </div>
      )}

      {renderModals()}
    </div>
  );
}
export default TripDocumentsPanel;
