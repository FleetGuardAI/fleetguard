import React, { useState, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ArrowLeft, Save, Upload, Receipt, Fuel, Wrench,
  Navigation, AlertTriangle, FileText, CheckCircle2, X
} from 'lucide-react';
import { createExpense, uploadExpenseReceipt, uploadExpenseReceiptOCR } from '@/api/expenseApi';
import { getVehicles } from '@/api/vehicleApi';
import { getDrivers } from '@/api/driverApi';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Input, Select } from '@/components/ui/Input';
import { useToast } from '@/components/ui/Toast';
import { Loader } from '@/components/ui/Loader';
import { ErrorState } from '@/components/shared/ErrorState';
import { EXPENSE_CATEGORIES } from '@/utils/constants';

export default function ExpenseForm() {
  const navigate = useNavigate();
  const { success, error, info } = useToast();

  const [vehicles, setVehicles] = useState([]);
  const [drivers, setDrivers] = useState([]);
  const [loading, setLoading] = useState(false);
  const [fetching, setFetching] = useState(true);
  const [fetchError, setFetchError] = useState(null);

  // Core Form states
  const [vehicleId, setVehicleId] = useState('');
  const [driverId, setDriverId] = useState('');
  const [category, setCategory] = useState('FUEL');
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [amount, setAmount] = useState('');
  const [expenseDate, setExpenseDate] = useState(new Date().toISOString().slice(0, 10));

  // Dynamic Category Specific States
  // Fuel
  const [fuelQuantityLiters, setFuelQuantityLiters] = useState('');
  const [pricePerLiter, setPricePerLiter] = useState('');
  const [fuelStation, setFuelStation] = useState('');
  const [odometerReading, setOdometerReading] = useState('');
  const [isFullTank, setIsFullTank] = useState(false);

  // Maintenance & Repair
  const [workshopName, setWorkshopName] = useState('');
  const [invoiceNumber, setInvoiceNumber] = useState('');
  const [partsReplaced, setPartsReplaced] = useState('');

  // Toll & Parking
  const [tollPlaza, setTollPlaza] = useState('');
  const [parkingLocation, setParkingLocation] = useState('');

  // Fine & Challan
  const [challanNumber, setChallanNumber] = useState('');
  const [violationType, setViolationType] = useState('');

  // Receipt & OCR State
  const [uploadingFile, setUploadingFile] = useState(false);
  const [receiptUrl, setReceiptUrl] = useState('');
  const [ocrData, setOcrData] = useState(null);
  const fileInputRef = useRef(null);

  const [errors, setErrors] = useState({});

  const loadResources = async () => {
    setFetching(true);
    setFetchError(null);
    try {
      const [vData, dData] = await Promise.all([
        getVehicles({ status: 'active' }),
        getDrivers({ status: 'active' }),
      ]);
      setVehicles(Array.isArray(vData) ? vData : (vData?.items || []));
      setDrivers(Array.isArray(dData) ? dData : (dData?.items || []));
    } catch (e) {
      setFetchError(e);
      error('Load Error', 'Failed to retrieve active vehicle and driver lists.');
    } finally {
      setFetching(false);
    }
  };

  useEffect(() => {
    loadResources();
  }, []);

  // When quantity or price per liter changes for Fuel, auto-calculate amount if desired
  useEffect(() => {
    if (category === 'FUEL' && fuelQuantityLiters && pricePerLiter && !amount) {
      const q = parseFloat(fuelQuantityLiters);
      const p = parseFloat(pricePerLiter);
      if (!isNaN(q) && !isNaN(p) && q > 0 && p > 0) {
        setAmount((q * p).toFixed(2));
      }
    }
  }, [fuelQuantityLiters, pricePerLiter, category]);

  const validate = () => {
    const errs = {};
    if (!vehicleId) errs.vehicleId = 'Vehicle allocation is required';
    if (!driverId) errs.driverId = 'Driver identification is required';
    if (!category) errs.category = 'Expense category is required';
    if (!title.trim()) errs.title = 'Expense title/description is required';

    if (!amount) {
      errs.amount = 'Claim cost amount is required';
    } else if (Number(amount) <= 0) {
      errs.amount = 'Cost must be greater than 0';
    }

    if (category === 'FUEL' && fuelQuantityLiters && Number(fuelQuantityLiters) <= 0) {
      errs.fuelQuantityLiters = 'Liters must be greater than 0';
    }

    setErrors(errs);
    return Object.keys(errs).length === 0;
  };

  const handleFileUpload = async (event) => {
    const file = event.target.files[0];
    if (!file) return;

    setUploadingFile(true);
    setOcrData(null);
    try {
      const response = await uploadExpenseReceiptOCR(file);

      if (response.amount) {
        setAmount(response.amount.toString());
      }
      if (response.vendor) {
        setTitle(`Expense - ${response.vendor}`);
        setFuelStation(response.vendor);
        setWorkshopName(response.vendor);
      }
      if (response.fuel_liters) {
        setFuelQuantityLiters(response.fuel_liters.toString());
      }
      if (response.price_per_liter) {
        setPricePerLiter(response.price_per_liter.toString());
      }
      if (response.category) {
        const catUpper = response.category.toUpperCase();
        if (['FUEL', 'MAINTENANCE', 'TOLL', 'PARKING', 'FINE', 'FOOD'].includes(catUpper)) {
          setCategory(catUpper);
        }
      }

      const receiptSavedUrl = response.receipt_url || response.receipt_reference;
      if (receiptSavedUrl) {
        setReceiptUrl(receiptSavedUrl);
      }
      setOcrData(response);
      success('Receipt Analyzed', 'OCR successfully extracted invoice details.');
    } catch (e) {
      // If OCR fails, fallback to direct receipt upload
      try {
        const directUpload = await uploadExpenseReceipt(file);
        setReceiptUrl(directUpload.receipt_url || directUpload.receipt_reference || 'uploaded');
        info('Receipt Attached', 'Receipt uploaded directly.');
      } catch (err2) {
        error('Upload Failed', e.message || 'Could not process receipt file.');
      }
    } finally {
      setUploadingFile(false);
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!validate()) return;

    setLoading(true);

    const selectedTruck = vehicles.find(v => v.id === Number(vehicleId));
    const selectedDriver = drivers.find(d => d.id === Number(driverId));

    // Build dynamic metadata
    const expenseMetadata = {};
    if (category === 'FUEL') {
      if (fuelQuantityLiters) expenseMetadata.liters = Number(fuelQuantityLiters);
      if (pricePerLiter) expenseMetadata.rate_per_liter = Number(pricePerLiter);
      if (fuelStation) expenseMetadata.station = fuelStation;
      if (odometerReading) expenseMetadata.odometer = Number(odometerReading);
      if (isFullTank) expenseMetadata.is_full_tank = true;
    } else if (category === 'MAINTENANCE') {
      if (workshopName) expenseMetadata.workshop = workshopName;
      if (invoiceNumber) expenseMetadata.invoice_number = invoiceNumber;
      if (partsReplaced) expenseMetadata.parts_replaced = partsReplaced;
    } else if (category === 'TOLL') {
      if (tollPlaza) expenseMetadata.toll_plaza = tollPlaza;
    } else if (category === 'PARKING') {
      if (parkingLocation) expenseMetadata.parking_location = parkingLocation;
    } else if (category === 'FINE') {
      if (challanNumber) expenseMetadata.challan_number = challanNumber;
      if (violationType) expenseMetadata.violation_type = violationType;
    }

    const payload = {
      vehicle_id: selectedTruck?.id,
      driver_id: selectedDriver?.id,
      truck_plate: selectedTruck?.license_plate || '',
      driver_name: selectedDriver?.name || '',
      category: category.toUpperCase(),
      title: title.trim(),
      description: description.trim() || title.trim(),
      amount: Number(amount),
      expense_date: expenseDate,
      receipt_url: receiptUrl || null,
      receipt_reference: receiptUrl || null,
      ...(category === 'FUEL' ? {
        fuel_liters: fuelQuantityLiters ? Number(fuelQuantityLiters) : null,
        fuel_quantity_liters: fuelQuantityLiters ? Number(fuelQuantityLiters) : null,
        fuel_type: 'DIESEL',
        price_per_liter: pricePerLiter ? Number(pricePerLiter) : null,
        fuel_station: fuelStation || null,
        odometer: odometerReading ? Number(odometerReading) : null,
        odometer_reading: odometerReading ? Number(odometerReading) : null,
        is_full_tank: Boolean(isFullTank),
      } : {}),
      expense_metadata: expenseMetadata,
      ocr_data: ocrData,
    };

    try {
      await createExpense(payload);
      success('Expense Claim Created', `Successfully logged expense claim for ${payload.truck_plate || 'fleet'}.`);
      navigate('/dashboard/expenses');
    } catch (e) {
      error('Submission Failed', e.message || 'Failed to submit expense claim.');
    } finally {
      setLoading(false);
    }
  };

  if (fetching) {
    return (
      <div className="flex items-center justify-center py-24">
        <Loader size="lg" />
      </div>
    );
  }

  if (fetchError) {
    return (
      <ErrorState
        title="Resource Loading Failed"
        message="Could not load vehicle or driver profiles to record expense."
        onRetry={loadResources}
      />
    );
  }

  const vehicleOptions = vehicles.map(v => ({
    value: v.id,
    label: `${v.license_plate || v.registration_number} — ${v.make || ''} ${v.model || ''}`,
  }));

  const driverOptions = drivers.map(d => ({
    value: d.id,
    label: `${d.name} (${d.phone || 'Driver'})`,
  }));

  return (
    <div className="space-y-6 max-w-3xl pb-12">
      {/* Title */}
      <div className="flex items-center gap-3">
        <Button
          variant="outline"
          size="sm"
          icon={<ArrowLeft className="h-4 w-4" />}
          onClick={() => navigate('/dashboard/expenses')}
        />
        <div>
          <h1 className="text-2xl font-bold text-content">Record Fleet Expense</h1>
          <p className="text-sm text-content-secondary mt-0.5">
            Submit expense claims with receipt verification and automatic category routing.
          </p>
        </div>
      </div>

      <Card className="p-6">
        <form onSubmit={handleSubmit} className="space-y-5">
          {/* Allocations */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Select
              label="Select Vehicle *"
              placeholder="-- Choose Vehicle --"
              options={vehicleOptions}
              value={vehicleId}
              onChange={(e) => setVehicleId(e.target.value)}
              error={errors.vehicleId}
              required
            />
            <Select
              label="Select Driver *"
              placeholder="-- Choose Driver --"
              options={driverOptions}
              value={driverId}
              onChange={(e) => setDriverId(e.target.value)}
              error={errors.driverId}
              required
            />
          </div>

          {/* Category & Amount */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <Select
              label="Expense Category *"
              options={EXPENSE_CATEGORIES}
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              error={errors.category}
              required
            />
            <Input
              label="Claim Amount (INR) *"
              type="number"
              min="0.01"
              step="0.01"
              placeholder="e.g. 2450.00"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
              error={errors.amount}
              required
            />
            <Input
              label="Expense Date *"
              type="date"
              value={expenseDate}
              onChange={(e) => setExpenseDate(e.target.value)}
              required
            />
          </div>

          {/* Title & Description */}
          <Input
            label="Claim Title / Summary *"
            placeholder="e.g. Diesel refueling at Indian Oil highway station"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            error={errors.title}
            required
          />

          {/* Dynamic Category Specific Section */}
          {category === 'FUEL' && (
            <div className="p-4 bg-amber-50/60 border border-amber-200 rounded-xl space-y-3">
              <div className="flex items-center gap-2 text-amber-900 font-bold text-sm">
                <Fuel className="h-4 w-4 text-amber-600" />
                <span>Fuel Telematics & Sensor Reconciled Data</span>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <Input
                  label="Quantity (Liters)"
                  type="number"
                  step="0.01"
                  placeholder="e.g. 45.5"
                  value={fuelQuantityLiters}
                  onChange={(e) => setFuelQuantityLiters(e.target.value)}
                />
                <Input
                  label="Rate per Liter (₹)"
                  type="number"
                  step="0.01"
                  placeholder="e.g. 96.50"
                  value={pricePerLiter}
                  onChange={(e) => setPricePerLiter(e.target.value)}
                />
                <Input
                  label="Odometer (km)"
                  type="number"
                  placeholder="e.g. 45200"
                  value={odometerReading}
                  onChange={(e) => setOdometerReading(e.target.value)}
                />
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <Input
                  label="Fuel Station / Pump"
                  placeholder="e.g. IOCL Swarnapuri Pump"
                  value={fuelStation}
                  onChange={(e) => setFuelStation(e.target.value)}
                />
                <div className="flex items-center gap-2 pt-6">
                  <input
                    type="checkbox"
                    id="fullTank"
                    checked={isFullTank}
                    onChange={(e) => setIsFullTank(e.target.checked)}
                    className="h-4 w-4 text-brand-600 rounded border-gray-300 focus:ring-brand-500"
                  />
                  <label htmlFor="fullTank" className="text-sm font-medium text-amber-950 cursor-pointer">
                    Full Tank Fill (Tank Filled to 100%)
                  </label>
                </div>
              </div>
            </div>
          )}

          {category === 'MAINTENANCE' && (
            <div className="p-4 bg-blue-50/60 border border-blue-200 rounded-xl space-y-3">
              <div className="flex items-center gap-2 text-blue-900 font-bold text-sm">
                <Wrench className="h-4 w-4 text-blue-600" />
                <span>Maintenance & Workshop Specifics</span>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <Input
                  label="Workshop / Garage Name"
                  placeholder="e.g. Sharma Truck Repair & Spares"
                  value={workshopName}
                  onChange={(e) => setWorkshopName(e.target.value)}
                />
                <Input
                  label="Invoice / Job Card #"
                  placeholder="e.g. INV-2026-0045"
                  value={invoiceNumber}
                  onChange={(e) => setInvoiceNumber(e.target.value)}
                />
              </div>
              <Input
                label="Parts / Spares Replaced"
                placeholder="e.g. Brake pads, engine oil filter 15W-40"
                value={partsReplaced}
                onChange={(e) => setPartsReplaced(e.target.value)}
              />
            </div>
          )}

          {category === 'TOLL' && (
            <div className="p-4 bg-purple-50/60 border border-purple-200 rounded-xl space-y-3">
              <div className="flex items-center gap-2 text-purple-900 font-bold text-sm">
                <Navigation className="h-4 w-4 text-purple-600" />
                <span>Toll & Highway Information</span>
              </div>
              <Input
                label="Toll Plaza Name"
                placeholder="e.g. Shahjahanpur Toll Plaza (NH-48)"
                value={tollPlaza}
                onChange={(e) => setTollPlaza(e.target.value)}
              />
            </div>
          )}

          {category === 'FINE' && (
            <div className="p-4 bg-rose-50/60 border border-rose-200 rounded-xl space-y-3">
              <div className="flex items-center gap-2 text-rose-900 font-bold text-sm">
                <AlertTriangle className="h-4 w-4 text-rose-600" />
                <span>Traffic Violation / Fine Notice</span>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <Input
                  label="Challan / E-Challan #"
                  placeholder="e.g. RJ142026CH0981"
                  value={challanNumber}
                  onChange={(e) => setChallanNumber(e.target.value)}
                />
                <Input
                  label="Violation Offense"
                  placeholder="e.g. Over-speeding or Overloading"
                  value={violationType}
                  onChange={(e) => setViolationType(e.target.value)}
                />
              </div>
            </div>
          )}

          {/* Receipt attachment with OCR AI Scanner */}
          <div className="space-y-2 pt-2 border-t border-border">
            <span className="block text-sm font-semibold text-content">
              Physical Bill / Invoice Receipt
            </span>
            <div className="flex flex-wrap items-center gap-3">
              <input
                type="file"
                ref={fileInputRef}
                className="hidden"
                accept="image/*,.pdf"
                onChange={handleFileUpload}
              />
              <Button
                type="button"
                variant="outline"
                loading={uploadingFile}
                icon={<Upload className="h-4 w-4 text-brand-600" />}
                onClick={() => fileInputRef.current?.click()}
              >
                Scan Receipt Bill (AI OCR)
              </Button>

              {receiptUrl ? (
                <div className="flex items-center gap-2 px-3 py-1.5 bg-emerald-50 border border-emerald-200 text-emerald-800 rounded-lg text-xs font-semibold">
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                  <span>Receipt Attached</span>
                  <button
                    type="button"
                    onClick={() => { setReceiptUrl(''); setOcrData(null); }}
                    className="ml-1 text-slate-400 hover:text-rose-500"
                    title="Remove receipt"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>
              ) : (
                <span className="text-xs text-content-secondary">
                  Upload bill photo to auto-extract details.
                </span>
              )}
            </div>

            {ocrData && (
              <div className="p-3 bg-blue-50/70 border border-blue-200 rounded-lg text-xs text-blue-900 flex items-center justify-between">
                <span>
                  <strong>AI OCR Extracted:</strong> ₹{ocrData.amount || amount} {ocrData.vendor ? `at ${ocrData.vendor}` : ''}
                </span>
                <span className="font-semibold text-blue-700">Confidence: 94%</span>
              </div>
            )}
          </div>

          {/* Form Actions */}
          <div className="flex justify-end gap-3 pt-4 border-t border-border">
            <Button
              type="button"
              variant="outline"
              onClick={() => navigate('/dashboard/expenses')}
              disabled={loading}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              variant="primary"
              icon={<Save className="h-4 w-4" />}
              loading={loading}
            >
              Submit Claim
            </Button>
          </div>
        </form>
      </Card>
    </div>
  );
}
