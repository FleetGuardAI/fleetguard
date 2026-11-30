import 'dart:io';
import 'dart:convert';
import 'package:flutter_image_compress/flutter_image_compress.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:image_picker/image_picker.dart';

import '../../../../core/utils/validators.dart';
import '../../../../core/storage/secure_storage.dart';
import '../../../dashboard/presentation/providers/dashboard_providers.dart';
import '../../data/expense_repository.dart';
import '../providers/expense_provider.dart';

class CreateExpenseScreen extends ConsumerStatefulWidget {
  const CreateExpenseScreen({super.key});

  @override
  ConsumerState<CreateExpenseScreen> createState() => _CreateExpenseScreenState();
}

class _CreateExpenseScreenState extends ConsumerState<CreateExpenseScreen> {
  final _amountController = TextEditingController();
  final _vendorController = TextEditingController();
  final _gstController = TextEditingController();
  final _litersController = TextEditingController();
  final _odometerController = TextEditingController();
  final _stationController = TextEditingController();
  final _formKey = GlobalKey<FormState>();

  String _category = 'FUEL';
  String _fuelType = 'DIESEL';
  bool _isFullTank = false;
  bool _isOcrProcessing = false;
  bool _isSubmitting = false;
  File? _receiptImage;

  @override
  void initState() {
    super.initState();
    _amountController.addListener(_onAmountOrLitersChanged);
    _litersController.addListener(_onAmountOrLitersChanged);
  }

  void _onAmountOrLitersChanged() {
    if (mounted) {
      setState(() {});
    }
  }

  double? get _calculatedPricePerLiter {
    final amount = double.tryParse(_amountController.text);
    final liters = double.tryParse(_litersController.text);
    if (amount != null && liters != null && liters > 0) {
      return amount / liters;
    }
    return null;
  }

  void _simulateCameraAndOcr() async {
    final picker = ImagePicker();
    final pickedFile = await picker.pickImage(source: ImageSource.camera);
    
    if (pickedFile == null) return;

    // Compress image to ensure it is under 1MB for OCR
    final targetPath = '${pickedFile.path}_compressed.jpg';
    final compressedFile = await FlutterImageCompress.compressAndGetFile(
      pickedFile.path,
      targetPath,
      quality: 70,
      minWidth: 1024,
      minHeight: 1024,
    );

    if (compressedFile == null) return;

    setState(() {
      _isOcrProcessing = true;
      _receiptImage = File(compressedFile.path);
    });
    
    try {
      final repo = ref.read(expenseRepositoryProvider);
      final ocrResult = await repo.processReceiptOcr(_receiptImage!);
      
      setState(() {
        _isOcrProcessing = false;
        final vendor = ocrResult['vendor'] ?? '';
        _vendorController.text = vendor;
        _stationController.text = vendor;
        _gstController.text = ocrResult['gst_number'] ?? '';
        if (ocrResult['amount'] != null) {
          _amountController.text = ocrResult['amount'].toString();
        }
        
        final String suggestedCategory = ocrResult['category'] ?? 'FUEL';
        if (['FUEL', 'TOLL', 'PARKING', 'REPAIR', 'FOOD'].contains(suggestedCategory)) {
          _category = suggestedCategory;
        }
      });

      if (mounted) {
        final risk = (ocrResult['fraud_risk_score'] * 100).toStringAsFixed(0);
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('AI OCR Extracted: ${ocrResult['vendor']}, ₹${ocrResult['amount']}. Fraud Risk: $risk%')),
        );
      }
    } catch (e) {
      setState(() => _isOcrProcessing = false);
      if (mounted) {
        String errorMessage = e.toString();
        if (errorMessage.startsWith('Exception: ')) {
          errorMessage = errorMessage.substring(11);
        }
        
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('OCR Failed: $errorMessage'),
            backgroundColor: Colors.red,
            duration: const Duration(seconds: 4),
            action: SnackBarAction(
              label: 'Retry',
              textColor: Colors.white,
              onPressed: _simulateCameraAndOcr,
            ),
          ),
        );
      }
    }
  }

  void _submitExpense() async {
    if (!_formKey.currentState!.validate()) return;

    // Strict validation: Fuel expense requires a photo of the receipt
    if (_category == 'FUEL' && _receiptImage == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Receipt photo is required for fuel expense verification.'),
          backgroundColor: Colors.orange,
        ),
      );
      return;
    }

    setState(() => _isSubmitting = true);
    
    try {
      final repo = ref.read(expenseRepositoryProvider);
      String? base64Image;
      
      if (_receiptImage != null) {
        final bytes = await _receiptImage!.readAsBytes();
        base64Image = base64Encode(bytes);
      }

      // Check assigned vehicle
      final assignedVehicle = ref.read(assignedVehicleProvider).valueOrNull;
      final int? vehicleId = assignedVehicle?['id'] is int ? assignedVehicle!['id'] as int : null;

      final double amount = double.tryParse(_amountController.text) ?? 0;
      final double? liters = double.tryParse(_litersController.text);
      final double? odometer = double.tryParse(_odometerController.text);
      final double? pricePerL = _calculatedPricePerLiter;
      final String station = _stationController.text.isNotEmpty
          ? _stationController.text
          : _vendorController.text;

      final description = _category == 'FUEL'
          ? 'Fuel: ${liters ?? 0}L ${_fuelType} at ${station.isEmpty ? "Fuel Pump" : station} (GST: ${_gstController.text})'
          : '${_vendorController.text} (GST: ${_gstController.text})';

      await repo.createExpense(
        category: _category,
        amount: amount,
        description: description,
        base64ReceiptImage: base64Image,
        vehicleId: vehicleId,
        fuelQuantityLiters: _category == 'FUEL' ? liters : null,
        fuelType: _category == 'FUEL' ? _fuelType : null,
        pricePerLiter: _category == 'FUEL' ? pricePerL : null,
        fuelStation: _category == 'FUEL' ? station : null,
        odometerReading: _category == 'FUEL' ? odometer : null,
        isFullTank: _category == 'FUEL' ? _isFullTank : null,
      );
      
      setState(() => _isSubmitting = false);

      if (mounted) {
        ref.invalidate(driverExpensesProvider);
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Expense claim submitted for fleet manager review!')),
        );
        context.pop();
      }
    } catch (e) {
      setState(() => _isSubmitting = false);
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Failed to submit expense: $e')),
        );
      }
    }
  }

  @override
  void dispose() {
    _amountController.removeListener(_onAmountOrLitersChanged);
    _litersController.removeListener(_onAmountOrLitersChanged);
    _amountController.dispose();
    _vendorController.dispose();
    _gstController.dispose();
    _litersController.dispose();
    _odometerController.dispose();
    _stationController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final assignedVehicleAsync = ref.watch(assignedVehicleProvider);

    return Scaffold(
      appBar: AppBar(title: const Text('Add New Expense')),
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(24.0),
        child: Form(
          key: _formKey,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              // Assigned Vehicle Indicator
              assignedVehicleAsync.when(
                data: (vehicle) {
                  if (vehicle == null) return const SizedBox.shrink();
                  final regNo = vehicle['registration_number'] ?? vehicle['plate_number'] ?? 'Assigned Vehicle';
                  return Container(
                    margin: const EdgeInsets.only(bottom: 16),
                    padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                    decoration: BoxDecoration(
                      color: Colors.green.withOpacity(0.1),
                      borderRadius: BorderRadius.circular(10),
                      border: Border.all(color: Colors.green.withOpacity(0.3)),
                    ),
                    child: Row(
                      children: [
                        const Icon(Icons.local_shipping, color: Colors.green, size: 22),
                        const SizedBox(width: 10),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text('Active Vehicle: $regNo', style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 13, color: Colors.green)),
                              Text(vehicle['model'] ?? 'Commercial Truck', style: TextStyle(fontSize: 11, color: Colors.grey.shade700)),
                            ],
                          ),
                        ),
                        const Icon(Icons.check_circle, color: Colors.green, size: 18),
                      ],
                    ),
                  );
                },
                loading: () => const SizedBox.shrink(),
                error: (_, __) => const SizedBox.shrink(),
              ),

              // AI Camera OCR Scanner Card
              Card(
                color: Theme.of(context).colorScheme.primaryContainer.withOpacity(0.4),
                child: Padding(
                  padding: const EdgeInsets.all(16.0),
                  child: Column(
                    children: [
                      const Icon(Icons.auto_awesome, size: 36, color: Colors.blue),
                      const SizedBox(height: 6),
                      const Text('Scan Receipt with AI OCR', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 15)),
                      const Text('Automatically extract vendor, liters, amount & detect receipt fraud', textAlign: TextAlign.center, style: TextStyle(fontSize: 12)),
                      const SizedBox(height: 12),
                      ElevatedButton.icon(
                        onPressed: _isOcrProcessing ? null : _simulateCameraAndOcr,
                        icon: const Icon(Icons.camera_alt),
                        label: Text(_isOcrProcessing ? 'Processing OCR...' : 'Capture Receipt Photo'),
                      ),
                      if (_receiptImage != null) ...[
                        const SizedBox(height: 12),
                        ClipRRect(
                          borderRadius: BorderRadius.circular(8),
                          child: Stack(
                            alignment: Alignment.topRight,
                            children: [
                              Image.file(_receiptImage!, height: 120, width: double.infinity, fit: BoxFit.cover),
                              IconButton(
                                icon: const Icon(Icons.cancel, color: Colors.red),
                                onPressed: () => setState(() => _receiptImage = null),
                              ),
                            ],
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
              ),
              const SizedBox(height: 20),

              // Expense Category Dropdown
              DropdownButtonFormField<String>(
                value: _category,
                decoration: const InputDecoration(labelText: 'Expense Category', prefixIcon: Icon(Icons.category)),
                items: const [
                  DropdownMenuItem(value: 'FUEL', child: Text('Fuel')),
                  DropdownMenuItem(value: 'TOLL', child: Text('Toll')),
                  DropdownMenuItem(value: 'PARKING', child: Text('Parking')),
                  DropdownMenuItem(value: 'REPAIR', child: Text('Repair / Maintenance')),
                  DropdownMenuItem(value: 'FOOD', child: Text('Food / Allowance')),
                ],
                onChanged: (v) => setState(() => _category = v!),
              ),
              const SizedBox(height: 16),

              // Fuel-Specific Fields
              if (_category == 'FUEL') ...[
                DropdownButtonFormField<String>(
                  value: _fuelType,
                  decoration: const InputDecoration(labelText: 'Fuel Type', prefixIcon: Icon(Icons.local_gas_station)),
                  items: const [
                    DropdownMenuItem(value: 'DIESEL', child: Text('Diesel (HSD)')),
                    DropdownMenuItem(value: 'PETROL', child: Text('Petrol')),
                    DropdownMenuItem(value: 'CNG', child: Text('CNG')),
                  ],
                  onChanged: (v) => setState(() => _fuelType = v!),
                ),
                const SizedBox(height: 16),

                Row(
                  children: [
                    Expanded(
                      child: TextFormField(
                        controller: _litersController,
                        keyboardType: const TextInputType.numberWithOptions(decimal: true),
                        decoration: const InputDecoration(
                          labelText: 'Litres Purchased',
                          prefixIcon: Icon(Icons.water_drop),
                          suffixText: 'L',
                        ),
                        validator: (v) {
                          if (v == null || v.isEmpty) return 'Enter litres';
                          final val = double.tryParse(v);
                          if (val == null || val <= 0) return 'Must be > 0';
                          return null;
                        },
                      ),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: TextFormField(
                        controller: _amountController,
                        keyboardType: const TextInputType.numberWithOptions(decimal: true),
                        decoration: const InputDecoration(
                          labelText: 'Total Cost (₹)',
                          prefixIcon: Icon(Icons.currency_rupee),
                        ),
                        validator: Validators.amount,
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 12),

                // Auto-Calculated Price Per Liter Banner
                if (_calculatedPricePerLiter != null)
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                    decoration: BoxDecoration(
                      color: Colors.blue.withOpacity(0.1),
                      borderRadius: BorderRadius.circular(8),
                      border: Border.all(color: Colors.blue.withOpacity(0.25)),
                    ),
                    child: Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        const Text('Calculated Price / Litre:', style: TextStyle(fontSize: 13, color: Colors.blueGrey)),
                        Text(
                          '₹${_calculatedPricePerLiter!.toStringAsFixed(2)} / L',
                          style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 14, color: Colors.blue),
                        ),
                      ],
                    ),
                  ),
                const SizedBox(height: 16),

                TextFormField(
                  controller: _stationController,
                  decoration: const InputDecoration(
                    labelText: 'Fuel Station / Pump Name',
                    prefixIcon: Icon(Icons.storefront),
                    hintText: 'e.g. Indian Oil NH-48 Pump',
                  ),
                  validator: (v) => (v == null || v.isEmpty) ? 'Enter station name' : null,
                ),
                const SizedBox(height: 16),

                TextFormField(
                  controller: _odometerController,
                  keyboardType: TextInputType.number,
                  decoration: const InputDecoration(
                    labelText: 'Current Odometer (km)',
                    prefixIcon: Icon(Icons.speed),
                    suffixText: 'km',
                  ),
                  validator: (v) {
                    if (v == null || v.isEmpty) return 'Enter odometer reading';
                    final val = double.tryParse(v);
                    if (val == null || val < 0) return 'Must be >= 0';
                    return null;
                  },
                ),
                const SizedBox(height: 8),

                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Full Tank Refill', style: TextStyle(fontSize: 14)),
                  subtitle: const Text('Check if tank was filled to 100% capacity', style: TextStyle(fontSize: 12)),
                  value: _isFullTank,
                  onChanged: (val) => setState(() => _isFullTank = val),
                ),
              ] else ...[
                TextFormField(
                  controller: _amountController,
                  keyboardType: TextInputType.number,
                  decoration: const InputDecoration(labelText: 'Amount (₹)', prefixIcon: Icon(Icons.currency_rupee)),
                  validator: Validators.amount,
                ),
                const SizedBox(height: 16),
                TextFormField(
                  controller: _vendorController,
                  decoration: const InputDecoration(labelText: 'Vendor Name', prefixIcon: Icon(Icons.store)),
                  validator: (v) => Validators.required(v, 'Vendor name'),
                ),
              ],

              const SizedBox(height: 16),
              TextFormField(
                controller: _gstController,
                decoration: const InputDecoration(labelText: 'GST Number (Optional)', prefixIcon: Icon(Icons.receipt_long)),
              ),
              const SizedBox(height: 32),

              SizedBox(
                width: double.infinity,
                child: ElevatedButton(
                  onPressed: _isSubmitting ? null : _submitExpense,
                  style: ElevatedButton.styleFrom(
                    padding: const EdgeInsets.symmetric(vertical: 14),
                  ),
                  child: _isSubmitting
                      ? const SizedBox(height: 20, width: 20, child: CircularProgressIndicator(strokeWidth: 2))
                      : const Text('Submit Expense Claim', style: TextStyle(fontSize: 16)),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
