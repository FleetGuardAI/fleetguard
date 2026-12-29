import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/widgets/vahan_components.dart';
import '../../../fleet/presentation/providers/fleet_provider.dart';
import '../../data/trip_intelligence_models.dart';
import '../../data/trip_intelligence_repository.dart';
import '../../data/trip_repository.dart';
import '../providers/trip_provider.dart';
import '../widgets/pre_trip_decision_card.dart';

class CreateTripScreen extends ConsumerStatefulWidget {
  const CreateTripScreen({super.key});

  @override
  ConsumerState<CreateTripScreen> createState() => _CreateTripScreenState();
}

class _CreateTripScreenState extends ConsumerState<CreateTripScreen> {
  final _formKey = GlobalKey<FormState>();
  final _originCtrl = TextEditingController();
  final _destCtrl = TextEditingController();
  final _customerNameCtrl = TextEditingController();
  final _customerPhoneCtrl = TextEditingController();
  final _revenueCtrl = TextEditingController();
  final _weightCtrl = TextEditingController();
  final _distanceCtrl = TextEditingController();
  final _instructionsCtrl = TextEditingController();

  double? _originLat;
  double? _originLng;
  String? _originPlaceId;
  String? _originAddress;
  double? _destLat;
  double? _destLng;
  String? _destPlaceId;
  String? _destAddress;
  List<Map<String, dynamic>> _originSuggestions = [];
  List<Map<String, dynamic>> _destSuggestions = [];
  String? _originLookupError;
  String? _destLookupError;
  bool _suppressOriginSearch = false;
  bool _suppressDestSearch = false;
  Timer? _debounce;

  int? _vehicleId;
  int? _driverId;
  String _cargoCategory = 'GENERAL';
  DateTime _pickupTime = DateTime.now().add(const Duration(hours: 1));
  DateTime _deliveryTime = DateTime.now().add(const Duration(hours: 24));

  bool _evaluating = false;
  bool _submitting = false;
  PreTripIntelligenceResponse? _intelEval;

  @override
  void dispose() {
    _debounce?.cancel();
    _originCtrl.dispose();
    _destCtrl.dispose();
    _customerNameCtrl.dispose();
    _customerPhoneCtrl.dispose();
    _revenueCtrl.dispose();
    _weightCtrl.dispose();
    _distanceCtrl.dispose();
    _instructionsCtrl.dispose();
    super.dispose();
  }

  bool _hasValidCoord(double? lat, double? lng) {
    if (lat == null || lng == null || !lat.isFinite || !lng.isFinite) {
      return false;
    }
    if (lat < -90 || lat > 90 || lng < -180 || lng > 180) return false;
    if (lat.abs() < 1e-6 && lng.abs() < 1e-6) return false;
    return true;
  }

  void _onLocationTextChanged(String query, bool isOrigin) {
    if (isOrigin && _suppressOriginSearch) {
      _suppressOriginSearch = false;
      return;
    }
    if (!isOrigin && _suppressDestSearch) {
      _suppressDestSearch = false;
      return;
    }

    setState(() {
      if (isOrigin) {
        _originLat = null;
        _originLng = null;
        _originPlaceId = null;
        _originAddress = null;
        _originLookupError = null;
      } else {
        _destLat = null;
        _destLng = null;
        _destPlaceId = null;
        _destAddress = null;
        _destLookupError = null;
      }
    });
    _searchPlaces(query, isOrigin);
  }

  void _searchPlaces(String query, bool isOrigin) {
    _debounce?.cancel();
    if (query.trim().length < 2) {
      setState(() {
        if (isOrigin) {
          _originSuggestions = [];
          _originLookupError = null;
        } else {
          _destSuggestions = [];
          _destLookupError = null;
        }
      });
      return;
    }
    _debounce = Timer(const Duration(milliseconds: 350), () async {
      try {
        final items =
            await ref.read(ownerTripRepositoryProvider).autocompleteLocation(query);
        if (!mounted) return;
        setState(() {
          if (isOrigin) {
            _originSuggestions = items;
            _originLookupError = null;
          } else {
            _destSuggestions = items;
            _destLookupError = null;
          }
        });
      } catch (e) {
        if (!mounted) return;
        final msg = e is ApiException ? e.message : ApiException.fromDio(e).message;
        setState(() {
          if (isOrigin) {
            _originSuggestions = [];
            _originLookupError = msg;
          } else {
            _destSuggestions = [];
            _destLookupError = msg;
          }
        });
      }
    });
  }

  Future<void> _selectPlace(Map<String, dynamic> place, bool isOrigin) async {
    final placeId = place['place_id']?.toString();
    final desc = place['description']?.toString() ?? '';
    if (isOrigin) {
      _suppressOriginSearch = true;
      _originCtrl.text = desc;
      setState(() {
        _originSuggestions = [];
        _originLookupError = null;
        _originLat = null;
        _originLng = null;
        _originPlaceId = null;
        _originAddress = null;
      });
    } else {
      _suppressDestSearch = true;
      _destCtrl.text = desc;
      setState(() {
        _destSuggestions = [];
        _destLookupError = null;
        _destLat = null;
        _destLng = null;
        _destPlaceId = null;
        _destAddress = null;
      });
    }

    if (placeId == null || placeId.isEmpty) {
      setState(() {
        if (isOrigin) {
          _originLookupError = 'Selected suggestion has no valid Place ID.';
        } else {
          _destLookupError = 'Selected suggestion has no valid Place ID.';
        }
      });
      return;
    }

    try {
      final det =
          await ref.read(ownerTripRepositoryProvider).getLocationDetails(placeId);
      if (!mounted) return;
      final lat = (det?['lat'] as num?)?.toDouble();
      final lng = (det?['lng'] as num?)?.toDouble();
      if (det == null || !_hasValidCoord(lat, lng)) {
        setState(() {
          if (isOrigin) {
            _originLookupError = 'Could not resolve valid coordinates for origin.';
          } else {
            _destLookupError = 'Could not resolve valid coordinates for destination.';
          }
        });
        return;
      }

      setState(() {
        if (isOrigin) {
          _originLat = lat;
          _originLng = lng;
          _originPlaceId = det['place_id']?.toString() ?? placeId;
          _originAddress = det['formatted_address']?.toString() ?? desc;
          _originLookupError = null;
        } else {
          _destLat = lat;
          _destLng = lng;
          _destPlaceId = det['place_id']?.toString() ?? placeId;
          _destAddress = det['formatted_address']?.toString() ?? desc;
          _destLookupError = null;
        }
      });
    } catch (e) {
      if (!mounted) return;
      final msg = e is ApiException ? e.message : ApiException.fromDio(e).message;
      setState(() {
        if (isOrigin) {
          _originLat = null;
          _originLng = null;
          _originLookupError = msg;
        } else {
          _destLat = null;
          _destLng = null;
          _destLookupError = msg;
        }
      });
    }
  }

  Future<void> _evaluatePreTrip() async {
    if (_originCtrl.text.trim().isEmpty || _destCtrl.text.trim().isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Enter Origin and Destination first')),
      );
      return;
    }
    if (!_hasValidCoord(_originLat, _originLng) ||
        !_hasValidCoord(_destLat, _destLng)) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Pick valid origin and destination suggestions from the dropdown.'),
        ),
      );
      return;
    }
    setState(() => _evaluating = true);
    try {
      final resp =
          await ref.read(tripIntelligenceRepositoryProvider).evaluateTripIntelligence({
        'origin_location': _originCtrl.text.trim(),
        'destination_location': _destCtrl.text.trim(),
        'origin_lat': _originLat,
        'origin_lng': _originLng,
        'destination_lat': _destLat,
        'destination_lng': _destLng,
        if (_vehicleId != null) 'vehicle_id': _vehicleId,
        if (_driverId != null) 'driver_id': _driverId,
        if (double.tryParse(_revenueCtrl.text.trim()) != null)
          'revenue': double.parse(_revenueCtrl.text.trim()),
        if (double.tryParse(_distanceCtrl.text.trim()) != null)
          'planned_distance': double.parse(_distanceCtrl.text.trim()),
      });
      if (mounted) setState(() => _intelEval = resp);
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(ApiException.fromDio(e).message),
            backgroundColor: AppColors.warning,
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _evaluating = false);
    }
  }

  Future<void> _submitTrip() async {
    if (!(_formKey.currentState?.validate() ?? false)) return;
    if (!_hasValidCoord(_originLat, _originLng) ||
        !_hasValidCoord(_destLat, _destLng)) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Please select valid Origin and Destination suggestions so GPS coordinates are set.'),
          backgroundColor: AppColors.error,
        ),
      );
      return;
    }
    if (_submitting) return;

    setState(() => _submitting = true);
    try {
      final payload = <String, dynamic>{
        'origin_location': _originCtrl.text.trim(),
        'destination_location': _destCtrl.text.trim(),
        'origin_lat': _originLat,
        'origin_lng': _originLng,
        if (_originPlaceId != null) 'origin_place_id': _originPlaceId,
        if (_originAddress != null) 'origin_address': _originAddress,
        'destination_lat': _destLat,
        'destination_lng': _destLng,
        if (_destPlaceId != null) 'destination_place_id': _destPlaceId,
        if (_destAddress != null) 'destination_address': _destAddress,
        if (_vehicleId != null) 'vehicle_id': _vehicleId,
        if (_driverId != null) 'driver_id': _driverId,
        if (_customerNameCtrl.text.trim().isNotEmpty)
          'customer_name': _customerNameCtrl.text.trim(),
        if (_customerPhoneCtrl.text.trim().isNotEmpty)
          'customer_phone': _customerPhoneCtrl.text.trim(),
        if (double.tryParse(_revenueCtrl.text.trim()) != null)
          'revenue': double.parse(_revenueCtrl.text.trim()),
        if (double.tryParse(_weightCtrl.text.trim()) != null)
          'cargo_weight': double.parse(_weightCtrl.text.trim()),
        if (double.tryParse(_distanceCtrl.text.trim()) != null)
          'planned_distance': double.parse(_distanceCtrl.text.trim()),
        'cargo_category': _cargoCategory,
        'planned_start_time': _pickupTime.toUtc().toIso8601String(),
        'planned_end_time': _deliveryTime.toUtc().toIso8601String(),
        if (_instructionsCtrl.text.trim().isNotEmpty)
          'instructions': _instructionsCtrl.text.trim(),
      };

      await ref.read(ownerTripRepositoryProvider).createTrip(payload);
      ref.invalidate(fleetTripsProvider);
      if (mounted) {
        Navigator.of(context).pop();
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Trip created & synchronized across fleet'),
          ),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(ApiException.fromDio(e).message),
            backgroundColor: AppColors.error,
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _submitting = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final vehiclesAsync = ref.watch(vehiclesProvider);
    final driversAsync = ref.watch(driversProvider);

    return Scaffold(
      appBar: AppBar(title: const Text('Create & Dispatch Trip')),
      body: Form(
        key: _formKey,
        child: ListView(
          padding: const EdgeInsets.fromLTRB(16, 14, 16, 40),
          children: [
            VahanCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text('Route & Schedule',
                      style: Theme.of(context).textTheme.titleMedium),
                  const SizedBox(height: 12),
                  TextFormField(
                    controller: _originCtrl,
                    decoration: const InputDecoration(
                      labelText: 'Origin City / Loading Point *',
                      prefixIcon: Icon(Icons.my_location_rounded),
                    ),
                    onChanged: (v) => _onLocationTextChanged(v, true),
                    validator: (v) {
                      if (v == null || v.trim().isEmpty) {
                        return 'Origin location required';
                      }
                      if (!_hasValidCoord(_originLat, _originLng)) {
                        return 'Select an origin suggestion to resolve coordinates';
                      }
                      return null;
                    },
                  ),
                  if (_originLookupError != null)
                    Padding(
                      padding: const EdgeInsets.only(top: 6),
                      child: Text(
                        _originLookupError!,
                        style: const TextStyle(color: AppColors.error, fontSize: 12),
                      ),
                    ),
                  if (_originSuggestions.isNotEmpty)
                    _SuggestionsBox(
                      items: _originSuggestions,
                      onPick: (p) => _selectPlace(p, true),
                    ),
                  const SizedBox(height: 12),
                  TextFormField(
                    controller: _destCtrl,
                    decoration: const InputDecoration(
                      labelText: 'Destination City / Unloading Point *',
                      prefixIcon: Icon(Icons.location_on_outlined),
                    ),
                    onChanged: (v) => _onLocationTextChanged(v, false),
                    validator: (v) {
                      if (v == null || v.trim().isEmpty) {
                        return 'Destination location required';
                      }
                      if (!_hasValidCoord(_destLat, _destLng)) {
                        return 'Select a destination suggestion to resolve coordinates';
                      }
                      return null;
                    },
                  ),
                  if (_destLookupError != null)
                    Padding(
                      padding: const EdgeInsets.only(top: 6),
                      child: Text(
                        _destLookupError!,
                        style: const TextStyle(color: AppColors.error, fontSize: 12),
                      ),
                    ),
                  if (_destSuggestions.isNotEmpty)
                    _SuggestionsBox(
                      items: _destSuggestions,
                      onPick: (p) => _selectPlace(p, false),
                    ),
                  const SizedBox(height: 12),
                  Row(
                    children: [
                      Expanded(
                        child: TextFormField(
                          controller: _revenueCtrl,
                          keyboardType: TextInputType.number,
                          decoration: const InputDecoration(
                            labelText: 'Freight Revenue (₹)',
                          ),
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: TextFormField(
                          controller: _distanceCtrl,
                          keyboardType: TextInputType.number,
                          decoration: const InputDecoration(
                            labelText: 'Planned Dist (km)',
                          ),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 12),
                  Row(
                    children: [
                      Expanded(
                        child: OutlinedButton.icon(
                          icon: const Icon(Icons.schedule, size: 16),
                          label: Text(
                            'Pickup: ${_pickupTime.day}/${_pickupTime.month} ${_pickupTime.hour}:${_pickupTime.minute.toString().padLeft(2, '0')}',
                            style: const TextStyle(fontSize: 12),
                          ),
                          onPressed: () async {
                            final d = await showDatePicker(
                              context: context,
                              initialDate: _pickupTime,
                              firstDate: DateTime.now()
                                  .subtract(const Duration(days: 1)),
                              lastDate: DateTime.now()
                                  .add(const Duration(days: 365)),
                            );
                            if (d != null) {
                              setState(() {
                                _pickupTime = DateTime(
                                  d.year,
                                  d.month,
                                  d.day,
                                  _pickupTime.hour,
                                  _pickupTime.minute,
                                );
                              });
                            }
                          },
                        ),
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: OutlinedButton.icon(
                          icon: const Icon(Icons.event_available, size: 16),
                          label: Text(
                            'ETA: ${_deliveryTime.day}/${_deliveryTime.month}',
                            style: const TextStyle(fontSize: 12),
                          ),
                          onPressed: () async {
                            final d = await showDatePicker(
                              context: context,
                              initialDate: _deliveryTime,
                              firstDate: _pickupTime,
                              lastDate: DateTime.now()
                                  .add(const Duration(days: 365)),
                            );
                            if (d != null) {
                              setState(() {
                                _deliveryTime = DateTime(
                                  d.year,
                                  d.month,
                                  d.day,
                                  _deliveryTime.hour,
                                  _deliveryTime.minute,
                                );
                              });
                            }
                          },
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
            const SizedBox(height: 14),

            VahanCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text('Asset Allocation & Customer',
                      style: Theme.of(context).textTheme.titleMedium),
                  const SizedBox(height: 12),
                  vehiclesAsync.when(
                    loading: () => const LinearProgressIndicator(),
                    error: (_, __) => const Text('Unable to load vehicles'),
                    data: (vehicles) => DropdownButtonFormField<int?>(
                      value: _vehicleId,
                      decoration: const InputDecoration(
                        labelText: 'Assign Vehicle (Optional)',
                      ),
                      items: [
                        const DropdownMenuItem<int?>(
                          value: null,
                          child: Text('Assign Later (Draft)'),
                        ),
                        ...vehicles
                            .where((v) => v.status.toUpperCase() == 'ACTIVE')
                            .map((v) => DropdownMenuItem<int?>(
                                  value: v.id,
                                  child: Text('${v.licensePlate} (${v.make})'),
                                )),
                      ],
                      onChanged: (v) => setState(() => _vehicleId = v),
                    ),
                  ),
                  const SizedBox(height: 12),
                  driversAsync.when(
                    loading: () => const LinearProgressIndicator(),
                    error: (_, __) => const Text('Unable to load drivers'),
                    data: (drivers) => DropdownButtonFormField<int?>(
                      value: _driverId,
                      decoration: const InputDecoration(
                        labelText: 'Assign Verified Driver (Optional)',
                      ),
                      items: [
                        const DropdownMenuItem<int?>(
                          value: null,
                          child: Text('Assign Later'),
                        ),
                        ...drivers
                            .where((d) => d.status.toUpperCase() == 'ACTIVE')
                            .map((d) => DropdownMenuItem<int?>(
                                  value: d.id,
                                  child: Text('${d.name} (${d.phoneNumber})'),
                                )),
                      ],
                      onChanged: (v) => setState(() => _driverId = v),
                    ),
                  ),
                  const SizedBox(height: 12),
                  TextFormField(
                    controller: _customerNameCtrl,
                    decoration: const InputDecoration(labelText: 'Customer Name'),
                  ),
                  const SizedBox(height: 12),
                  Row(
                    children: [
                      Expanded(
                        child: TextFormField(
                          controller: _weightCtrl,
                          keyboardType: TextInputType.number,
                          decoration: const InputDecoration(
                              labelText: 'Cargo Weight (Tonnes)'),
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: DropdownButtonFormField<String>(
                          value: _cargoCategory,
                          decoration:
                              const InputDecoration(labelText: 'Cargo Category'),
                          items: ['GENERAL', 'PERISHABLE', 'HAZARDOUS', 'LIQUID', 'BULK']
                              .map((c) => DropdownMenuItem(value: c, child: Text(c)))
                              .toList(),
                          onChanged: (v) =>
                              setState(() => _cargoCategory = v ?? 'GENERAL'),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 12),
                  TextFormField(
                    controller: _instructionsCtrl,
                    maxLines: 2,
                    decoration: const InputDecoration(
                      labelText: 'Driver Dispatch Instructions',
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 14),

            if (_intelEval != null) ...[
              PreTripDecisionCard(data: _intelEval!),
              const SizedBox(height: 14),
            ],

            Row(
              children: [
                Expanded(
                  child: OutlinedButton.icon(
                    onPressed: _evaluating ? null : _evaluatePreTrip,
                    icon: _evaluating
                        ? const SizedBox(
                            width: 16,
                            height: 16,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : const Icon(Icons.analytics_outlined),
                    label: const Text('Evaluate Trip Profit'),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: ElevatedButton.icon(
                    onPressed: _submitting ? null : _submitTrip,
                    icon: _submitting
                        ? const SizedBox(
                            width: 16,
                            height: 16,
                            child: CircularProgressIndicator(
                                strokeWidth: 2, color: Colors.white),
                          )
                        : const Icon(Icons.send_rounded),
                    label: Text(_driverId != null ? 'Dispatch Trip' : 'Create Trip'),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _SuggestionsBox extends StatelessWidget {
  final List<Map<String, dynamic>> items;
  final ValueChanged<Map<String, dynamic>> onPick;

  const _SuggestionsBox({required this.items, required this.onPick});

  @override
  Widget build(BuildContext context) {
    return Container(
      margin: const EdgeInsets.only(top: 4),
      decoration: BoxDecoration(
        color: AppColors.lightSurface,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: AppColors.lightBorder),
      ),
      child: Column(
        children: items
            .take(4)
            .map(
              (item) => ListTile(
                dense: true,
                leading: const Icon(Icons.place_outlined, size: 18),
                title: Text(
                  item['description']?.toString() ?? '',
                  style: const TextStyle(fontSize: 13),
                ),
                onTap: () => onPick(item),
              ),
            )
            .toList(),
      ),
    );
  }
}
