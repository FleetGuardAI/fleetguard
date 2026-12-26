import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Archive,
  CalendarClock,
  CheckCircle2,
  Download,
  Eye,
  FileSpreadsheet,
  FileText,
  Play,
  Plus,
  RefreshCw,
  Save,
  Search,
  SlidersHorizontal,
  Trash2,
} from 'lucide-react';
import analyticsApi from '@/api/analyticsApi';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/Input';
import { Loader } from '@/components/ui/Loader';
import { Modal } from '@/components/ui/Modal';
import { useToast } from '@/components/ui/Toast';
import { cn } from '@/utils/cn';

function triggerBlobDownload(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

const FALLBACK_TEMPLATES = [
  { code: 'EXECUTIVE_BUSINESS', name: 'Executive Business Report', category: 'EXECUTIVE', description: 'Full executive KPIs, revenue, expense, profit margin, utilization & compliance.' },
  { code: 'MONTHLY_FLEET_PERFORMANCE', name: 'Monthly Fleet Performance', category: 'FLEET', description: 'Vehicle utilization, availability, distance travelled, mileage & profit per vehicle.' },
  { code: 'VEHICLE_PROFITABILITY', name: 'Vehicle Profitability', category: 'FINANCIAL', description: 'Revenue, recognized expenditure, maintenance cost, net profit & margin by truck.' },
  { code: 'DRIVER_PERFORMANCE', name: 'Driver Performance', category: 'DRIVER', description: 'Trips completed, OTD %, fuel efficiency, expense approval rates & leaderboard score.' },
  { code: 'FUEL_CONSUMPTION', name: 'Fuel Consumption & Telematics', category: 'FUEL', description: 'Fuel fills, cost, mileage km/L, GPS vs trip distance & purchase discrepancies.' },
  { code: 'EXPENSE_LEDGER', name: 'Expense Ledger', category: 'FINANCIAL', description: 'Itemized fleet & trip expenses across statuses, categories & drivers.' },
  { code: 'PAYMENT_SETTLEMENT', name: 'Payment Settlement', category: 'FINANCIAL', description: 'Completed settlements, customer receipts, payment methods & reconciliation states.' },
  { code: 'TRIP_SUMMARY', name: 'Trip Summary', category: 'OPERATIONS', description: 'Trip-by-trip operational & financial ledger with customer, route, distance & status.' },
  { code: 'ROUTE_PROFITABILITY', name: 'Route Profitability', category: 'OPERATIONS', description: 'Corridor frequency, revenue, expense, net profit, deviations & OTD performance.' },
  { code: 'MAINTENANCE_COST', name: 'Maintenance Cost', category: 'MAINTENANCE', description: 'Service costs, parts & labour breakdown, downtime hours & breakdowns by vehicle.' },
  { code: 'DOCUMENT_COMPLIANCE', name: 'Document Compliance', category: 'COMPLIANCE', description: 'Vehicle & driver regulatory expiry posture, missing documents & verification backlog.' },
  { code: 'MONTHLY_PNL', name: 'Monthly Profit & Loss', category: 'FINANCIAL', description: 'Period-by-period realized revenue, recognized operating expenses, net profit & cashflow.' },
];

export function ReportBuilderPanel({ globalFilters, filterOptions, canGenerate, canExport, onReportCreated }) {
  const { success, error } = useToast();
  const [templates, setTemplates] = useState(FALLBACK_TEMPLATES);
  const [templatesLoading, setTemplatesLoading] = useState(true);
  const [templateSearch, setTemplateSearch] = useState('');
  const [templateCategory, setTemplateCategory] = useState('ALL');
  const [savedConfigs, setSavedConfigs] = useState([]);
  const [selectedTemplate, setSelectedTemplate] = useState('EXECUTIVE_BUSINESS');
  const [reportName, setReportName] = useState('');
  const [customerName, setCustomerName] = useState('');
  const [sortField, setSortField] = useState('');
  const [sortDir, setSortDir] = useState('desc');
  const [selectedMetrics, setSelectedMetrics] = useState([]);
  const [previewData, setPreviewData] = useState(null);
  const [previewing, setPreviewing] = useState(false);
  const [generating, setGenerating] = useState(false);

  const loadMeta = useCallback(async () => {
    setTemplatesLoading(true);
    try {
      const [tRes, cRes] = await Promise.allSettled([
        analyticsApi.listTemplates(),
        analyticsApi.listSavedConfigs(),
      ]);
      if (tRes.status === 'fulfilled' && Array.isArray(tRes.value?.templates) && tRes.value.templates.length > 0) {
        setTemplates(tRes.value.templates);
      }
      if (cRes.status === 'fulfilled') {
        setSavedConfigs(cRes.value?.configs || []);
      }
    } finally {
      setTemplatesLoading(false);
    }
  }, []);

  useEffect(() => {
    loadMeta();
  }, [loadMeta]);

  const effectiveGrouping = globalFilters?.grouping || 'month';

  const buildPayload = () => ({
    template_code: selectedTemplate,
    filters: { ...globalFilters, customer_name: customerName || undefined },
    metrics: selectedMetrics.length > 0 ? selectedMetrics : null,
    grouping: effectiveGrouping,
    sorting: sortField ? { field: sortField, direction: sortDir } : null,
  });

  const handlePreview = async () => {
    setPreviewing(true);
    try {
      const res = await analyticsApi.previewReport(buildPayload());
      setPreviewData(res);
    } catch (e) {
      error('Preview Failed', e?.message || 'Could not generate report preview.');
    } finally {
      setPreviewing(false);
    }
  };

  const handleSaveConfig = async () => {
    const name = reportName.trim() || `${selectedTemplate.replace(/_/g, ' ')} Config`;
    try {
      await analyticsApi.saveConfig({ name, ...buildPayload() });
      success('Configuration Saved', `Saved "${name}" for quick reuse.`);
      loadMeta();
    } catch (e) {
      error('Save Failed', e?.message || 'Could not save report configuration.');
    }
  };

  const handleGenerate = async (fmt) => {
    setGenerating(true);
    try {
      const res = await analyticsApi.generateReport({
        ...buildPayload(),
        report_name: reportName.trim() || undefined,
        file_format: fmt,
      });
      success('Report Generated', `Archived ${res?.report?.report_uid} (${fmt}).`);
      onReportCreated?.();
      if (canExport && res?.report?.id) {
        const { blob, filename } = await analyticsApi.downloadArchivedReport(res.report.id, res.report.file_name);
        triggerBlobDownload(blob, filename);
      }
    } catch (e) {
      error('Generation Failed', e?.message || 'Failed to generate report.');
    } finally {
      setGenerating(false);
    }
  };

  const applySavedConfig = (cfg) => {
    setSelectedTemplate(cfg.template_code);
    setReportName(cfg.name);
    setSelectedMetrics(cfg.metrics || []);
  };

  const categories = ['ALL', ...Array.from(new Set(templates.map((t) => t.category).filter(Boolean)))];
  const filteredTemplates = templates.filter((t) => {
    const catOk = templateCategory === 'ALL' || t.category === templateCategory;
    const q = templateSearch.trim().toLowerCase();
    const qOk = !q || t.name.toLowerCase().includes(q) || (t.description || '').toLowerCase().includes(q) || t.category.toLowerCase().includes(q);
    return catOk && qOk;
  });
  const activeTemplateObj = templates.find((t) => t.code === selectedTemplate) || templates[0];

  return (
    <div className="space-y-5 min-w-0">
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5 min-w-0">
        {/* Template Selector */}
        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-4 lg:col-span-2 min-w-0">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
                <SlidersHorizontal className="w-4 h-4 text-[#0F9D58]" />
                Enterprise Report Builder ({templates.length} Templates)
              </h3>
              <p className="text-xs text-slate-500 mt-0.5">
                Pick a report template below. Global date, vehicle, driver, and grouping ({effectiveGrouping}) filters apply automatically.
              </p>
            </div>
            <span className="px-2.5 py-1 rounded-full bg-emerald-50 border border-emerald-200 text-[11px] font-semibold text-[#087540]">
              Grouping: {effectiveGrouping}
            </span>
          </div>

          {/* Searchable Dropdown + Category Filter */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-[11px] font-semibold text-slate-500 mb-1">Report Template</label>
              <select
                aria-label="Report Template Selector"
                value={selectedTemplate}
                onChange={(e) => {
                  setSelectedTemplate(e.target.value);
                  setSelectedMetrics([]);
                  setPreviewData(null);
                }}
                className="w-full h-9 rounded-xl border border-slate-200 px-3 text-xs font-semibold bg-white text-slate-900"
              >
                {templates.map((tpl) => (
                  <option key={tpl.code} value={tpl.code}>
                    [{tpl.category}] {tpl.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-semibold text-slate-500 mb-1">Search Templates</label>
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <Input
                  aria-label="Search templates"
                  value={templateSearch}
                  onChange={(e) => setTemplateSearch(e.target.value)}
                  placeholder="Filter by name or metric..."
                  className="pl-8 text-xs h-9 w-full"
                />
              </div>
            </div>
          </div>

          <div className="flex flex-wrap gap-1.5">
            {categories.map((cat) => (
              <button
                key={cat}
                type="button"
                onClick={() => setTemplateCategory(cat)}
                className={cn(
                  'px-2.5 py-1 rounded-full text-[11px] font-semibold border transition-colors',
                  templateCategory === cat
                    ? 'bg-[#0F9D58] text-white border-[#0F9D58]'
                    : 'bg-slate-50 text-slate-600 border-slate-200 hover:bg-slate-100'
                )}
              >
                {cat === 'ALL' ? 'All Categories' : cat}
              </button>
            ))}
          </div>

          {templatesLoading && templates.length === 0 ? (
            <div className="py-8 flex justify-center"><Loader size="md" /></div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-2.5 max-h-64 overflow-y-auto pr-1">
              {filteredTemplates.map((tpl) => (
                <button
                  key={tpl.code}
                  type="button"
                  onClick={() => { setSelectedTemplate(tpl.code); setSelectedMetrics([]); setPreviewData(null); }}
                  className={cn(
                    'text-left p-3 rounded-xl border transition-all',
                    selectedTemplate === tpl.code
                      ? 'border-[#0F9D58] bg-emerald-50/70 ring-1 ring-[#0F9D58]'
                      : 'border-slate-200 hover:border-emerald-300 bg-white'
                  )}
                >
                  <div className="text-[10px] font-bold uppercase text-[#087540]">{tpl.category}</div>
                  <div className="text-xs font-bold text-slate-900 mt-0.5">{tpl.name}</div>
                  <div className="text-[11px] text-slate-500 mt-1 line-clamp-2">{tpl.description}</div>
                </button>
              ))}
            </div>
          )}

          {activeTemplateObj && (
            <div className="rounded-xl bg-slate-50 border border-slate-200 px-3 py-2 text-xs text-slate-700">
              <span className="font-bold text-slate-900">Selected: {activeTemplateObj.name}</span> — {activeTemplateObj.description}
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2 border-t border-slate-100">
            <Input
              aria-label="Custom report title"
              value={reportName}
              onChange={(e) => setReportName(e.target.value)}
              placeholder="Custom report title (optional)"
              className="text-xs sm:col-span-2"
            />
            <select
              aria-label="Customer filter"
              value={customerName}
              onChange={(e) => setCustomerName(e.target.value)}
              className="rounded-xl border border-slate-200 px-3 py-2 text-xs bg-white"
            >
              <option value="">All Customers</option>
              {(filterOptions?.customers || []).map((c) => (
                <option key={c} value={c}>{c}</option>
              ))}
            </select>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
            <div className="flex flex-wrap items-center gap-2">
              <Button variant="outline" size="sm" onClick={handlePreview} disabled={previewing} className="gap-1.5">
                <Eye className="w-3.5 h-3.5" />
                {previewing ? 'Loading Preview...' : 'Preview Report'}
              </Button>
              {canGenerate && (
                <Button variant="outline" size="sm" onClick={handleSaveConfig} className="gap-1.5">
                  <Save className="w-3.5 h-3.5" />
                  Save Config
                </Button>
              )}
            </div>

            {canGenerate && (
              <div className="flex flex-col items-end gap-1">
                <div className="flex flex-wrap items-center gap-2">
                  <Button size="sm" variant="outline" onClick={() => handleGenerate('CSV')} disabled={generating} className="gap-1">
                    <Download className="w-3.5 h-3.5" /> Export CSV
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => handleGenerate('XLSX')} disabled={generating} className="gap-1 border-emerald-200 text-[#087540]">
                    <FileSpreadsheet className="w-3.5 h-3.5" /> Export Excel
                  </Button>
                  <Button size="sm" onClick={() => handleGenerate('PDF')} disabled={generating} className="gap-1 bg-[#0F9D58] hover:bg-[#087540] text-white">
                    <FileText className="w-3.5 h-3.5" /> Generate PDF
                  </Button>
                </div>
                <span className="text-[10px] text-slate-400">All exports are automatically archived in Historical Archive.</span>
              </div>
            )}
          </div>
        </div>

        {/* Saved Configurations */}
        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-3 min-w-0">
          <h3 className="text-sm font-bold text-slate-900">Saved Configurations</h3>
          {savedConfigs.length === 0 ? (
            <p className="text-xs text-slate-500">No saved configurations yet. Customize filters and click Save Config.</p>
          ) : (
            <div className="space-y-2 max-h-72 overflow-y-auto">
              {savedConfigs.map((cfg) => (
                <div key={cfg.id} className="p-2.5 rounded-xl border border-slate-200 flex items-center justify-between gap-2 hover:bg-slate-50">
                  <button type="button" onClick={() => applySavedConfig(cfg)} className="text-left flex-1">
                    <div className="text-xs font-bold text-slate-900">{cfg.name}</div>
                    <div className="text-[11px] text-slate-500">{cfg.template_code}</div>
                  </button>
                  {canGenerate && (
                    <button
                      type="button"
                      onClick={async () => {
                        await analyticsApi.deleteSavedConfig(cfg.id);
                        loadMeta();
                      }}
                      className="text-slate-400 hover:text-rose-600 p-1"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Live Preview Table */}
      {previewData && (
        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="text-sm font-bold text-slate-900">
                Preview: {previewData.template?.name} ({previewData.row_count} rows)
              </h3>
              <p className="text-xs text-slate-500">Period: {previewData.period_label}</p>
            </div>
            <div className="flex items-center gap-2 text-xs">
              <span className="text-slate-500">Sort column:</span>
              <select
                value={sortField}
                onChange={(e) => setSortField(e.target.value)}
                className="rounded-lg border border-slate-200 px-2 py-1 text-xs"
              >
                <option value="">Default</option>
                {(previewData.columns || []).map((c) => (
                  <option key={c.key} value={c.key}>{c.label}</option>
                ))}
              </select>
              <select
                value={sortDir}
                onChange={(e) => setSortDir(e.target.value)}
                className="rounded-lg border border-slate-200 px-2 py-1 text-xs"
              >
                <option value="desc">Desc</option>
                <option value="asc">Asc</option>
              </select>
            </div>
          </div>

          <div className="overflow-x-auto border border-slate-200 rounded-xl">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-slate-600 uppercase border-b border-slate-200">
                <tr>
                  {(previewData.columns || []).map((c) => (
                    <th key={c.key} className="py-2.5 px-3 whitespace-nowrap">{c.label}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {(previewData.rows || []).slice(0, 50).map((row, idx) => (
                  <tr key={idx} className="hover:bg-slate-50">
                    {(previewData.columns || []).map((c) => (
                      <td key={c.key} className="py-2 px-3 text-slate-700 whitespace-nowrap">
                        {row[c.key] !== null && row[c.key] !== undefined ? String(row[c.key]) : '—'}
                      </td>
                    ))}
                  </tr>
                ))}
                {(!previewData.rows || previewData.rows.length === 0) && (
                  <tr>
                    <td colSpan={Math.max(1, (previewData.columns || []).length)} className="py-8 text-center text-slate-500">
                      No rows matched the current filter criteria.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

export function ReportArchivePanel({ canExport, canGenerate, canManage, refreshTrigger, onGoToBuilder }) {
  const { success, error } = useToast();
  const errorRef = useRef(error);
  errorRef.current = error;
  const [reports, setReports] = useState([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [category, setCategory] = useState('');
  const [previewModal, setPreviewModal] = useState(null);

  const loadArchive = useCallback(async () => {
    setLoading(true);
    try {
      const res = await analyticsApi.listArchivedReports({ search, category });
      setReports(res?.reports || []);
    } catch (e) {
      errorRef.current?.('Archive Error', e?.message || 'Failed to load archived reports.');
    } finally {
      setLoading(false);
    }
  }, [search, category]);

  useEffect(() => {
    loadArchive();
  }, [loadArchive, refreshTrigger]);

  const handleDownload = async (r) => {
    try {
      const { blob, filename } = await analyticsApi.downloadArchivedReport(r.id, r.file_name);
      triggerBlobDownload(blob, filename);
      success('Downloaded', filename);
    } catch (e) {
      error('Download Failed', e?.message || 'Could not download archived file.');
    }
  };

  return (
    <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-4 min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-3 min-w-0">
        <div className="min-w-0">
          <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
            <Archive className="w-4 h-4 text-[#0F9D58]" />
            Historical Report Archive
          </h3>
          <p className="text-xs text-slate-500">Every generated PDF, Excel, and CSV report persisted with filters &amp; audit trail.</p>
        </div>

        <div className="flex flex-wrap items-center gap-2 w-full sm:w-auto min-w-0">
          <div className="relative flex-1 sm:flex-initial min-w-0">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <Input
              aria-label="Search archive"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search report name or ID..."
              className="pl-8 text-xs w-full sm:w-56"
            />
          </div>
          <select
            aria-label="Filter archive by category"
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className="rounded-xl border border-slate-200 px-3 py-2 text-xs bg-white shrink-0"
          >
            <option value="">All Categories</option>
            <option value="EXECUTIVE">Executive</option>
            <option value="FINANCIAL">Financial</option>
            <option value="FLEET">Fleet</option>
            <option value="DRIVER">Driver</option>
            <option value="FUEL">Fuel</option>
            <option value="OPERATIONS">Operations</option>
            <option value="MAINTENANCE">Maintenance</option>
            <option value="COMPLIANCE">Compliance</option>
          </select>
          <Button variant="outline" size="sm" onClick={loadArchive} className="shrink-0"><RefreshCw className="w-3.5 h-3.5" /></Button>
        </div>
      </div>

      {loading ? (
        <div className="py-10 flex justify-center"><Loader size="md" /></div>
      ) : reports.length === 0 ? (
        <div className="py-12 text-center space-y-3">
          <Archive className="w-8 h-8 text-slate-300 mx-auto" />
          <p className="text-xs text-slate-500 max-w-md mx-auto">
            No historical reports generated yet. Use Export or Report Builder to generate and archive your first report.
          </p>
          {onGoToBuilder && (
            <Button size="sm" onClick={onGoToBuilder} className="bg-[#0F9D58] hover:bg-[#087540] text-white gap-1.5">
              <SlidersHorizontal className="w-3.5 h-3.5" /> Build First Report
            </Button>
          )}
        </div>
      ) : (
        <div className="overflow-x-auto border border-slate-200 rounded-xl">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 text-slate-600 uppercase border-b border-slate-200">
              <tr>
                <th className="py-2.5 px-3">Report ID</th>
                <th className="py-2.5 px-3">Report Name</th>
                <th className="py-2.5 px-3">Category</th>
                <th className="py-2.5 px-3">Generated By</th>
                <th className="py-2.5 px-3">Date</th>
                <th className="py-2.5 px-3">Format</th>
                <th className="py-2.5 px-3">Rows</th>
                <th className="py-2.5 px-3">Status</th>
                <th className="py-2.5 px-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {reports.map((r) => (
                <tr key={r.id} className="hover:bg-slate-50">
                  <td className="py-2.5 px-3 font-mono font-semibold text-[#087540]">{r.report_uid}</td>
                  <td className="py-2.5 px-3 font-semibold text-slate-900">{r.report_name}</td>
                  <td className="py-2.5 px-3">{r.category}</td>
                  <td className="py-2.5 px-3 text-slate-600">{r.generated_by_name || 'System'}</td>
                  <td className="py-2.5 px-3 text-slate-500 whitespace-nowrap">{r.created_at ? new Date(r.created_at).toLocaleString() : '—'}</td>
                  <td className="py-2.5 px-3"><span className="px-2 py-0.5 rounded bg-slate-100 font-bold">{r.file_format}</span></td>
                  <td className="py-2.5 px-3 tabular-nums">{r.row_count}</td>
                  <td className="py-2.5 px-3"><span className="px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 font-semibold">{r.status}</span></td>
                  <td className="py-2.5 px-3 text-right whitespace-nowrap space-x-1">
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={async () => {
                        const det = await analyticsApi.getArchivedReportDetail(r.id);
                        setPreviewModal(det);
                      }}
                      className="h-7 px-2 text-xs"
                    >
                      <Eye className="w-3 h-3" />
                    </Button>
                    {canExport && (
                      <Button variant="outline" size="sm" onClick={() => handleDownload(r)} className="h-7 px-2 text-xs">
                        <Download className="w-3 h-3" />
                      </Button>
                    )}
                    {canGenerate && (
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={async () => {
                          await analyticsApi.regenerateArchivedReport(r.id);
                          success('Regenerated', 'Fresh snapshot archived.');
                          loadArchive();
                        }}
                        className="h-7 px-2 text-xs"
                        title="Regenerate fresh snapshot"
                      >
                        <RefreshCw className="w-3 h-3" />
                      </Button>
                    )}
                    {canManage && (
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={async () => {
                          await analyticsApi.deleteArchivedReport(r.id);
                          success('Deleted', 'Report removed from archive.');
                          loadArchive();
                        }}
                        className="h-7 px-2 text-xs text-rose-600"
                      >
                        <Trash2 className="w-3 h-3" />
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Modal
        open={Boolean(previewModal)}
        onClose={() => setPreviewModal(null)}
        size="xl"
        title={previewModal?.report?.report_name || 'Report Preview'}
        description={previewModal?.report ? `${previewModal.report.report_uid} · ${previewModal.report.file_format}` : ''}
      >
        {previewModal?.preview && (
          <div className="overflow-x-auto max-h-[420px] border border-slate-200 rounded-xl">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-slate-600 uppercase border-b border-slate-200 sticky top-0">
                <tr>
                  {(previewModal.preview.columns || []).map((c) => (
                    <th key={c.key} className="py-2 px-3">{c.label}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {(previewModal.preview.rows || []).slice(0, 50).map((row, idx) => (
                  <tr key={idx}>
                    {(previewModal.preview.columns || []).map((c) => (
                      <td key={c.key} className="py-2 px-3 whitespace-nowrap">{String(row[c.key] ?? '—')}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Modal>
    </div>
  );
}

export function ScheduledReportsPanel({ canSchedule }) {
  const { success, error } = useToast();
  const errorRef = useRef(error);
  errorRef.current = error;
  const [schedules, setSchedules] = useState([]);
  const [logs, setLogs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [modalOpen, setModalOpen] = useState(false);
  const [form, setForm] = useState({
    name: '',
    template_code: 'EXECUTIVE_BUSINESS',
    frequency: 'WEEKLY',
    day_of_week: 0,
    day_of_month: 1,
    run_hour: 8,
    file_format: 'PDF',
    timezone_name: 'Asia/Kolkata',
    recipientsText: '',
  });

  const loadSchedules = useCallback(async () => {
    setLoading(true);
    try {
      const res = await analyticsApi.listSchedules();
      setSchedules(res?.schedules || []);
      setLogs(res?.delivery_logs || []);
    } catch (e) {
      errorRef.current?.('Schedules Error', e?.message || 'Could not load scheduled reports.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadSchedules();
  }, [loadSchedules]);

  const handleCreate = async (e) => {
    e.preventDefault();
    try {
      await analyticsApi.createSchedule({
        name: form.name,
        template_code: form.template_code,
        frequency: form.frequency,
        day_of_week: Number(form.day_of_week),
        day_of_month: Number(form.day_of_month),
        run_hour: Number(form.run_hour),
        file_format: form.file_format,
        timezone_name: form.timezone_name,
        recipients: form.recipientsText.split(',').map((s) => s.trim()).filter(Boolean),
      });
      success('Schedule Created', 'Automated report schedule is now active.');
      setModalOpen(false);
      setForm((f) => ({ ...f, name: '', recipientsText: '' }));
      loadSchedules();
    } catch (err) {
      error('Save Failed', err?.message || 'Could not create schedule.');
    }
  };

  return (
    <div className="space-y-5 min-w-0">
      <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-4 min-w-0">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
              <CalendarClock className="w-4 h-4 text-[#0F9D58]" />
              Automated Scheduled Reports
            </h3>
            <p className="text-xs text-slate-500">Timezone-aware Daily, Weekly &amp; Monthly reports with duplicate-execution protection.</p>
          </div>
          {canSchedule && (
            <Button size="sm" onClick={() => setModalOpen(true)} className="bg-[#0F9D58] hover:bg-[#087540] text-white gap-1.5">
              <Plus className="w-3.5 h-3.5" /> New Schedule
            </Button>
          )}
        </div>

        {loading ? (
          <div className="py-10 flex justify-center"><Loader size="md" /></div>
        ) : schedules.length === 0 ? (
          <div className="py-10 text-center text-xs text-slate-500">No scheduled reports configured yet.</div>
        ) : (
          <div className="space-y-2.5">
            {schedules.map((s) => (
              <div key={s.id} className="p-3.5 rounded-xl border border-slate-200 flex flex-col md:flex-row md:items-center justify-between gap-3">
                <div className="space-y-1">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-xs font-bold text-slate-900">{s.name}</span>
                    <span className="px-2 py-0.5 rounded bg-emerald-50 text-[#087540] text-[10px] font-bold">{s.frequency}</span>
                    <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 text-[10px] font-bold">{s.file_format}</span>
                    <span className={cn('px-2 py-0.5 rounded text-[10px] font-bold', s.is_active ? 'bg-emerald-100 text-emerald-800' : 'bg-slate-200 text-slate-600')}>
                      {s.is_active ? 'ACTIVE' : 'PAUSED'}
                    </span>
                  </div>
                  <div className="text-[11px] text-slate-500 flex flex-wrap gap-x-4">
                    <span>Template: <b>{s.template_code}</b></span>
                    <span>TZ: <b>{s.timezone_name}</b></span>
                    <span>Recipients: <b>{(s.recipients || []).join(', ') || 'Archive Only'}</b></span>
                    <span>Next Run: <b>{s.next_run_at ? new Date(s.next_run_at).toLocaleString() : '—'}</b></span>
                  </div>
                </div>

                {canSchedule && (
                  <div className="flex items-center gap-1.5">
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={async () => {
                        await analyticsApi.runScheduleNow(s.id);
                        success('Executed', 'Scheduled report generated & archived.');
                        loadSchedules();
                      }}
                      className="text-xs gap-1"
                    >
                      <Play className="w-3 h-3" /> Run Now
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={async () => {
                        await analyticsApi.updateSchedule(s.id, { is_active: !s.is_active });
                        loadSchedules();
                      }}
                      className="text-xs"
                    >
                      {s.is_active ? 'Pause' : 'Activate'}
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={async () => {
                        await analyticsApi.deleteSchedule(s.id);
                        loadSchedules();
                      }}
                      className="text-xs text-rose-600"
                    >
                      <Trash2 className="w-3 h-3" />
                    </Button>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Delivery Logs */}
      {logs.length > 0 && (
        <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-3">
          <h4 className="text-xs font-bold uppercase text-slate-600">Recent Delivery &amp; Execution History</h4>
          <div className="space-y-1.5 text-xs">
            {logs.slice(0, 15).map((l) => (
              <div key={l.id} className="flex items-center justify-between py-1.5 border-b border-slate-100">
                <span className="flex items-center gap-2">
                  <CheckCircle2 className="w-3.5 h-3.5 text-[#0F9D58]" />
                  <span>Schedule #{l.schedule_id} · Report #{l.report_id || '—'}</span>
                </span>
                <span className="font-mono text-[11px] text-slate-500">{l.status} · {l.delivered_at ? new Date(l.delivered_at).toLocaleString() : ''}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title="Create Scheduled Report">
        <form onSubmit={handleCreate} className="space-y-3 text-xs">
          <Input required label="Schedule Name" value={form.name} onChange={(e) => setForm((p) => ({ ...p, name: e.target.value }))} placeholder="e.g. Monday CFO P&L" />
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Template</label>
              <select value={form.template_code} onChange={(e) => setForm((p) => ({ ...p, template_code: e.target.value }))} className="w-full rounded-xl border border-slate-200 px-3 py-2">
                <option value="EXECUTIVE_BUSINESS">Executive Business</option>
                <option value="MONTHLY_FLEET_PERFORMANCE">Monthly Fleet Performance</option>
                <option value="VEHICLE_PROFITABILITY">Vehicle Profitability</option>
                <option value="DRIVER_PERFORMANCE">Driver Performance</option>
                <option value="EXPENSE_LEDGER">Expense Ledger</option>
                <option value="PAYMENT_SETTLEMENT">Payment Settlement</option>
                <option value="MONTHLY_PNL">Monthly Profit &amp; Loss</option>
                <option value="DOCUMENT_COMPLIANCE">Document Compliance</option>
              </select>
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Frequency</label>
              <select value={form.frequency} onChange={(e) => setForm((p) => ({ ...p, frequency: e.target.value }))} className="w-full rounded-xl border border-slate-200 px-3 py-2">
                <option value="DAILY">Daily</option>
                <option value="WEEKLY">Weekly</option>
                <option value="MONTHLY">Monthly</option>
              </select>
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Format</label>
              <select value={form.file_format} onChange={(e) => setForm((p) => ({ ...p, file_format: e.target.value }))} className="w-full rounded-xl border border-slate-200 px-3 py-2">
                <option value="PDF">PDF</option>
                <option value="XLSX">Excel (XLSX)</option>
                <option value="CSV">CSV</option>
              </select>
            </div>
            <Input label="Run Hour (0-23)" type="number" min={0} max={23} value={form.run_hour} onChange={(e) => setForm((p) => ({ ...p, run_hour: e.target.value }))} />
          </div>
          <Input label="Recipient Emails (comma-separated)" value={form.recipientsText} onChange={(e) => setForm((p) => ({ ...p, recipientsText: e.target.value }))} placeholder="finance@company.com, ops@company.com" />
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setModalOpen(false)}>Cancel</Button>
            <Button type="submit" className="bg-[#0F9D58] hover:bg-[#087540] text-white">Save Schedule</Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
