import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:image_picker/image_picker.dart';
import 'package:intl/intl.dart';
import '../../../../core/theme/app_colors.dart';
import '../providers/expense_provider.dart';
import '../../data/expense_repository.dart';
import '../../../../features/fleet/presentation/providers/fleet_provider.dart';
import '../../../../features/trip/presentation/providers/trip_provider.dart';

class AddExpenseScreen extends ConsumerStatefulWidget {
  const AddExpenseScreen({super.key});

  @override
  ConsumerState<AddExpenseScreen> createState() => _AddExpenseScreenState();
}

class _AddExpenseScreenState extends ConsumerState<AddExpenseScreen> {
  final _formKey = GlobalKey<FormState>();
  final _amountController = TextEditingController();
  final _vendorController = TextEditingController();
  final _dateController = TextEditingController();
  final _descriptionController = TextEditingController();
  final _fuelLitersController = TextEditingController();
  final _fuelPriceController = TextEditingController();
  final _odometerController = TextEditingController();

  String? _selectedCategory;
  int? _selectedVehicleId;
  int? _selectedTripId;
  String? _receiptUrl;
  String? _receiptReference;
  String? _receiptStagedUploadId;
  bool _isProcessingOCR = false;
  bool _isSubmitting = false;

  final List<String> _categories = [
    'FUEL',
    'TOLL',
    'MAINTENANCE',
    'PARKING',
    'FOOD',
    'REPAIR',
    'MISCELLANEOUS',
  ];

  @override
  void initState() {
    super.initState();
    _dateController.text = DateFormat('yyyy-MM-dd').format(DateTime.now());
  }

  @override
  void dispose() {
    _amountController.dispose();
    _vendorController.dispose();
    _dateController.dispose();
    _descriptionController.dispose();
    _fuelLitersController.dispose();
    _fuelPriceController.dispose();
    _odometerController.dispose();
    super.dispose();
  }

  Future<void> _pickAndProcessImage(ImageSource source) async {
    final picker = ImagePicker();
    final pickedFile = await picker.pickImage(source: source, imageQuality: 85);

    if (pickedFile != null) {
      setState(() {
        _isProcessingOCR = true;
      });

      try {
        final repo = ref.read(fleetExpenseRepositoryProvider);

        // Stage once via receipt OCR endpoint; fall back to direct upload only on OCR failure
        try {
          final ocrResult = await repo.uploadReceiptForOCR(pickedFile.path);
          final stagedPath =
              (ocrResult['storage_path'] ?? ocrResult['receipt_reference'])
                  ?.toString();
          final previewUrl = (ocrResult['preview_url'] ??
                  ocrResult['signed_url'] ??
                  ocrResult['receipt_url'] ??
                  stagedPath)
              ?.toString();
          final uploadId = ocrResult['upload_id']?.toString();

          if (mounted) {
            setState(() {
              _receiptStagedUploadId = uploadId;
              _receiptUrl = previewUrl;
              _receiptReference = stagedPath;
              if (ocrResult['amount'] != null) {
                _amountController.text = ocrResult['amount'].toString();
              }
              if (ocrResult['vendor'] != null) {
                _vendorController.text = ocrResult['vendor'].toString();
              }
              if (ocrResult['date'] != null) {
                _dateController.text = ocrResult['date'].toString();
              }
              final cat = ocrResult['category']?.toString().toUpperCase();
              if (cat != null && _categories.contains(cat)) {
                _selectedCategory = cat;
              }
            });
            ScaffoldMessenger.of(context).showSnackBar(
              const SnackBar(
                content: Text('Receipt staged & OCR extracted — will auto-save with expense'),
              ),
            );
          }
        } catch (_) {
          final uploadRes = await repo.uploadReceipt(pickedFile.path);
          final uploadedPath = (uploadRes['storage_path'] ??
                  uploadRes['receipt_reference'] ??
                  uploadRes['signed_url'] ??
                  uploadRes['receipt_url'] ??
                  uploadRes['url'])
              ?.toString();
          final uploadedUrl = (uploadRes['signed_url'] ??
                  uploadRes['receipt_url'] ??
                  uploadRes['url'] ??
                  uploadedPath)
              ?.toString();

          if (mounted) {
            setState(() {
              _receiptStagedUploadId = null;
              _receiptUrl = uploadedUrl;
              _receiptReference = uploadedPath;
            });
            ScaffoldMessenger.of(context).showSnackBar(
              const SnackBar(content: Text('Receipt uploaded successfully')),
            );
          }
        }
      } catch (e) {
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text('Failed to upload receipt: $e'), backgroundColor: AppColors.error),
          );
        }
      } finally {
        if (mounted) {
          setState(() {
            _isProcessingOCR = false;
          });
        }
      }
    }
  }

  Future<void> _submitExpense() async {
    if (!_formKey.currentState!.validate()) return;

    setState(() {
      _isSubmitting = true;
    });

    try {
      final repo = ref.read(fleetExpenseRepositoryProvider);
      final cat = _selectedCategory ?? 'MISCELLANEOUS';
      final isFuel = cat == 'FUEL';
      final liters = double.tryParse(_fuelLitersController.text.trim());
      final pricePerLiter = double.tryParse(_fuelPriceController.text.trim());
      final odometer = double.tryParse(_odometerController.text.trim());

      final payload = <String, dynamic>{
        'title': _descriptionController.text.trim().isNotEmpty
            ? _descriptionController.text.trim()
            : '$cat Expense',
        'amount': double.tryParse(_amountController.text.trim()) ?? 0.0,
        'category': cat,
        'description': _descriptionController.text.trim().isNotEmpty
            ? _descriptionController.text.trim()
            : _vendorController.text.trim(),
        'vendor_name': _vendorController.text.trim().isNotEmpty ? _vendorController.text.trim() : null,
        'expense_date': _dateController.text.trim().isNotEmpty
            ? '${_dateController.text.trim()}T00:00:00Z'
            : DateTime.now().toUtc().toIso8601String(),
        'vehicle_id': _selectedVehicleId,
        'trip_id': _selectedTripId,
        if (_receiptUrl != null && _receiptUrl!.isNotEmpty) 'receipt_url': _receiptUrl,
        if (_receiptReference != null && _receiptReference!.isNotEmpty)
          'receipt_reference': _receiptReference,
        if (_receiptStagedUploadId != null && _receiptStagedUploadId!.isNotEmpty)
          'receipt_staged_upload_id': _receiptStagedUploadId,
        if (isFuel && liters != null) 'fuel_quantity_liters': liters,
        if (isFuel && pricePerLiter != null) 'fuel_price_per_liter': pricePerLiter,
        if (isFuel && odometer != null) 'odometer_km': odometer,
        'expense_metadata': {
          if (isFuel && liters != null) 'fuel_liters': liters,
          if (isFuel && pricePerLiter != null) 'fuel_price_per_liter': pricePerLiter,
          if (isFuel && odometer != null) 'odometer_km': odometer,
        },
      };

      await repo.createExpense(payload);

      ref.invalidate(fleetExpensesProvider);
      ref.invalidate(fleetExpenseAnalyticsProvider);

      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Expense added successfully'), backgroundColor: AppColors.statusGreen),
        );
        Navigator.pop(context);
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Failed to submit expense: $e'), backgroundColor: AppColors.error),
        );
      }
    } finally {
      if (mounted) {
        setState(() {
          _isSubmitting = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final vehiclesAsync = ref.watch(vehiclesProvider);
    final tripsAsync = ref.watch(fleetTripsProvider);

    return Scaffold(
      backgroundColor: isDark ? AppColors.darkBackground : AppColors.lightBackground,
      appBar: AppBar(
        title: Text('Add Expense', style: TextStyle(color: isDark ? AppColors.darkOnSurface : AppColors.lightOnSurface)),
        backgroundColor: isDark ? AppColors.darkCardBackground : AppColors.lightCardBackground,
      ),
      body: _isProcessingOCR
          ? Center(
              child: Column(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  const CircularProgressIndicator(),
                  const SizedBox(height: 16),
                  Text('Uploading Receipt & Processing OCR...', style: TextStyle(color: isDark ? AppColors.darkOnSurface : AppColors.lightOnSurface)),
                ],
              ),
            )
          : SingleChildScrollView(
              padding: const EdgeInsets.all(16.0),
              child: Form(
                key: _formKey,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Container(
                      padding: const EdgeInsets.all(24),
                      decoration: BoxDecoration(
                        color: isDark ? AppColors.darkCardBackground : AppColors.lightCardBackground,
                        borderRadius: BorderRadius.circular(12),
                        border: Border.all(
                          color: (_receiptUrl != null ? AppColors.statusGreen : AppColors.primary).withValues(alpha: 0.6),
                          width: 1.5,
                        ),
                      ),
                      child: Column(
                        children: [
                          Icon(
                            _receiptUrl != null ? Icons.check_circle : Icons.receipt_long,
                            size: 48,
                            color: _receiptUrl != null ? AppColors.statusGreen : AppColors.primary.withValues(alpha: 0.8),
                          ),
                          const SizedBox(height: 12),
                          Text(
                            _receiptUrl != null ? 'Receipt Attached' : 'Scan or Upload Receipt',
                            style: TextStyle(
                              fontWeight: FontWeight.bold,
                              fontSize: 16,
                              color: isDark ? AppColors.darkOnSurface : AppColors.lightOnSurface,
                            ),
                          ),
                          const SizedBox(height: 16),
                          Row(
                            mainAxisAlignment: MainAxisAlignment.center,
                            children: [
                              ElevatedButton.icon(
                                onPressed: () => _pickAndProcessImage(ImageSource.camera),
                                icon: const Icon(Icons.camera_alt),
                                label: const Text('Scan'),
                              ),
                              const SizedBox(width: 16),
                              OutlinedButton.icon(
                                onPressed: () => _pickAndProcessImage(ImageSource.gallery),
                                icon: const Icon(Icons.photo_library),
                                label: const Text('Gallery'),
                              ),
                            ],
                          )
                        ],
                      ),
                    ),
                    const SizedBox(height: 24),

                    TextFormField(
                      controller: _amountController,
                      keyboardType: const TextInputType.numberWithOptions(decimal: true),
                      decoration: InputDecoration(
                        labelText: 'Amount (₹)',
                        prefixIcon: const Icon(Icons.currency_rupee),
                        border: OutlineInputBorder(borderRadius: BorderRadius.circular(8)),
                      ),
                      validator: (value) => value == null || value.isEmpty ? 'Required' : null,
                    ),
                    const SizedBox(height: 16),

                    DropdownButtonFormField<String>(
                      initialValue: _selectedCategory,
                      decoration: InputDecoration(
                        labelText: 'Expense Category',
                        border: OutlineInputBorder(borderRadius: BorderRadius.circular(8)),
                      ),
                      items: _categories.map((c) => DropdownMenuItem(value: c, child: Text(c))).toList(),
                      onChanged: (val) => setState(() => _selectedCategory = val),
                      validator: (value) => value == null ? 'Required' : null,
                    ),
                    const SizedBox(height: 16),

                    if (_selectedCategory == 'FUEL') ...[
                      Row(
                        children: [
                          Expanded(
                            child: TextFormField(
                              controller: _fuelLitersController,
                              keyboardType: const TextInputType.numberWithOptions(decimal: true),
                              decoration: InputDecoration(
                                labelText: 'Fuel (Liters)',
                                prefixIcon: const Icon(Icons.local_gas_station),
                                border: OutlineInputBorder(borderRadius: BorderRadius.circular(8)),
                              ),
                            ),
                          ),
                          const SizedBox(width: 12),
                          Expanded(
                            child: TextFormField(
                              controller: _fuelPriceController,
                              keyboardType: const TextInputType.numberWithOptions(decimal: true),
                              decoration: InputDecoration(
                                labelText: 'Price / Liter (₹)',
                                border: OutlineInputBorder(borderRadius: BorderRadius.circular(8)),
                              ),
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 16),
                      TextFormField(
                        controller: _odometerController,
                        keyboardType: const TextInputType.numberWithOptions(decimal: true),
                        decoration: InputDecoration(
                          labelText: 'Odometer Reading (km)',
                          prefixIcon: const Icon(Icons.speed),
                          border: OutlineInputBorder(borderRadius: BorderRadius.circular(8)),
                        ),
                      ),
                      const SizedBox(height: 16),
                    ],

                    TextFormField(
                      controller: _vendorController,
                      decoration: InputDecoration(
                        labelText: 'Vendor / Merchant',
                        prefixIcon: const Icon(Icons.store),
                        border: OutlineInputBorder(borderRadius: BorderRadius.circular(8)),
                      ),
                    ),
                    const SizedBox(height: 16),

                    TextFormField(
                      controller: _dateController,
                      decoration: InputDecoration(
                        labelText: 'Date (YYYY-MM-DD)',
                        prefixIcon: const Icon(Icons.calendar_today),
                        border: OutlineInputBorder(borderRadius: BorderRadius.circular(8)),
                      ),
                    ),
                    const SizedBox(height: 16),

                    TextFormField(
                      controller: _descriptionController,
                      decoration: InputDecoration(
                        labelText: 'Description',
                        prefixIcon: const Icon(Icons.description),
                        border: OutlineInputBorder(borderRadius: BorderRadius.circular(8)),
                      ),
                    ),
                    const SizedBox(height: 16),

                    vehiclesAsync.when(
                      data: (vehicles) => DropdownButtonFormField<int>(
                        initialValue: _selectedVehicleId,
                        decoration: InputDecoration(
                          labelText: 'Vehicle (Optional)',
                          prefixIcon: const Icon(Icons.local_shipping),
                          border: OutlineInputBorder(borderRadius: BorderRadius.circular(8)),
                        ),
                        items: [
                          const DropdownMenuItem<int>(value: null, child: Text('None')),
                          ...vehicles.map((v) => DropdownMenuItem(
                                value: v.id,
                                child: Text(v.licensePlate),
                              ))
                        ],
                        onChanged: (val) => setState(() => _selectedVehicleId = val),
                      ),
                      loading: () => const LinearProgressIndicator(),
                      error: (_, __) => const Text('Failed to load vehicles'),
                    ),
                    const SizedBox(height: 16),

                    tripsAsync.when(
                      data: (trips) => DropdownButtonFormField<int>(
                        initialValue: _selectedTripId,
                        decoration: InputDecoration(
                          labelText: 'Trip (Optional)',
                          prefixIcon: const Icon(Icons.route),
                          border: OutlineInputBorder(borderRadius: BorderRadius.circular(8)),
                        ),
                        items: [
                          const DropdownMenuItem<int>(value: null, child: Text('None')),
                          ...trips.map((t) => DropdownMenuItem(
                                value: t.id,
                                child: Text('${t.tripId} (${t.originLocation ?? 'Unknown'} → ${t.destinationLocation ?? 'Unknown'})'),
                              ))
                        ],
                        onChanged: (val) => setState(() => _selectedTripId = val),
                      ),
                      loading: () => const LinearProgressIndicator(),
                      error: (_, __) => const Text('Failed to load trips'),
                    ),
                    const SizedBox(height: 32),

                    SizedBox(
                      height: 50,
                      child: ElevatedButton(
                        onPressed: _isSubmitting ? null : _submitExpense,
                        style: ElevatedButton.styleFrom(
                          backgroundColor: AppColors.primary,
                          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8)),
                        ),
                        child: _isSubmitting
                            ? const CircularProgressIndicator(color: Colors.white)
                            : const Text('Save Expense', style: TextStyle(color: Colors.white, fontSize: 16, fontWeight: FontWeight.bold)),
                      ),
                    ),
                  ],
                ),
              ),
            ),
    );
  }
}
