import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import Documents from '../Documents';

vi.mock('@/components/ui/Toast', () => ({
  useToast: () => ({
    success: vi.fn(),
    error: vi.fn(),
    warning: vi.fn(),
    info: vi.fn(),
  }),
}));

vi.mock('@/api/documentApi', () => ({
  getDocuments: vi.fn().mockResolvedValue([
    {
      id: 'doc-1',
      name: 'RJ14UF0089 - RC',
      category: 'RC',
      target_type: 'VEHICLE',
      target_id: '44',
      storage_path: 'https://example.com/rc.pdf',
      verification_status: 'APPROVED',
      expiry_date: '2028-12-31'
    },
    {
      id: 'doc-2',
      name: 'UP12AZ2390 - Insurance',
      category: 'Vehicle Insurance',
      target_type: 'VEHICLE',
      target_id: 'UP12AZ2390',
      storage_path: 'https://example.com/insurance.pdf',
      verification_status: 'PENDING',
      expiry_date: '2026-12-15'
    },
    {
      id: 'doc-3',
      name: 'Arnav Chauhan - License',
      category: 'Driving License',
      target_type: 'DRIVER',
      target_id: '75',
      storage_path: 'https://example.com/license.jpg',
      verification_status: 'APPROVED',
      expiry_date: '2030-05-20'
    },
    {
      id: 'doc-4',
      name: 'Joginder - Aadhaar Card',
      category: 'Aadhaar Card',
      target_type: 'DRIVER',
      target_id: 'Joginder',
      storage_path: 'https://example.com/aadhaar.jpg',
      verification_status: 'APPROVED',
      expiry_date: null
    },
    {
      id: 'doc-5',
      name: 'Company Trade License',
      category: 'Trade License',
      target_type: 'PERMIT_ENTITY',
      target_id: '0',
      storage_path: 'https://example.com/trade.pdf',
      verification_status: 'APPROVED',
      expiry_date: '2027-01-01'
    }
  ]),
  getDocumentCategories: vi.fn().mockResolvedValue({
    categories: [
      { key: 'rc', label: 'RC (Registration Certificate)', default_title: 'Registration Certificate (RC)' },
      { key: 'vehicle_insurance', label: 'Vehicle Insurance', default_title: 'Commercial Vehicle Insurance' }
    ]
  }),
  getPermitEntities: vi.fn().mockResolvedValue([
    { id: 0, name: 'Company General Permits', entity_type: 'Company', is_default: true, document_count: 1 },
    { id: 10, name: 'Jaipur Depot Hub', entity_type: 'Branch', registration_number: 'RJ-BR-01', document_count: 0 }
  ]),
  createPermitEntity: vi.fn().mockResolvedValue({ id: 11, name: 'Delhi Branch', entity_type: 'Branch' }),
  updatePermitEntity: vi.fn().mockResolvedValue({ id: 10, name: 'Jaipur Depot Hub Updated' }),
  deletePermitEntity: vi.fn().mockResolvedValue({ success: true }),
  verifyDocument: vi.fn().mockResolvedValue({ id: 'doc-2', verification_status: 'APPROVED' }),
  uploadDocument: vi.fn().mockResolvedValue({
    id: 'doc-99',
    name: 'New Uploaded Doc',
    category: 'RC',
    target_type: 'VEHICLE',
    target_id: '44',
    storage_path: 'https://example.com/new.pdf',
    verification_status: 'PENDING',
    expiry_date: '2027-06-30',
  }),
  deleteDocument: vi.fn().mockResolvedValue({ success: true }),
  updateDocumentMetadata: vi.fn().mockResolvedValue({ id: 'doc-1', expiry_date: '2029-01-01' }),
  getExpirySummary: vi.fn().mockResolvedValue({
    total: 5,
    valid: 3,
    expiring_soon: 1,
    expired: 0,
    non_expiring: 0,
    pending_verification: 1,
  }),
  getExpiryConfig: vi.fn().mockResolvedValue({
    company_id: 1,
    reminder_days: [30, 15, 7, 1, 0],
    auto_notify_driver: true,
    auto_notify_owner: true,
  }),
  updateExpiryConfig: vi.fn().mockResolvedValue({ reminder_days: [30, 15, 7] }),
  triggerExpirySweep: vi.fn().mockResolvedValue({ alerts_sent: 1 }),
}));

vi.mock('@/api/vehicleApi', () => ({
  getVehicles: vi.fn().mockResolvedValue([
    { id: 44, registration_number: 'RJ14UF0089', license_plate: 'RJ14UF0089', make: 'Tata', model: 'Prima 5530' },
    { id: 67, registration_number: 'UP12AZ2390', license_plate: 'UP12AZ2390', make: 'BharatBenz', model: '3528C' }
  ])
}));

vi.mock('@/api/driverApi', () => ({
  getDrivers: vi.fn().mockResolvedValue([
    { id: 75, name: 'Arnav Chauhan', phone: '+91 98765 00001', employee_id: 'DRV-001' },
    { id: 74, name: 'Joginder', phone: '+91 98765 00002', employee_id: 'DRV-002' }
  ])
}));

vi.mock('@/api/authApi', () => ({
  getStoredUser: vi.fn().mockReturnValue({
    id: 1,
    name: 'Fleet Manager Admin',
    role: 'company_admin'
  })
}));

describe('Documents Repository Component', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders repository header and tabs', async () => {
    render(<Documents />);

    await waitFor(() => {
      expect(screen.getByText('Documents Repository')).toBeInTheDocument();
      expect(screen.getByText('Vehicles')).toBeInTheDocument();
      expect(screen.getByText('Drivers')).toBeInTheDocument();
      expect(screen.getByText('Permits & Licenses')).toBeInTheDocument();
    });
  });

  it('displays vehicles with their attached documents count', async () => {
    render(<Documents />);

    await waitFor(() => {
      expect(screen.getByText('RJ14UF0089')).toBeInTheDocument();
      expect(screen.getByText('UP12AZ2390')).toBeInTheDocument();
      expect(screen.getAllByText('1 Document').length).toBeGreaterThan(0);
    });
  });

  it('switches to Drivers tab and displays drivers with their documents', async () => {
    render(<Documents />);

    await waitFor(() => {
      expect(screen.getByText('Vehicles')).toBeInTheDocument();
    });

    const driversTab = screen.getByText('Drivers');
    fireEvent.click(driversTab);

    await waitFor(() => {
      expect(screen.getByText('Arnav Chauhan')).toBeInTheDocument();
      expect(screen.getByText('Joginder')).toBeInTheDocument();
    });
  });

  it('switches to Permits & Licenses tab and displays corporate entities', async () => {
    render(<Documents />);

    await waitFor(() => {
      expect(screen.getByText('Permits & Licenses')).toBeInTheDocument();
    });

    const permitsTab = screen.getByText('Permits & Licenses');
    fireEvent.click(permitsTab);

    await waitFor(() => {
      expect(screen.getByText('Company General Permits')).toBeInTheDocument();
      expect(screen.getByText('Jaipur Depot Hub')).toBeInTheDocument();
      expect(screen.getByText('Add Entity')).toBeInTheDocument();
    });
  });
});
