import React, { useState } from 'react';
import { X, CheckCircle, ShieldAlert, AlertTriangle } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { resolveTheftAlert, acknowledgeTheftAlert } from '@/api/fuelApi';
import { useToast } from '@/components/ui/Toast';

export default function ResolveAlertModal({ isOpen, onClose, alert, onAlertUpdated }) {
  const { success, error } = useToast();
  const [submitting, setSubmitting] = useState(false);
  const [notes, setNotes] = useState('');
  const [actionType, setActionType] = useState('RESOLVE'); // RESOLVE, ACKNOWLEDGE

  if (!isOpen || !alert) return null;

  const handleSubmit = async (e) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      if (actionType === 'ACKNOWLEDGE') {
        await acknowledgeTheftAlert(alert.id);
        success('Alert Acknowledged', 'Alert marked as under investigation.');
      } else {
        await resolveTheftAlert(alert.id, notes || 'Verified and resolved by manager');
        success('Alert Resolved', 'Theft alert successfully cleared with audit notes.');
      }
      if (onAlertUpdated) onAlertUpdated();
      onClose();
    } catch (err) {
      error('Update Error', err.message || 'Failed to update alert status.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50 backdrop-blur-sm animate-fade-in">
      <div className="bg-surface border border-border rounded-2xl w-full max-w-md overflow-hidden shadow-2xl flex flex-col">
        {/* Header */}
        <div className="flex items-center justify-between p-5 border-b border-border bg-rose-500/5">
          <div className="flex items-center gap-2.5">
            <div className="h-9 w-9 rounded-xl bg-rose-500/10 text-rose-600 flex items-center justify-center font-bold">
              <ShieldAlert className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-content">Fuel Theft Alert Review</h2>
              <p className="text-xs text-content-secondary">Vehicle: {alert.truck_plate || `Truck #${alert.truck_id}`}</p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 text-content-secondary hover:text-content rounded-lg hover:bg-surface-secondary"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Body */}
        <form onSubmit={handleSubmit} className="p-5 space-y-4">
          <div className="p-3 bg-rose-50 border border-rose-100 rounded-xl space-y-1 text-xs text-rose-900">
            <div className="flex justify-between font-semibold">
              <span>Drop Volume:</span>
              <span className="text-rose-700 font-bold">-{alert.fuel_drop_liters} Liters</span>
            </div>
            <div className="flex justify-between text-content-secondary">
              <span>Timestamp:</span>
              <span>{alert.timestamp ? new Date(alert.timestamp).toLocaleString('en-IN') : 'N/A'}</span>
            </div>
            <div className="flex justify-between text-content-secondary">
              <span>Est. Financial Exposure:</span>
              <span className="font-semibold text-rose-800">₹{(alert.fuel_drop_liters * 95.5).toLocaleString('en-IN')}</span>
            </div>
          </div>

          <div className="space-y-2">
            <label className="text-xs font-medium text-content-secondary">Action</label>
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={() => setActionType('RESOLVE')}
                className={`py-2 px-3 text-xs font-semibold rounded-xl border transition-all ${
                  actionType === 'RESOLVE'
                    ? 'border-emerald-600 bg-emerald-50 text-emerald-800'
                    : 'border-border bg-surface text-content-secondary hover:border-border-secondary'
                }`}
              >
                Resolve & Clear
              </button>
              <button
                type="button"
                onClick={() => setActionType('ACKNOWLEDGE')}
                className={`py-2 px-3 text-xs font-semibold rounded-xl border transition-all ${
                  actionType === 'ACKNOWLEDGE'
                    ? 'border-amber-600 bg-amber-50 text-amber-800'
                    : 'border-border bg-surface text-content-secondary hover:border-border-secondary'
                }`}
              >
                Acknowledge
              </button>
            </div>
          </div>

          {actionType === 'RESOLVE' && (
            <div>
              <label className="text-xs font-medium text-content-secondary">Investigation & Resolution Notes</label>
              <textarea
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                placeholder="e.g. Verified with driver; valid auxiliary pump drainage or sensor glitch."
                rows={3}
                className="w-full p-2.5 border border-border bg-surface text-content text-xs rounded-xl focus:ring-2 focus:ring-emerald-500/20 focus:border-emerald-500 outline-none mt-1 resize-none"
              />
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <Button variant="ghost" onClick={onClose} type="button" disabled={submitting}>
              Cancel
            </Button>
            <Button variant="primary" type="submit" disabled={submitting}>
              {submitting ? 'Updating...' : actionType === 'RESOLVE' ? 'Confirm Resolution' : 'Save Acknowledgment'}
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}
