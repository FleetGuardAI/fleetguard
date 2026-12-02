import { describe, it, expect, vi, beforeEach } from 'vitest';
import { normalizeMaintenance, scheduleMaintenance, completeMaintenance } from '@/api/maintenanceApi';
import { getExpenses } from '@/api/expenseApi';
import api from '@/api/client';

describe('Maintenance & Expense API integration', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('normalizes backend maintenance record with cost breakdown and joins', () => {
    const raw = {
      id: 42,
      business_id: 'MNT-42A',
      status: 'COMPLETED',
      category: 'PREVENTIVE',
      service_type: 'OIL_AND_FILTER_CHANGE',
      vehicle_id: 7,
      vehicle_plate: 'MH12AB9900',
      parts_cost: 3000,
      labour_cost: 1200,
      other_cost: 200,
      cost: 4400,
      tasks: [{ id: 1, task_type: 'OIL_CHANGE', description: 'Refill 15W40', status: 'COMPLETED' }],
      parts: [],
      labour: [],
      documents: [],
    };
    const norm = normalizeMaintenance(raw);
    expect(norm.truck_plate).toBe('MH12AB9900');
    expect(norm.status).toBe('COMPLETED');
    expect(norm.parts_cost).toBe(3000);
    expect(norm.cost).toBe(4400);
  });

  it('posts scheduleMaintenance directly to /v1/maintenance instead of disconnected events endpoint', async () => {
    const spy = vi.spyOn(api.maintenance, 'create').mockResolvedValue({
      id: 99,
      business_id: 'MNT-NEW',
      status: 'SCHEDULED',
      category: 'PREVENTIVE',
      service_type: 'BRAKE_SERVICE',
      vehicle_id: 1,
      cost: 1500,
    });

    const res = await scheduleMaintenance({
      vehicle_id: 1,
      service_type: 'BRAKE_SERVICE',
      category: 'CORRECTIVE',
      priority: 'HIGH',
      workshop: 'Tata Hub',
      description: 'Front brake pads',
      other_cost: 1500,
    });
    expect(spy).toHaveBeenCalledTimes(1);
    expect(res.business_id).toBe('MNT-NEW');
  });

  it('calls complete endpoint cleanly', async () => {
    const spy = vi.spyOn(api.maintenance, 'complete').mockResolvedValue({
      id: 99,
      business_id: 'MNT-NEW',
      status: 'COMPLETED',
      cost: 1500,
    });
    const res = await completeMaintenance(99, { odometer: 55000 });
    expect(spy).toHaveBeenCalledWith(99, { odometer: 55000 });
    expect(res.status).toBe('COMPLETED');
  });

  it('maps expense search parameter to ?search= cleanly', async () => {
    const spy = vi.spyOn(api.expenses, 'list').mockResolvedValue([]);
    await getExpenses({ search: 'IOCL', status: 'PENDING', category: 'FUEL' });
    expect(spy).toHaveBeenCalledWith(
      expect.objectContaining({
        search: 'IOCL',
        status: 'PENDING',
        category: 'FUEL',
      })
    );
  });
});
