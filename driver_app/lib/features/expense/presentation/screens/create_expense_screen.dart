import 'dart:async';
import 'dart:io';
import 'package:flutter_image_compress/flutter_image_compress.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:image_picker/image_picker.dart';

import '../../../../core/config/theme/app_colors.dart';
import '../../../../core/services/location_service.dart';
import '../../../../core/widgets/vahan_widgets.dart';
import '../../../dashboard/presentation/providers/dashboard_providers.dart';
import '../../data/expense_repository.dart';
import '../providers/expense_provider.dart';

class CapturedGpsPoint {
  const CapturedGpsPoint({
    required this.latitude,
    required this.longitude,
    this.capturedAt,
  });

  final double latitude;
  final double longitude;
  final DateTime? capturedAt;
}

typedef CameraOdometerPickerFn = Future<File?> Function();
typedef CaptureLocationFn = Future<CapturedGpsPoint?> Function();

class CreateExpenseScreen extends ConsumerStatefulWidget {
  const CreateExpenseScreen({
    super.key,
    this.existingExpense,
    this.initialCategory,
    this.autoCaptureAction,
    this.cameraOdometerPicker,
    this.receiptImagePicker,
    this.captureLocationFn,
  });

  final Map<String, dynamic>? existingExpense;
  final String? initialCategory;
  final String? autoCaptureAction;
  final CameraOdometerPickerFn? cameraOdometerPicker;
  final CameraOdometerPickerFn? receiptImagePicker;
  final CaptureLocationFn? captureLocationFn;

  @override
  ConsumerState<CreateExpenseScreen> createState() => _CreateExpenseScreenState();
}

class _CreateExpenseScreenState extends ConsumerState<CreateExpenseScreen> {
  final _formKey = GlobalKey<FormState>();

  // Universal controllers
  final _amountController = TextEditingController();
  final _descriptionController = TextEditingController();

  // Dynamic Fuel controllers
  final _litersController = TextEditingController();
  final _odometerController = TextEditingController();
  final _stationController = TextEditingController();

  // Dynamic Repair controllers
  final _workshopController = TextEditingController();
  final _partsController = TextEditingController();

  // Dynamic Toll & Parking controllers
  final _tollPlazaController = TextEditingController();
  final _routeController = TextEditingController();
  final _parkingLocationController = TextEditingController();
  final _durationController = TextEditingController();

  // Dynamic Fine controllers
  final _authorityController = TextEditingController();
  final _challanController = TextEditingController();

  // Dynamic Food / Misc controllers
  final _vendorController = TextEditingController();
  final _daysController = TextEditingController();
  final _locationController = TextEditingController();

  // State selections
  String _category = 'FUEL';
  String _fuelType = 'DIESEL';
  String _repairType = 'GENERAL';
  String _fineType = 'OVERLOADING';
  bool _isFullTank = false;
  bool _isOcrProcessing = false;
  bool _isSubmitting = false;

  File? _receiptImage;
  File? _odometerImage;
  String? _uploadedReceiptUrl;
  String? _receiptStagedUploadId;
  double? _capturedLat;
  double? _capturedLng;
  DateTime? _capturedAt;
  bool _isCapturingOdometer = false;

  @override
  void initState() {
    super.initState();
    _amountController.addListener(_recalculate);
    _litersController.addListener(_recalculate);
    final existing = widget.existingExpense;
    if (existing != null) {
      _category = (existing['category'] ?? 'FUEL').toString().toUpperCase();
      _amountController.text = existing['amount'] != null ? existing['amount'].toString() : '';
      _descriptionController.text = (existing['description'] ?? '').toString();
      if (existing['fuel_liters'] != null) {
        _litersController.text = existing['fuel_liters'].toString();
      }
      if (existing['odometer'] != null) {
        _odometerController.text = existing['odometer'].toString();
      }
      if (existing['fuel_station'] != null) {
        _stationController.text = existing['fuel_station'].toString();
      }
      if (existing['fuel_type'] != null) {
        _fuelType = existing['fuel_type'].toString();
      }
      _uploadedReceiptUrl = (existing['receipt_url'] ?? existing['receipt_reference'])?.toString();
    } else if (widget.initialCategory != null &&
        widget.initialCategory!.trim().isNotEmpty) {
      _category = widget.initialCategory!.trim().toUpperCase();
    }

    if (widget.existingExpense == null &&
        widget.autoCaptureAction != null &&
        widget.autoCaptureAction!.isNotEmpty) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!mounted) return;
        final action = widget.autoCaptureAction!.toLowerCase();
        if (action == 'odometer') {
          _captureOdometerPhoto();
        } else if (action == 'receipt') {
          _captureAndScanReceipt();
        }
      });
    }
  }

  void _recalculate() {
    if (mounted) setState(() {});
  }

  double? get _calculatedPricePerLiter {
    final amount = double.tryParse(_amountController.text);
    final liters = double.tryParse(_litersController.text);
    if (amount != null && liters != null && liters > 0) {
      return amount / liters;
    }
    return null;
  }

  Future<void> _captureSilentLocationTag() async {
    final now = DateTime.now().toUtc();
    _capturedAt ??= now;
    try {
      final point = await (() async {
        if (widget.captureLocationFn != null) {
          return await widget.captureLocationFn!();
        }
        final pos = await LocationService.getCurrentPosition();
        if (pos == null) return null;
        return CapturedGpsPoint(
          latitude: pos.latitude,
          longitude: pos.longitude,
          capturedAt: DateTime.now().toUtc(),
        );
      })().timeout(const Duration(seconds: 3));
      if (point != null && mounted) {
        setState(() {
          _capturedLat = point.latitude;
          _capturedLng = point.longitude;
          _capturedAt = point.capturedAt ?? DateTime.now().toUtc();
        });
      }
    } catch (_) {
      // Never block driver on weak GPS or 3s timeout
      if (mounted && _capturedAt == null) {
        setState(() => _capturedAt = now);
      }
    }
  }

  Future<void> _captureOdometerPhoto() async {
    setState(() => _isCapturingOdometer = true);
    try {
      File? finalFile;
      if (widget.cameraOdometerPicker != null) {
        finalFile = await widget.cameraOdometerPicker!();
      } else {
        final picker = ImagePicker();
        final picked = await picker.pickImage(
          source: ImageSource.camera,
          imageQuality: 80,
          maxWidth: 1280,
          maxHeight: 1280,
        );
        if (picked != null) {
          final targetPath = '${picked.path}_odo_compressed.jpg';
          final compressed = await FlutterImageCompress.compressAndGetFile(
            picked.path,
            targetPath,
            quality: 80,
            minWidth: 1280,
            minHeight: 1280,
          );
          finalFile = File(compressed?.path ?? picked.path);
        }
      }

      if (finalFile == null || !mounted) return;
      setState(() => _odometerImage = finalFile);
      await _captureSilentLocationTag();
    } finally {
      if (mounted) {
        setState(() => _isCapturingOdometer = false);
      }
    }
  }

  void _captureAndScanReceipt() async {
    File? receiptFile;
    if (widget.receiptImagePicker != null) {
      receiptFile = await widget.receiptImagePicker!();
    } else {
      final source = await VahanBottomSheet.show<ImageSource>(
        context,
        title: 'Attach Receipt Photo',
        subtitle: 'Capture receipt or select from gallery for OCR & verification.',
        child: Column(
          children: [
            ListTile(
              leading: const Icon(Icons.camera_alt_rounded, color: AppColors.primaryDark),
              title: const Text('Take Photo with Camera'),
              onTap: () => Navigator.pop(context, ImageSource.camera),
            ),
            ListTile(
              leading: const Icon(Icons.photo_library_rounded, color: AppColors.primaryDark),
              title: const Text('Choose from Gallery'),
              onTap: () => Navigator.pop(context, ImageSource.gallery),
            ),
          ],
        ),
      );
      if (source == null || !mounted) return;

      final picker = ImagePicker();
      final pickedFile = await picker.pickImage(source: source);
      if (pickedFile == null) return;

      final targetPath = '${pickedFile.path}_compressed.jpg';
      final compressedFile = await FlutterImageCompress.compressAndGetFile(
        pickedFile.path,
        targetPath,
        quality: 70,
        minWidth: 1024,
        minHeight: 1024,
      );
      if (compressedFile == null) return;
      receiptFile = File(compressedFile.path);
    }

    if (receiptFile == null || !mounted) return;

    setState(() {
      _isOcrProcessing = true;
      _receiptImage = receiptFile;
    });
    unawaited(_captureSilentLocationTag());

    try {
      final repo = ref.read(expenseRepositoryProvider);
      final ocrResult = await repo.processReceiptOcr(_receiptImage!);

      setState(() {
        _isOcrProcessing = false;
        _receiptStagedUploadId = ocrResult['upload_id']?.toString();
        _uploadedReceiptUrl = ocrResult['receipt_url'] ??
            ocrResult['receipt_reference'] ??
            ocrResult['preview_url'] ??
            ocrResult['signed_url'];

        final vendor = ocrResult['vendor'] ?? '';
        if (vendor.isNotEmpty && vendor != 'Unknown Vendor') {
          _vendorController.text = vendor;
          _stationController.text = vendor;
          _workshopController.text = vendor;
        }

        if (ocrResult['amount'] != null && (ocrResult['amount'] as num) > 0) {
          _amountController.text = ocrResult['amount'].toString();
        }

        final String? suggestedCategory = ocrResult['category'];
        if (suggestedCategory != null &&
            [
              'FUEL',
              'REPAIR',
              'TOLL',
              'PARKING',
              'FINE',
              'FOOD_ALLOWANCE',
              'MISCELLANEOUS',
            ].contains(suggestedCategory.toUpperCase())) {
          _category = suggestedCategory.toUpperCase();
        }
      });

      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              'Receipt Scanned: Extracted ₹${_amountController.text} from ${_vendorController.text.isNotEmpty ? _vendorController.text : "Vendor"}',
            ),
            backgroundColor: AppColors.primary,
          ),
        );
      }
    } catch (e) {
      // Fallback: upload receipt directly so storage path is saved even if OCR times out
      try {
        final uploadRes = await ref.read(expenseRepositoryProvider).uploadReceiptPhoto(_receiptImage!);
        final directUrl = (uploadRes['receipt_reference'] ?? uploadRes['receipt_url'] ?? uploadRes['signed_url'])
            ?.toString();
        if (mounted && directUrl != null && directUrl.isNotEmpty) {
          setState(() => _uploadedReceiptUrl = directUrl);
        }
      } catch (_) {}
      if (mounted) {
        setState(() => _isOcrProcessing = false);
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              _uploadedReceiptUrl != null
                  ? 'Receipt photo uploaded (OCR unavailable — please enter amount manually).'
                  : 'OCR note: $e (You can enter details manually)',
            ),
            backgroundColor: AppColors.slate,
          ),
        );
      }
    }
  }

  void _submitExpense() async {
    if (!_formKey.currentState!.validate()) return;

    // Strict validation: Fuel, Repair, and Fine require a physical receipt photo unless already attached on resubmit
    if ((_category == 'FUEL' || _category == 'REPAIR' || _category == 'FINE') &&
        _receiptImage == null &&
        (_uploadedReceiptUrl == null || _uploadedReceiptUrl!.isEmpty)) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text('A receipt photo is strictly required for $_category expense verification.'),
          backgroundColor: Colors.orange.shade800,
        ),
      );
      return;
    }

    setState(() => _isSubmitting = true);

    try {
      final repo = ref.read(expenseRepositoryProvider);

      // Ensure physical receipt file is uploaded to storage if not already uploaded by OCR
      if (_receiptImage != null && (_uploadedReceiptUrl == null || _uploadedReceiptUrl!.startsWith('data:'))) {
        try {
          final uploadRes = await repo.uploadReceiptPhoto(_receiptImage!);
          final refPath = (uploadRes['receipt_reference'] ?? uploadRes['receipt_url'] ?? uploadRes['signed_url'])
              ?.toString();
          if (refPath != null && refPath.isNotEmpty) {
            _uploadedReceiptUrl = refPath;
          }
        } catch (_) {}
      }

      final assignedVehicle = ref.read(assignedVehicleProvider).valueOrNull;
      final int? vehicleId = assignedVehicle?['id'] is int ? assignedVehicle!['id'] as int : null;
      final tripsList = ref.read(todayTripsProvider).valueOrNull ?? [];
      int? activeTripId;
      for (final t in tripsList) {
        if (t is Map && (t['status'] == 'IN_PROGRESS' || t['status'] == 'DISPATCHED') && t['id'] is int) {
          activeTripId = t['id'] as int;
          break;
        }
      }

      final double amount = double.tryParse(_amountController.text) ?? 0;
      final double? liters = double.tryParse(_litersController.text);
      final double? odometer = double.tryParse(_odometerController.text);

      // Category-specific metadata dictionary
      final metadata = <String, dynamic>{};
      String title = '';

      if (_category == 'FUEL') {
        final station = _stationController.text.isNotEmpty ? _stationController.text : _vendorController.text;
        title = 'Fuel: ${liters ?? 0}L $_fuelType at ${station.isEmpty ? "Pump" : station}';
        metadata['station_name'] = station;
        metadata['fuel_type'] = _fuelType;
        metadata['is_full_tank'] = _isFullTank;
      } else if (_category == 'REPAIR') {
        title = 'Repair: $_repairType at ${_workshopController.text}';
        metadata['workshop_name'] = _workshopController.text;
        metadata['repair_type'] = _repairType;
        metadata['parts_replaced'] = _partsController.text;
        metadata['odometer_km'] = odometer;
      } else if (_category == 'TOLL') {
        title = 'Toll: ${_tollPlazaController.text}';
        metadata['toll_plaza'] = _tollPlazaController.text;
        metadata['route'] = _routeController.text;
      } else if (_category == 'PARKING') {
        title = 'Parking: ${_parkingLocationController.text}';
        metadata['parking_location'] = _parkingLocationController.text;
        metadata['duration_hours'] = double.tryParse(_durationController.text);
      } else if (_category == 'FINE') {
        title = 'Challan: $_fineType by ${_authorityController.text}';
        metadata['fine_type'] = _fineType;
        metadata['issuing_authority'] = _authorityController.text;
        metadata['challan_number'] = _challanController.text;
      } else if (_category == 'FOOD_ALLOWANCE') {
        title = 'Daily Food Allowance - ${_locationController.text}';
        metadata['days_count'] = int.tryParse(_daysController.text) ?? 1;
        metadata['halt_location'] = _locationController.text;
      } else {
        title = _descriptionController.text.isNotEmpty
            ? _descriptionController.text
            : 'Miscellaneous Operational Expense';
        metadata['vendor_name'] = _vendorController.text;
      }

      if (widget.existingExpense != null && widget.existingExpense!['id'] is int) {
        await repo.updateAndResubmitExpense(widget.existingExpense!['id'] as int, {
          'category': _category,
          'title': title,
          'amount': amount,
          'description': _descriptionController.text.isNotEmpty ? _descriptionController.text : title,
          if (_uploadedReceiptUrl != null && _uploadedReceiptUrl!.isNotEmpty) 'receipt_reference': _uploadedReceiptUrl,
          if (_uploadedReceiptUrl != null && _uploadedReceiptUrl!.isNotEmpty) 'receipt_url': _uploadedReceiptUrl,
          if (vehicleId != null) 'vehicle_id': vehicleId,
          if (activeTripId != null) 'trip_id': activeTripId,
          if (_category == 'FUEL' && liters != null) 'fuel_liters': liters,
          if (_category == 'FUEL') 'fuel_type': _fuelType,
          if (_category == 'FUEL' && _calculatedPricePerLiter != null) 'price_per_liter': _calculatedPricePerLiter,
          if (_category == 'FUEL' && _stationController.text.isNotEmpty) 'fuel_station': _stationController.text,
          if (odometer != null) 'odometer': odometer,
          'expense_metadata': metadata,
        });
      } else if (_category == 'FUEL' && _receiptImage != null) {
        final int? manualOdoKm = int.tryParse(_odometerController.text.trim());
        await repo.submitFuelReceiptSubmission(
          receiptFile: _receiptImage!,
          odometerFile: _odometerImage,
          odometerKmManual: manualOdoKm,
          capturedLat: _capturedLat,
          capturedLng: _capturedLng,
          capturedAt: _capturedAt ?? DateTime.now().toUtc(),
        );
      } else {
        await repo.createExpense(
          category: _category,
          title: title,
          amount: amount,
          description: _descriptionController.text.isNotEmpty ? _descriptionController.text : title,
          receiptUrl: _uploadedReceiptUrl,
          receiptStagedUploadId: _receiptStagedUploadId,
          vehicleId: vehicleId,
          tripId: activeTripId,
          fuelQuantityLiters: _category == 'FUEL' ? liters : null,
          fuelType: _category == 'FUEL' ? _fuelType : null,
          pricePerLiter: _category == 'FUEL' ? _calculatedPricePerLiter : null,
          fuelStation: _category == 'FUEL' ? _stationController.text : null,
          odometerReading: odometer,
          isFullTank: _category == 'FUEL' ? _isFullTank : null,
          expenseMetadata: metadata,
        );
      }

      setState(() => _isSubmitting = false);

      if (mounted) {
        ref.invalidate(driverExpensesProvider);
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Expense claim submitted for fleet manager review!'),
            backgroundColor: AppColors.success,
          ),
        );
        context.pop();
      }
    } catch (e) {
      setState(() => _isSubmitting = false);
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Failed to submit expense: $e'), backgroundColor: Colors.red));
      }
    }
  }

  @override
  void dispose() {
    _amountController.removeListener(_recalculate);
    _litersController.removeListener(_recalculate);
    _amountController.dispose();
    _descriptionController.dispose();
    _litersController.dispose();
    _odometerController.dispose();
    _stationController.dispose();
    _workshopController.dispose();
    _partsController.dispose();
    _tollPlazaController.dispose();
    _routeController.dispose();
    _parkingLocationController.dispose();
    _durationController.dispose();
    _authorityController.dispose();
    _challanController.dispose();
    _vendorController.dispose();
    _daysController.dispose();
    _locationController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final assignedVehicleAsync = ref.watch(assignedVehicleProvider);

    return Scaffold(
      appBar: AppBar(title: const Text('Submit Expense Claim')),
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(20.0),
        child: Form(
          key: _formKey,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              // Assigned Vehicle Indicator
              assignedVehicleAsync.when(
                data: (vehicle) {
                  final regNo = vehicle['registration_number'] ?? vehicle['plate_number'] ?? 'Assigned Vehicle';
                  return Container(
                    margin: const EdgeInsets.only(bottom: 16),
                    padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                    decoration: BoxDecoration(
                      color: AppColors.successBg,
                      borderRadius: BorderRadius.circular(10),
                      border: Border.all(color: const Color(0xFFCDE4D5)),
                    ),
                    child: Row(
                      children: [
                        const Icon(Icons.local_shipping, color: AppColors.primary, size: 22),
                        const SizedBox(width: 10),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                'Active Vehicle: $regNo',
                                style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 13, color: AppColors.ink),
                              ),
                              Text(
                                vehicle['model'] ?? 'Commercial Truck',
                                style: TextStyle(fontSize: 11, color: Colors.grey.shade700),
                              ),
                            ],
                          ),
                        ),
                        const Icon(Icons.check_circle, color: AppColors.success, size: 18),
                      ],
                    ),
                  );
                },
                loading: () => const SizedBox.shrink(),
                error: (_, __) => const SizedBox.shrink(),
              ),

              // AI Receipt Scanner Card
              Card(
                color: Theme.of(context).colorScheme.primaryContainer.withValues(alpha: 0.4),
                child: Padding(
                  padding: const EdgeInsets.all(16.0),
                  child: Column(
                    children: [
                      if (_receiptImage != null) ...[
                        ClipRRect(
                          borderRadius: BorderRadius.circular(8),
                          child: Image.file(_receiptImage!, height: 140, width: double.infinity, fit: BoxFit.cover),
                        ),
                        const SizedBox(height: 8),
                        Row(
                          mainAxisAlignment: MainAxisAlignment.center,
                          children: [
                            const Icon(Icons.check_circle, color: AppColors.success, size: 16),
                            const SizedBox(width: 6),
                            const Flexible(
                              child: Text(
                                'Receipt attached & verified',
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: TextStyle(fontSize: 12, fontWeight: FontWeight.bold, color: AppColors.success),
                              ),
                            ),
                            const Spacer(),
                            TextButton.icon(
                              onPressed: _captureAndScanReceipt,
                              icon: const Icon(Icons.refresh, size: 14),
                              label: const Text('Retake', style: TextStyle(fontSize: 12)),
                            ),
                          ],
                        ),
                      ] else ...[
                        const Icon(Icons.camera_enhance, size: 36, color: Colors.blue),
                        const SizedBox(height: 6),
                        const Text(
                          'Scan Receipt with AI OCR',
                          style: TextStyle(fontWeight: FontWeight.bold, fontSize: 15),
                        ),
                        const Text(
                          'Automatically extract vendor, amount, liters & attach receipt proof',
                          textAlign: TextAlign.center,
                          style: TextStyle(fontSize: 12),
                        ),
                        const SizedBox(height: 12),
                        ElevatedButton.icon(
                          onPressed: _isOcrProcessing ? null : _captureAndScanReceipt,
                          icon: _isOcrProcessing
                              ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
                              : const Icon(Icons.camera_alt),
                          label: Text(_isOcrProcessing ? 'Reading Receipt...' : 'Take Photo of Receipt'),
                        ),
                      ],
                    ],
                  ),
                ),
              ),
              const SizedBox(height: 12),

              // Live Camera-Only Odometer Proof Card (Fuel only)
              if (_category == 'FUEL' && widget.existingExpense == null)
                Card(
                  key: const Key('odometer_capture_card'),
                  color: Colors.amber.withValues(alpha: 0.08),
                  child: Padding(
                    padding: const EdgeInsets.all(14.0),
                    child: Column(
                      children: [
                        if (_odometerImage != null) ...[
                          ClipRRect(
                            borderRadius: BorderRadius.circular(8),
                            child: Image.file(
                              _odometerImage!,
                              height: 110,
                              width: double.infinity,
                              fit: BoxFit.cover,
                            ),
                          ),
                          const SizedBox(height: 8),
                          Row(
                            children: [
                              const Icon(Icons.speed, color: AppColors.success, size: 16),
                              const SizedBox(width: 6),
                              const Expanded(
                                child: Text(
                                  'Dashboard odometer captured',
                                  style: TextStyle(
                                    fontSize: 12,
                                    fontWeight: FontWeight.bold,
                                    color: AppColors.success,
                                  ),
                                ),
                              ),
                              TextButton.icon(
                                onPressed: _isCapturingOdometer ? null : _captureOdometerPhoto,
                                icon: const Icon(Icons.camera_alt, size: 14),
                                label: const Text('Retake', style: TextStyle(fontSize: 12)),
                              ),
                            ],
                          ),
                        ] else ...[
                          Row(
                            children: [
                              const Icon(Icons.speed_rounded, color: Colors.amber, size: 28),
                              const SizedBox(width: 10),
                              const Expanded(
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text(
                                      'Snap Dashboard Odometer (Live Camera)',
                                      style: TextStyle(fontWeight: FontWeight.bold, fontSize: 14),
                                    ),
                                    SizedBox(height: 2),
                                    Text(
                                      'Live camera only — shows total km meter on truck dashboard',
                                      style: TextStyle(fontSize: 11, color: Colors.black54),
                                    ),
                                  ],
                                ),
                              ),
                            ],
                          ),
                          const SizedBox(height: 10),
                          SizedBox(
                            width: double.infinity,
                            child: OutlinedButton.icon(
                              key: const Key('snap_odometer_button'),
                              onPressed: _isCapturingOdometer ? null : _captureOdometerPhoto,
                              icon: _isCapturingOdometer
                                  ? const SizedBox(
                                      width: 16,
                                      height: 16,
                                      child: CircularProgressIndicator(strokeWidth: 2),
                                    )
                                  : const Icon(Icons.camera_alt),
                              label: Text(
                                _isCapturingOdometer
                                    ? 'Opening Camera...'
                                    : 'Snap Dashboard Odometer (Live Camera)',
                              ),
                            ),
                          ),
                        ],
                      ],
                    ),
                  ),
                ),

              const SizedBox(height: 18),

              // Category Selector Dropdown
              DropdownButtonFormField<String>(
                initialValue: _category,
                isExpanded: true,
                decoration: const InputDecoration(labelText: 'Expense Category *', border: OutlineInputBorder()),
                items: const [
                  DropdownMenuItem(value: 'FUEL', child: Text('Fuel Fill (Diesel/CNG)')),
                  DropdownMenuItem(value: 'REPAIR', child: Text('Repairs & Workshop')),
                  DropdownMenuItem(value: 'TOLL', child: Text('Toll & FASTag')),
                  DropdownMenuItem(value: 'PARKING', child: Text('Parking Fee')),
                  DropdownMenuItem(value: 'FINE', child: Text('Traffic Fine / RTO Challan')),
                  DropdownMenuItem(value: 'FOOD_ALLOWANCE', child: Text('Daily Food / Bhatta Allowance')),
                  DropdownMenuItem(value: 'MISCELLANEOUS', child: Text('Miscellaneous Operational')),
                ],
                onChanged: (val) {
                  if (val != null) setState(() => _category = val);
                },
              ),
              const SizedBox(height: 14),

              // Claim Cost Amount
              TextFormField(
                controller: _amountController,
                decoration: const InputDecoration(
                  labelText: 'Claim Amount (₹) *',
                  prefixText: '₹ ',
                  border: OutlineInputBorder(),
                ),
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                validator: (val) {
                  if (val == null || val.isEmpty) {
                    return 'Claim amount is required';
                  }
                  final numVal = double.tryParse(val);
                  if (numVal == null || numVal <= 0) {
                    return 'Must be strictly greater than 0';
                  }
                  return null;
                },
              ),
              const SizedBox(height: 14),

              // ─── DYNAMIC CONDITIONAL FIELDS ──────────────────────

              // 1. FUEL FIELDS
              if (_category == 'FUEL') ...[
                Row(
                  children: [
                    Expanded(
                      flex: 3,
                      child: TextFormField(
                        controller: _litersController,
                        decoration: const InputDecoration(labelText: 'Volume (Litres) *', border: OutlineInputBorder()),
                        keyboardType: const TextInputType.numberWithOptions(decimal: true),
                        validator: (val) => val == null || val.isEmpty ? 'Volume is required' : null,
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      flex: 2,
                      child: DropdownButtonFormField<String>(
                        initialValue: _fuelType,
                        isExpanded: true,
                        decoration: const InputDecoration(labelText: 'Type', border: OutlineInputBorder()),
                        items: const [
                          DropdownMenuItem(value: 'DIESEL', child: Text('Diesel')),
                          DropdownMenuItem(value: 'PETROL', child: Text('Petrol')),
                          DropdownMenuItem(value: 'CNG', child: Text('CNG')),
                        ],
                        onChanged: (val) => setState(() => _fuelType = val ?? 'DIESEL'),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 12),
                if (_calculatedPricePerLiter != null)
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
                    decoration: BoxDecoration(
                      color: Colors.blue.withValues(alpha: 0.08),
                      borderRadius: BorderRadius.circular(8),
                      border: Border.all(color: Colors.blue.withValues(alpha: 0.2)),
                    ),
                    child: Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        const Flexible(
                          child: Text(
                            'Calculated Price / Litre:',
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(fontSize: 12, color: Colors.blueGrey),
                          ),
                        ),
                        const SizedBox(width: 8),
                        Text(
                          '₹${_calculatedPricePerLiter!.toStringAsFixed(2)} / L',
                          style: const TextStyle(fontWeight: FontWeight.bold, color: Colors.blue),
                        ),
                      ],
                    ),
                  ),
                const SizedBox(height: 12),
                TextFormField(
                  controller: _stationController,
                  decoration: const InputDecoration(
                    labelText: 'Fuel Station / Pump Name *',
                    border: OutlineInputBorder(),
                  ),
                  validator: (val) => val == null || val.isEmpty ? 'Fuel station location is required' : null,
                ),
                const SizedBox(height: 12),
                TextFormField(
                  key: const Key('manual_odometer_field'),
                  controller: _odometerController,
                  decoration: const InputDecoration(
                    labelText: 'Optional: Type km if meter is blurry',
                    hintText: 'Odometer (km)',
                    border: OutlineInputBorder(),
                  ),
                  keyboardType: TextInputType.number,
                ),
                const SizedBox(height: 8),
                CheckboxListTile(
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Full Tank Filled', style: TextStyle(fontSize: 13)),
                  value: _isFullTank,
                  onChanged: (val) => setState(() => _isFullTank = val ?? false),
                ),
              ],

              // 2. REPAIR FIELDS
              if (_category == 'REPAIR') ...[
                TextFormField(
                  controller: _workshopController,
                  decoration: const InputDecoration(
                    labelText: 'Workshop / Service Center *',
                    border: OutlineInputBorder(),
                  ),
                  validator: (val) => val == null || val.isEmpty ? 'Workshop name is required' : null,
                ),
                const SizedBox(height: 12),
                DropdownButtonFormField<String>(
                  initialValue: _repairType,
                  decoration: const InputDecoration(labelText: 'Repair Type', border: OutlineInputBorder()),
                  items: const [
                    DropdownMenuItem(value: 'ENGINE', child: Text('Engine & Transmission')),
                    DropdownMenuItem(value: 'BRAKES', child: Text('Brakes & Clutch')),
                    DropdownMenuItem(value: 'ELECTRICAL', child: Text('Electrical & Battery')),
                    DropdownMenuItem(value: 'BODY', child: Text('Body / Welding / Denting')),
                    DropdownMenuItem(value: 'GENERAL', child: Text('General Servicing / Lubrication')),
                  ],
                  onChanged: (val) => setState(() => _repairType = val ?? 'GENERAL'),
                ),
                const SizedBox(height: 12),
                TextFormField(
                  controller: _partsController,
                  decoration: const InputDecoration(
                    labelText: 'Parts Replaced / Work Done',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 12),
                TextFormField(
                  controller: _odometerController,
                  decoration: const InputDecoration(labelText: 'Vehicle Odometer (km)', border: OutlineInputBorder()),
                  keyboardType: TextInputType.number,
                ),
              ],

              // 3. TOLL FIELDS
              if (_category == 'TOLL') ...[
                TextFormField(
                  controller: _tollPlazaController,
                  decoration: const InputDecoration(
                    labelText: 'Toll Plaza Name / Location *',
                    border: OutlineInputBorder(),
                  ),
                  validator: (val) => val == null || val.isEmpty ? 'Toll plaza name is required' : null,
                ),
                const SizedBox(height: 12),
                TextFormField(
                  controller: _routeController,
                  decoration: const InputDecoration(
                    labelText: 'Highway / Route No. (e.g. NH-48)',
                    border: OutlineInputBorder(),
                  ),
                ),
              ],

              // 4. PARKING FIELDS
              if (_category == 'PARKING') ...[
                TextFormField(
                  controller: _parkingLocationController,
                  decoration: const InputDecoration(
                    labelText: 'Parking Facility / Depot *',
                    border: OutlineInputBorder(),
                  ),
                  validator: (val) => val == null || val.isEmpty ? 'Parking location is required' : null,
                ),
                const SizedBox(height: 12),
                TextFormField(
                  controller: _durationController,
                  decoration: const InputDecoration(labelText: 'Duration in Hours', border: OutlineInputBorder()),
                  keyboardType: TextInputType.number,
                ),
              ],

              // 5. FINE FIELDS
              if (_category == 'FINE') ...[
                DropdownButtonFormField<String>(
                  initialValue: _fineType,
                  decoration: const InputDecoration(labelText: 'Violation Type', border: OutlineInputBorder()),
                  items: const [
                    DropdownMenuItem(value: 'OVERLOADING', child: Text('Overloading')),
                    DropdownMenuItem(value: 'SPEEDING', child: Text('Speed Violation')),
                    DropdownMenuItem(value: 'DOCUMENTATION', child: Text('Missing Permit / Document')),
                    DropdownMenuItem(value: 'PARKING', child: Text('Unauthorized Parking')),
                    DropdownMenuItem(value: 'OTHER', child: Text('Other RTO Penalty')),
                  ],
                  onChanged: (val) => setState(() => _fineType = val ?? 'OVERLOADING'),
                ),
                const SizedBox(height: 12),
                TextFormField(
                  controller: _authorityController,
                  decoration: const InputDecoration(
                    labelText: 'Issuing Authority (State Police/RTO) *',
                    border: OutlineInputBorder(),
                  ),
                  validator: (val) => val == null || val.isEmpty ? 'Issuing authority is required' : null,
                ),
                const SizedBox(height: 12),
                TextFormField(
                  controller: _challanController,
                  decoration: const InputDecoration(
                    labelText: 'Challan / Citation Number',
                    border: OutlineInputBorder(),
                  ),
                ),
              ],

              // 6. FOOD & ALLOWANCE FIELDS
              if (_category == 'FOOD_ALLOWANCE') ...[
                TextFormField(
                  controller: _locationController,
                  decoration: const InputDecoration(labelText: 'Halt City / Location *', border: OutlineInputBorder()),
                  validator: (val) => val == null || val.isEmpty ? 'Location is required' : null,
                ),
                const SizedBox(height: 12),
                TextFormField(
                  controller: _daysController,
                  decoration: const InputDecoration(labelText: 'Number of Days', border: OutlineInputBorder()),
                  keyboardType: TextInputType.number,
                ),
              ],

              // 7. MISCELLANEOUS / GENERAL DESCRIPTION
              const SizedBox(height: 14),
              TextFormField(
                controller: _descriptionController,
                decoration: const InputDecoration(
                  labelText: 'Remarks / Additional Notes',
                  border: OutlineInputBorder(),
                  helperText: 'Add details for fleet manager approval',
                ),
                maxLines: 2,
              ),
              const SizedBox(height: 24),

              // Submit Button
              SizedBox(
                width: double.infinity,
                height: 50,
                child: ElevatedButton(
                  onPressed: _isSubmitting ? null : _submitExpense,
                  style: ElevatedButton.styleFrom(
                    backgroundColor: AppColors.primary,
                    foregroundColor: Colors.white,
                    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
                  ),
                  child: _isSubmitting
                      ? const CircularProgressIndicator(color: Colors.white)
                      : const Text('SUBMIT EXPENSE CLAIM', style: TextStyle(fontSize: 15, fontWeight: FontWeight.bold)),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
