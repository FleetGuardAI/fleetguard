import React from 'react';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, it, expect, vi, beforeEach } from 'vitest';

import { AuthProvider } from '@/context/AuthContext';
import Reports from '@/pages/reports/Reports';
import * as authApi from '@/api/authApi';
import analyticsApi from '@/api/analyticsApi';

if (!globalThis.ResizeObserver) {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
}

const mockSuccess = vi.fn();
const mockError = vi.fn();
vi.mock('@/components/ui/Toast', () => ({
  useToast: () => ({ success: mockSuccess, error: mockError, info: vi.fn(), warning: vi.fn() }),
}));

vi.mock('@/api/analyticsApi', () => ({
  default: {
    getOverview: vi.fn(),
    getFinancial: vi.fn(),
    getFleetVehicles: vi.fn(),
    getDrivers: vi.fn(),
    getFuel: vi.fn(),
    getRoutes: vi.fn(),
    getMaintenance: vi.fn(),
    getCompliance: vi.fn(),
    downloadInstantExport: vi.fn(),
    listTemplates: vi.fn(),
    previewReport: vi.fn(),
    generateReport: vi.fn(),
    listSavedConfigs: vi.fn(),
    saveConfig: vi.fn(),
    deleteSavedConfig: vi.fn(),
    listArchivedReports: vi.fn(),
    getArchivedReportDetail: vi.fn(),
    downloadArchivedReport: vi.fn(),
    regenerateArchivedReport: vi.fn(),
    deleteArchivedReport: vi.fn(),
    listSchedules: vi.fn(),
    createSchedule: vi.fn(),
    updateSchedule: vi.fn(),
    runScheduleNow: vi.fn(),
    deleteSchedule: vi.fn(),
  },
}));

const SAMPLE_18_KPIS = [
  { code: 'total_fleet_size', label: 'Total Fleet Size', value: 12, previous_value: 10, delta_pct: 20.0, trend: 'UP', unit: '', format: 'integer', available: true, period_label: 'Last 30 Days', formula: 'Count of vehicles', drilldown_route: '/dashboard/vehicles' },
  { code: 'active_vehicles', label: 'Active Vehicles', value: 10, previous_value: 9, delta_pct: 11.1, trend: 'UP', unit: '', format: 'integer', available: true, period_label: 'Last 30 Days', formula: 'ACTIVE vehicles', drilldown_route: '/dashboard/vehicles' },
  { code: 'vehicles_under_maintenance', label: 'Under Maintenance', value: 2, previous_value: 1, delta_pct: 100.0, trend: 'UP', unit: '', format: 'integer', available: true, period_label: 'Last 30 Days', formula: 'MAINTENANCE vehicles', drilldown_route: '/dashboard/maintenance' },
  { code: 'total_trips', label: 'Total Trips', value: 40, previous_value: 30, delta_pct: 33.3, trend: 'UP', unit: '', format: 'integer', available: true, period_label: 'Last 30 Days', formula: 'All trips', drilldown_route: '/dashboard/trips' },
  { code: 'completed_trips', label: 'Completed Trips', value: 35, previous_value: 28, delta_pct: 25.0, trend: 'UP', unit: '', format: 'integer', available: true, period_label: 'Last 30 Days', formula: 'Completed', drilldown_route: '/dashboard/trips' },
  { code: 'ongoing_trips', label: 'Ongoing Trips', value: 3, previous_value: 2, delta_pct: 50.0, trend: 'UP', unit: '', format: 'integer', available: true, period_label: 'Last 30 Days', formula: 'Ongoing', drilldown_route: '/dashboard/trips' },
  { code: 'cancelled_trips', label: 'Cancelled Trips', value: 2, previous_value: 1, delta_pct: 100.0, trend: 'UP', unit: '', format: 'integer', available: true, period_label: 'Last 30 Days', formula: 'Cancelled', drilldown_route: '/dashboard/trips' },
  { code: 'total_revenue', label: 'Total Revenue', value: 250000, previous_value: 200000, delta_pct: 25.0, trend: 'UP', unit: 'INR', format: 'currency', available: true, period_label: 'Last 30 Days', formula: 'Sum completed revenue', drilldown_route: '/dashboard/trips' },
  { code: 'total_expenditure', label: 'Total Expenditure', value: 110000, previous_value: 100000, delta_pct: 10.0, trend: 'UP', unit: 'INR', format: 'currency', available: true, period_label: 'Last 30 Days', formula: 'Deduplicated expenses', drilldown_route: '/dashboard/expenses' },
  { code: 'net_operating_profit', label: 'Net Operating Profit', value: 140000, previous_value: 100000, delta_pct: 40.0, trend: 'UP', unit: 'INR', format: 'currency', available: true, period_label: 'Last 30 Days', formula: 'Revenue - Expenses', drilldown_route: '/dashboard/payments' },
  { code: 'profit_margin', label: 'Profit Margin', value: 56.0, previous_value: 50.0, delta_pct: 12.0, trend: 'UP', unit: '%', format: 'percent', available: true, period_label: 'Last 30 Days', formula: 'Net / Rev', drilldown_route: '/dashboard/reports?tab=financial' },
  { code: 'avg_cost_per_km', label: 'Avg Cost / Km', value: 22.5, previous_value: 25.0, delta_pct: -10.0, trend: 'DOWN', unit: 'INR/km', format: 'currency', available: true, period_label: 'Last 30 Days', formula: 'Exp / Km', drilldown_route: '/dashboard/reports?tab=financial' },
  { code: 'avg_revenue_per_km', label: 'Avg Revenue / Km', value: 50.0, previous_value: 48.0, delta_pct: 4.2, trend: 'UP', unit: 'INR/km', format: 'currency', available: true, period_label: 'Last 30 Days', formula: 'Rev / Km', drilldown_route: '/dashboard/reports?tab=routes' },
  { code: 'fleet_utilization', label: 'Fleet Utilization', value: 68.5, previous_value: 60.0, delta_pct: 14.2, trend: 'UP', unit: '%', format: 'percent', available: true, period_label: 'Last 30 Days', formula: 'Active hrs / Avail hrs', drilldown_route: '/dashboard/reports?tab=fleet' },
  { code: 'on_time_delivery_rate', label: 'On-Time Delivery Rate', value: null, previous_value: null, delta_pct: null, trend: 'UNAVAILABLE', unit: '%', format: 'percent', available: false, unavailable_reason: 'No completed trips have both planned & actual end timestamps', period_label: 'Last 30 Days', formula: 'On-time / Eligible', drilldown_route: '/dashboard/reports?tab=routes' },
  { code: 'fuel_efficiency', label: 'Fuel Efficiency', value: 4.85, previous_value: 4.5, delta_pct: 7.8, trend: 'UP', unit: 'km/L', format: 'number', available: true, period_label: 'Last 30 Days', formula: 'Distance / Fuel', drilldown_route: '/dashboard/fuel' },
  { code: 'outstanding_payments', label: 'Outstanding Payments', value: 18500, previous_value: 20000, delta_pct: -7.5, trend: 'DOWN', unit: 'INR', format: 'currency', available: true, period_label: 'Last 30 Days', formula: 'Pending payouts', drilldown_route: '/dashboard/payments' },
  { code: 'pending_expense_approvals', label: 'Pending Expense Approvals', value: 4, previous_value: 6, delta_pct: -33.3, trend: 'DOWN', unit: '', format: 'integer', available: true, period_label: 'Last 30 Days', formula: 'Pending count', drilldown_route: '/dashboard/expenses' },
];

const SAMPLE_OVERVIEW = {
  period: '30d',
  period_label: 'Last 30 Days',
  grouping: 'day',
  utilization_definition: 'Active vehicle-days / total available vehicle-days * 100.',
  filter_options: {
    vehicles: [{ id: 101, registration_number: 'MH12AB9999', make: 'Tata', model: 'Prima', status: 'ACTIVE' }],
    drivers: [{ id: 201, name: 'Arjun Driver', phone_number: '+919999999999', status: 'ACTIVE' }],
    customers: ['Reliance Retail'],
    routes: ['Pune -> Mumbai'],
  },
  kpis: SAMPLE_18_KPIS,
  cashflow_summary: {
    money_received: 210000,
    payments_made: 95000,
    net_cashflow: 115000,
    outstanding_liabilities: 18500,
  },
  diagnostics: {
    idle_vehicles_count: 1,
    idle_vehicle_regs: ['MH12AB0001'],
    cancelled_trips_count: 2,
    expired_documents_count: 2,
    missing_documents_count: 1,
    unreconciled_payments_count: 1,
    unreconciled_payments_amount: 5500,
    pending_approvals_count: 4,
    unallocated_overhead: 0,
    telemetry_coverage_pct: 50,
    gps_vs_trip_gap_pct: 20,
  },
  trends: [
    {
      period: '2026-11',
      revenue: 250000,
      expenditure: 110000,
      profit: 140000,
      completed_trips: 35,
      cancelled_trips: 2,
      total_trips: 40,
      utilization_pct: 68.5,
      fuel_mileage_kmpl: 4.85,
      cash_in: 210000,
      cash_out: 95000,
    },
  ],
  compliance_summary: {
    total_documents: 15,
    valid_documents: 12,
    expired_documents: 2,
    expiring_in_7_days: 1,
    expiring_in_30_days: 3,
    missing_documents: 1,
    pending_verification: 2,
    vehicle_compliance_pct: 80.0,
    driver_compliance_pct: 90.0,
  },
};

function setupDefaultMocks(permissions = [
  'reports.view',
  'reports.generate',
  'reports.export',
  'reports.schedule',
  'reports.manage',
  'payments.view',
  'expenses.view',
]) {
  vi.spyOn(authApi, 'getCurrentUser').mockResolvedValue({
    id: 7,
    name: 'Vikram Owner',
    role: 'COMPANY_ADMIN',
    user_type: 'OWNER',
    permissions,
  });

  analyticsApi.getOverview.mockResolvedValue(SAMPLE_OVERVIEW);
  analyticsApi.getFinancial.mockResolvedValue({
    period_label: 'Last 30 Days',
    revenue_analytics: {
      total_revenue: 250000,
      revenue_per_km: 50,
      by_customer: [{ customer: 'Reliance Retail', trips: 14, revenue: 180000 }],
    },
    expense_analytics: {
      total_expenditure: 110000,
      unallocated_overhead: 5000,
      expense_per_km: 22.5,
      by_group: [{ category: 'Fuel', amount: 75000 }],
      approval_status: [{ status: 'APPROVED', count: 12, amount: 110000 }],
    },
    profitability_analytics: {
      net_operating_profit: 140000,
      unallocated_overhead: 5000,
      unallocated_route_expenses: 5000,
      profit_margin_pct: 56.0,
      monthly_profitability: [{ period: '2026-11', revenue: 250000, expenses: 110000, profit: 140000 }],
      loss_making_trips: [
        { trip_id: 90, trip_code: 'TRP-LOSS-1', route: 'Pune -> Goa', vehicle: 'MH12AB9999', revenue: 12000, expense: 15500, profit: -3500 },
      ],
    },
    cashflow_analytics: {
      money_received: 210000,
      payments_made: 95000,
      net_cashflow: 115000,
      outstanding_liabilities: 18500,
      driver_advances_outstanding: 5000,
      by_method: [{ method: 'NEFT', amount: 210000 }],
      reconciliation: [
        { status: 'MATCHED', count: 5, amount: 210000 },
        { status: 'UNRECONCILED', count: 1, amount: 5500 },
      ],
      trends: [{ period: '2026-11', received: 210000, paid: 95000 }],
    },
  });

  analyticsApi.getFleetVehicles.mockResolvedValue({
    period_label: 'Last 30 Days',
    fleet_size: 1,
    vehicles: [
      {
        vehicle_id: 101,
        registration_number: 'MH12AB9999',
        make: 'Tata',
        model: 'Prima',
        status: 'ACTIVE',
        utilization_pct: 72.4,
        availability_pct: 94.0,
        total_distance_km: 4200,
        monthly_distance: [{ month: '2026-11', distance_km: 4200 }],
        completed_trips: 18,
        idle_hours: 12.5,
        avg_mileage_kmpl: 4.85,
        fuel_cost_per_km: 18.2,
        maintenance_cost: 14000,
        breakdown_frequency: 1,
        downtime_hours: 8.5,
        revenue: 190000,
        total_expense: 80000,
        profit: 110000,
        compliance_status: 'ACTIVE',
      },
    ],
  });

  analyticsApi.getDrivers.mockResolvedValue({
    period_label: 'Last 30 Days',
    telemetry_available: false,
    scoring_weights: { otd: 0.35, completion: 0.25, fuel: 0.2, safety: 0.2 },
    drivers: [
      {
        driver_id: 201,
        name: 'Arjun Driver',
        status: 'ranked',
        total_trips: 16,
        completed_trips: 15,
        completion_rate_pct: 93.8,
        on_time_delivery_pct: 91.2,
        distance_km: 3800,
        fuel_efficiency_kmpl: 4.9,
        overspeeding_events: null,
        compliance_status: 'COMPLIANT',
        score_available: true,
        performance_score: 92.4,
      },
      {
        driver_id: 202,
        name: 'Rookie Driver',
        status: 'unranked',
        total_trips: 1,
        completed_trips: 0,
        completion_rate_pct: null,
        on_time_delivery_pct: null,
        distance_km: 0,
        fuel_efficiency_kmpl: null,
        overspeeding_events: null,
        compliance_status: 'PENDING',
        score_available: false,
        performance_score: null,
      },
    ],
  });

  analyticsApi.getFuel.mockResolvedValue({
    period_label: 'Last 30 Days',
    summary: {
      total_purchased_liters: 850,
      total_fuel_cost: 76500,
      avg_mileage_kmpl: 4.94,
      fuel_anomaly_count: 1,
      fuel_discrepancy_count: 1,
      total_variance_liters: 18.5,
      estimated_financial_exposure: 1665,
      gps_available: true,
      gps_distance_km: 4150,
      trip_distance_km: 4200,
      telemetry_coverage_pct: 100.0,
      gps_data_quality: 'HIGH',
    },
    trends: [{ period: '2026-11', liters: 850, cost: 76500 }],
    by_vehicle: [
      {
        vehicle_id: 101,
        registration_number: 'MH12AB9999',
        purchased_liters: 850,
        fuel_cost: 76500,
        trip_distance_km: 4200,
        gps_distance_km: 4150,
        actual_mileage_kmpl: 4.94,
        gps_derived_mileage_kmpl: 4.88,
      },
    ],
    anomalies: [],
  });

  analyticsApi.getRoutes.mockResolvedValue({
    period_label: 'Last 30 Days',
    summary: { total_routes: 1, total_trips: 15, completed_trips: 14 },
    routes: [
      {
        route: 'Pune -> Mumbai',
        total_trips: 15,
        completed_trips: 14,
        on_time_rate_pct: 92.0,
        avg_distance_km: 165,
        deviations: 0,
        profit: 92000,
        has_coordinates: true,
      },
    ],
    most_profitable_routes: [{ route: 'Pune -> Mumbai', revenue: 150000, profit: 92000 }],
    least_profitable_routes: [],
  });

  analyticsApi.getMaintenance.mockResolvedValue({
    period_label: 'Last 30 Days',
    summary: {
      total_maintenance_cost: 14000,
      parts_expenditure: 9000,
      labour_expenditure: 5000,
      unscheduled_breakdown_count: 1,
      total_downtime_hours: 8.5,
      overdue_maintenance_count: 1,
      upcoming_maintenance_count: 2,
      low_stock_parts_count: 1,
    },
    trends: [{ period: '2026-11', scheduled: 10000, breakdown: 4000, total: 14000 }],
    overdue_schedules: [{ id: 1, vehicle_reg: 'MH12AB9999', title: 'Brake Overhaul', due_date: '2026-11-28' }],
    low_stock_parts: [{ id: 2, name: 'Oil Filter', sku: 'OF-101', quantity: 2, min_stock_level: 5 }],
  });

  analyticsApi.getCompliance.mockResolvedValue({
    summary: { ...SAMPLE_OVERVIEW.compliance_summary, vehicle_compliance_pct: 0.0, driver_compliance_pct: 100.0 },
    vehicle_compliance: [{ vehicle_id: 101, registration_number: 'MH12AB9999', expired_count: 1, missing_count: 2, status: 'EXPIRED' }],
    driver_compliance: [{ driver_id: 201, name: 'Arjun Driver', verification_status: 'APPROVED', license_valid_until: '2027-05-01', status: 'COMPLIANT' }],
  });

  analyticsApi.listTemplates.mockResolvedValue({
    templates: [
      { code: 'EXECUTIVE_BUSINESS', name: 'Executive Business Review', category: 'EXECUTIVE', description: 'KPIs & P&L', available_metrics: ['revenue', 'profit'] },
      { code: 'FUEL_EFFICIENCY', name: 'Fuel Efficiency & Telemetry', category: 'FUEL', description: 'Mileage & variance', available_metrics: ['liters'] },
    ],
  });
  analyticsApi.listSavedConfigs.mockResolvedValue({ configs: [] });
  analyticsApi.previewReport.mockResolvedValue({
    template: { code: 'EXECUTIVE_BUSINESS', name: 'Executive Business Review' },
    period_label: 'Last 30 Days',
    summary: [{ label: 'Total Revenue', value: 'INR 250,000.00' }],
    columns: [{ key: 'metric', label: 'Metric' }, { key: 'value', label: 'Value' }],
    rows: [{ metric: 'Total Revenue', value: '250000' }],
    row_count: 1,
  });
  analyticsApi.generateReport.mockResolvedValue({
    report: { id: 501, report_uid: 'RPT-501', report_name: 'Executive Business Review', file_format: 'PDF', file_name: 'exec_review.pdf', status: 'COMPLETED' },
  });
  analyticsApi.listArchivedReports.mockResolvedValue({
    reports: [
      {
        id: 501,
        report_uid: 'RPT-501',
        report_name: 'Monthly Executive Audit',
        category: 'EXECUTIVE',
        file_format: 'PDF',
        file_name: 'monthly_exec.pdf',
        row_count: 12,
        status: 'COMPLETED',
        period_label: 'Last 30 Days',
        file_size_bytes: 24576,
        generated_by_name: 'Vikram Owner',
        created_at: '2026-12-03T10:00:00Z',
      },
    ],
  });
  analyticsApi.listSchedules.mockResolvedValue({
    schedules: [
      {
        id: 77,
        name: 'Weekly Executive PDF',
        template_code: 'EXECUTIVE_BUSINESS',
        frequency: 'WEEKLY',
        run_hour: 8,
        file_format: 'PDF',
        timezone_name: 'Asia/Kolkata',
        is_active: true,
        recipients: ['ops@fleet.test'],
        last_run_status: 'SUCCESS',
      },
    ],
    delivery_logs: [
      { id: 1, schedule_id: 77, run_window_key: '2026-12-03', status: 'SUCCESS', recipient_count: 1, executed_at: '2026-12-03T08:00:00Z' },
    ],
  });
  analyticsApi.downloadInstantExport.mockResolvedValue({
    blob: new Blob(['%PDF-1.4 mock'], { type: 'application/pdf' }),
    filename: 'vahan_executive_report.pdf',
  });
}

describe('Enterprise Reports & Analytics Workspace', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('fleetguard_token', 'fake-jwt-token');
    global.URL.createObjectURL = vi.fn(() => 'blob:mock-report-url');
    global.URL.revokeObjectURL = vi.fn();
  });

  it('renders 6 hero executive KPIs, diagnostic strip, actionable empty states, and real date/vehicle filters', async () => {
    setupDefaultMocks();

    render(
      <MemoryRouter>
        <AuthProvider>
          <Reports />
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Fleet Intelligence & Analytics')).toBeInTheDocument();
      expect(screen.getByText('Total Revenue')).toBeInTheDocument();
      expect(screen.getByText('Operating Cost')).toBeInTheDocument();
      expect(screen.getByText('Net Profit & Margin')).toBeInTheDocument();
      expect(screen.getByText('Rev/km vs Cost/km')).toBeInTheDocument();
      expect(screen.getByText('Fleet Utilization')).toBeInTheDocument();
      expect(screen.getByText('Net Cash Flow')).toBeInTheDocument();
      expect(screen.getByText('Needs Attention')).toBeInTheDocument();
      expect(screen.getByText('On-Time Delivery Rate')).toBeInTheDocument();
    });

    // Zero fake legacy placeholders
    expect(screen.queryByText(/unsupported/i)).not.toBeInTheDocument();
    expect(screen.queryByText('98.4%')).not.toBeInTheDocument();

    // Unavailable KPI actionable empty state & CTA
    expect(screen.getByText('Unavailable')).toBeInTheDocument();
    expect(screen.getByText('No completed trips have both planned & actual end timestamps')).toBeInTheDocument();
    expect(screen.getByText('Configure Trip ETAs')).toBeInTheDocument();

    // Custom date inputs are hidden until Date Window === 'custom'
    expect(screen.queryByLabelText('From Date')).not.toBeInTheDocument();

    // Change vehicle filter -> dispatches real vehicle_id query param
    fireEvent.change(screen.getByLabelText('Vehicle Filter'), { target: { value: '101' } });
    // Switch to custom date window -> reveals From Date and applies start_date
    fireEvent.change(screen.getByLabelText('Date Window'), { target: { value: 'custom' } });
    fireEvent.change(screen.getByLabelText('From Date'), { target: { value: '2026-11-01' } });

    await waitFor(() => {
      const lastCall = analyticsApi.getOverview.mock.calls.at(-1)?.[0];
      expect(lastCall.vehicle_id).toBe(101);
      expect(lastCall.period).toBe('custom');
      expect(lastCall.start_date).toBe('2026-11-01');
    });

    // Instant PDF export download via Export dropdown menu
    fireEvent.click(screen.getByRole('button', { name: /Export/i }));
    fireEvent.click(screen.getByRole('menuitem', { name: /Export PDF/i }));
    await waitFor(() => {
      expect(analyticsApi.downloadInstantExport).toHaveBeenCalledWith('PDF', expect.objectContaining({ vehicle_id: 101 }));
    });
  });

  it('handles domain tabs, single-vehicle drilldown, unranked driver, Reports Hub & RBAC', async () => {
    setupDefaultMocks();

    render(
      <MemoryRouter>
        <AuthProvider>
          <Reports />
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Financial Intelligence')).toBeInTheDocument();
    });

    // Switch to Financial tab -> verifies loss-making trips table & UNRECONCILED amber badge
    fireEvent.click(screen.getByText('Financial Intelligence'));
    await waitFor(() => {
      expect(screen.getByText('Loss-Making Trips Watchlist')).toBeInTheDocument();
      expect(screen.getByText('TRP-LOSS-1')).toBeInTheDocument();
      const unreconciledBadge = screen.getByText(/UNRECONCILED:/);
      expect(unreconciledBadge.className).toContain('bg-amber-50');
    });

    // Switch to Fleet & Drivers -> verifies unavailable telematics notice, unranked driver, & Vehicle drilldown modal
    fireEvent.click(screen.getByText('Fleet & Drivers'));
    await waitFor(() => {
      expect(screen.getByText(/Telematics Unavailable/i)).toBeInTheDocument();
      expect(screen.getAllByText('Arjun Driver').length).toBeGreaterThanOrEqual(2);
      expect(screen.getByText('92.4')).toBeInTheDocument();
      expect(screen.getByText('Insufficient data')).toBeInTheDocument();
    });

    // Open single-vehicle drilldown
    fireEvent.click(screen.getByText('MH12AB9999'));
    await waitFor(() => {
      expect(screen.getByText('Vehicle Intelligence: MH12AB9999')).toBeInTheDocument();
    });

    // Close modal via Esc
    fireEvent.keyDown(document, { key: 'Escape' });

    // Switch to Fuel, Routes & GPS tab
    fireEvent.click(screen.getByText('Fuel, Routes & GPS'));
    await waitFor(() => {
      expect(screen.getByText('Fuel Consumption vs GPS Odometer Reconciliation')).toBeInTheDocument();
      expect(screen.getByText('Pune -> Mumbai')).toBeInTheDocument();
    });

    // Switch to Maintenance & Compliance tab -> verify dynamic compliance badge colors, Upload / Fix CTA & missing docs alert
    fireEvent.click(screen.getByText('Maintenance & Compliance'));
    await waitFor(() => {
      expect(screen.getByText('Vehicle Document Compliance')).toBeInTheDocument();
      expect(screen.getByText(/Brake Overhaul/)).toBeInTheDocument();
      expect(screen.getByText('0% Compliant')).toHaveClass('bg-red-100');
      expect(screen.getByText('100% Compliant')).toHaveClass('bg-emerald-100');
      expect(screen.getByText('Upload / Fix')).toBeInTheDocument();
      expect(screen.getByText(/missing mandatory compliance doc/i)).toBeInTheDocument();
    });

    // Open Reports Hub -> Report Builder -> verify template selector, renamed Export buttons & no duplicate grouping dropdown
    fireEvent.click(screen.getByRole('button', { name: /Reports Hub/i }));
    fireEvent.click(screen.getByRole('menuitem', { name: /Report Builder/i }));
    await waitFor(() => {
      expect(screen.getByLabelText('Report Template Selector')).toBeInTheDocument();
      expect(screen.getByText('Export CSV')).toBeInTheDocument();
      expect(screen.getByText('Export Excel')).toBeInTheDocument();
    });
    expect(screen.queryByLabelText('Grouping')).not.toBeInTheDocument();
    fireEvent.click(screen.getByText('Preview Report'));
    await waitFor(() => {
      expect(analyticsApi.previewReport).toHaveBeenCalled();
    });
    fireEvent.click(screen.getByText('Generate PDF'));
    await waitFor(() => {
      expect(analyticsApi.generateReport).toHaveBeenCalled();
    });

    // Open Reports Hub -> Historical Archive & verify Global Analytics Filters are hidden
    fireEvent.click(screen.getByRole('button', { name: /Reports Hub/i }));
    fireEvent.click(screen.getByRole('menuitem', { name: /Historical Archive/i }));
    await waitFor(() => {
      expect(screen.getByText('Monthly Executive Audit')).toBeInTheDocument();
    });
    expect(screen.queryByText('Global Analytics Filters')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Reports Hub/i }));
    fireEvent.click(screen.getByRole('menuitem', { name: /Scheduled Reports/i }));
    await waitFor(() => {
      expect(screen.getByText('Weekly Executive PDF')).toBeInTheDocument();
    });
    expect(screen.queryByText('Global Analytics Filters')).not.toBeInTheDocument();
  });

  it('enforces UI RBAC controls and supports isolated section retry on API error', async () => {
    setupDefaultMocks(['reports.view']); // No export, generate, schedule, or financial permissions
    analyticsApi.getOverview.mockRejectedValueOnce(new Error('Analytics Gateway Timeout'));

    render(
      <MemoryRouter>
        <AuthProvider>
          <Reports />
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Failed to load Executive Overview')).toBeInTheDocument();
    });

    // Retry recovers cleanly
    fireEvent.click(screen.getByText('Retry Section'));
    await waitFor(() => {
      expect(screen.getByText('Total Revenue')).toBeInTheDocument();
    });

    // RBAC: Export and Schedule buttons hidden for view-only role
    expect(screen.queryByRole('button', { name: /Export/i })).not.toBeInTheDocument();
    expect(screen.queryByText('Schedule Report')).not.toBeInTheDocument();

    // Financial tab shows explicit RBAC restriction
    fireEvent.click(screen.getByText('Financial Intelligence'));
    await waitFor(() => {
      expect(screen.getByText('Financial Intelligence Restricted')).toBeInTheDocument();
    });
  });

  it('shows Build First Report CTA in empty Historical Archive and jumps to Report Builder', async () => {
    setupDefaultMocks();
    analyticsApi.listArchivedReports.mockResolvedValueOnce({ reports: [] });

    render(
      <MemoryRouter initialEntries={['/dashboard/reports?tab=archive']}>
        <AuthProvider>
          <Reports />
        </AuthProvider>
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('Build First Report')).toBeInTheDocument();
    });
    expect(screen.queryByText('Global Analytics Filters')).not.toBeInTheDocument();

    fireEvent.click(screen.getByText('Build First Report'));
    await waitFor(() => {
      expect(screen.getByLabelText('Report Template Selector')).toBeInTheDocument();
    });
  });
});
