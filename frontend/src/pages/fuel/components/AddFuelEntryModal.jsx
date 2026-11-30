import React, { useState } from 'react';
import { X, Fuel, CheckCircle, Calculator, Upload } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { createFuelEntry } from '@/api/fuelApi';
import { useToast } from '@/components/ui/Toast';

export default function AddFuelEntryModal({ isOpen, onClose, vehicles = [], onEntryCreated }) {
  const { success, error } = useToast();
  const [submitting, setSubmitting] = useState(false);

  const [vehicleId, setVehicleId] = useState(vehicles[0]?.id ? String(vehicles[0].id) : '');
  const [quantityLiters, setQuantityLiters] = useState('');
  const [pricePerLiter, setPricePerLiter] = useState('95.50');
  const [odometer, setOdometer] = useState('');
  const [station, setStation] = useState('');
  const [fuelType, setFuelType] = useState('DIESEL');
  const [receiptUrl, setReceiptUrl] = useState('');
  const [notes, setNotes] = useState('');

  if (!isOpen) return null;

  const totalCalculated = Math.round((Number(quantityLiters || 0) * Number(pricePerLiter || 0)) * 100) / 100;

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!vehicleId) {
      error('Validation', 'Please select a vehicle');
      return;
    }
    if (!quantityLiters || Number(quantityLiters) <= 0) {
      error('Validation', 'Liters purchased must be greater than 0');
      return;
    }
    if (!pricePerLiter || Number(pricePerLiter) <= 0) {
      error('Validation', 'Price per liter must be greater than 0');
      return;
    }
    if (!odometer || Number(odometer) < 0) {
      error('Validation', 'Please enter a valid odometer reading');
      return;
    }

    setSubmitting(true);
    try {
      await createFuelEntry({
        truck_id: vehicleId,
        fuel_type: fuelType,
        quantity_liters: Number(quantityLiters),
        price_per_liter: Number(pricePerLiter),
        odometer: Number(odometer),
        station: station || 'Depot Refuel',
        receipt_url: receiptUrl || null,
        description: notes || `Manual Refuel Entry (${fuelType})`,
      });

      success('Transaction Created', 'Fuel fill entry approved and ledger updated.');
      if (onEntryCreated) onEntryCreated();
      onClose();
    } catch (err) {
      error('Creation Error', err.message || 'Failed to record fuel fill.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50 backdrop-blur-sm animate-fade-in">
      <div className="bg-surface border border-border rounded-2xl w-full max-w-lg overflow-hidden shadow-2xl flex flex-col">
        {/* Header */}
        <div className="flex items-center justify-between p-5 border-b border-border bg-emerald-500/5">
          <div className="flex items-center gap-2.5">
            <div className="h-9 w-9 rounded-xl bg-emerald-600/10 text-emerald-600 flex items-center justify-center font-bold">
              <Fuel className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-content">Log Fuel Refill</h2>
              <p className="text-xs text-content-secondary">Record a manual fuel transaction with single financial truth</p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 text-content-secondary hover:text-content rounded-lg hover:bg-surface-secondary"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Form Body */}
        <form onSubmit={handleSubmit} className="p-5 space-y-4">
          <div>
            <label className="text-xs font-medium text-content-secondary">Vehicle</label>
            <select
              value={vehicleId}
              onChange={(e) => setVehicleId(e.target.value)}
              className="w-full h-10 px-3 border border-border bg-surface text-content text-sm rounded-xl focus:ring-2 focus:ring-emerald-500/20 focus:border-emerald-500 outline-none mt-1"
            >
              {vehicles.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.license_plate || v.registration_number || `Vehicle #${v.id}`} {v.make ? `(${v.make})` : ''}
                </option>
              ))}
            </select>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-xs font-medium text-content-secondary">Fuel Type</label>
              <select
                value={fuelType}
                onChange={(e) => setFuelType(e.target.value)}
                className="w-full h-10 px-3 border border-border bg-surface text-content text-sm rounded-xl focus:ring-2 focus:ring-emerald-500/20 focus:border-emerald-500 outline-none mt-1"
              >
                <option value="DIESEL">Diesel</option>
                <option value="PETROL">Petrol</option>
                <option value="CNG">CNG</option>
              </select>
            </div>
            <div>
              <label className="text-xs font-medium text-content-secondary">Odometer (km)</label>
              <input
                type="number"
                value={odometer}
                onChange={(e) => setOdometer(e.target.value)}
                placeholder="48,200"
                className="w-full h-10 px-3 border border-border bg-surface text-content text-sm rounded-xl focus:ring-2 focus:ring-emerald-500/20 focus:border-emerald-500 outline-none mt-1"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-xs font-medium text-content-secondary">Volume (Litres)</label>
              <input
                type="number"
                step="0.01"
                value={quantityLiters}
                onChange={(e) => setQuantityLiters(e.target.value)}
                placeholder="150"
                className="w-full h-10 px-3 border border-border bg-surface text-content text-sm rounded-xl focus:ring-2 focus:ring-emerald-500/20 focus:border-emerald-500 outline-none mt-1"
              />
            </div>
            <div>
              <label className="text-xs font-medium text-content-secondary">Price / Litre (₹)</label>
              <input
                type="number"
                step="0.01"
                value={pricePerLiter}
                onChange={(e) => setPricePerLiter(e.target.value)}
                placeholder="95.50"
                className="w-full h-10 px-3 border border-border bg-surface text-content text-sm rounded-xl focus:ring-2 focus:ring-emerald-500/20 focus:border-emerald-500 outline-none mt-1"
              />
            </div>
          </div>

          {/* Total Calculation Banner */}
          <div className="p-3 bg-emerald-50 border border-emerald-200/60 rounded-xl flex items-center justify-between text-xs">
            <span className="text-emerald-800 font-medium">Total Fuel Expenditure:</span>
            <span className="font-mono font-bold text-sm text-emerald-700">₹{totalCalculated.toLocaleString('en-IN')}</span>
          </div>

          <div>
            <label className="text-xs font-medium text-content-secondary">Station / Pump Location</label>
            <input
              type="text"
              value={station}
              onChange={(e) => setStation(e.target.value)}
              placeholder="e.g. Indian Oil NH-48 Express Pump"
              className="w-full h-10 px-3 border border-border bg-surface text-content text-sm rounded-xl focus:ring-2 focus:ring-emerald-500/20 focus:border-emerald-500 outline-none mt-1"
            />
          </div>

          <div>
            <label className="text-xs font-medium text-content-secondary">Receipt Image URL (Optional)</label>
            <input
              type="text"
              value={receiptUrl}
              onChange={(e) => setReceiptUrl(e.target.value)}
              placeholder="https://..."
              className="w-full h-10 px-3 border border-border bg-surface text-content text-sm rounded-xl focus:ring-2 focus:ring-emerald-500/20 focus:border-emerald-500 outline-none mt-1"
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <Button variant="ghost" onClick={onClose} type="button" disabled={submitting}>
              Cancel
            </Button>
            <Button variant="primary" type="submit" disabled={submitting}>
              {submitting ? 'Recording...' : 'Record Transaction'}
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}
