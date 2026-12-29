import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:image_picker/image_picker.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../../../core/config/theme/app_colors.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/services/location_service.dart';
import '../../../../core/widgets/vahan_widgets.dart';
import '../../../dashboard/presentation/providers/dashboard_providers.dart';
import '../../data/trip_repository.dart';
import '../providers/trip_providers.dart';

class TripDetailScreen extends ConsumerStatefulWidget {
  const TripDetailScreen({super.key, required this.tripId});
  final int tripId;

  @override
  ConsumerState<TripDetailScreen> createState() => _TripDetailScreenState();
}

class _TripDetailScreenState extends ConsumerState<TripDetailScreen> {
  bool _isLoading = false;

  void _refreshTrip() {
    ref.invalidate(singleTripProvider(widget.tripId.toString()));
    ref.invalidate(todayTripsProvider);
    ref.invalidate(tripHistoryProvider);
  }

  Future<void> _runAction(
    Future<void> Function() action, {
    String? successMessage,
  }) async {
    setState(() => _isLoading = true);
    try {
      await action();
      _refreshTrip();
      if (mounted && successMessage != null) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(successMessage),
            backgroundColor: AppColors.success,
          ),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(extractErrorMessage(e)),
            backgroundColor: AppColors.error,
          ),
        );
      }
    } finally {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  Future<void> _startTripWithSelfie() async {
    final picker = ImagePicker();
    final image = await picker.pickImage(
      source: ImageSource.camera,
      preferredCameraDevice: CameraDevice.front,
      imageQuality: 75,
    );
    if (image == null || !mounted) return;

    await _runAction(() async {
      final repo = ref.read(tripRepositoryProvider);
      await repo.uploadTripStartSelfie(widget.tripId, File(image.path));
      final startedTrip = await repo.startTrip(widget.tripId);
      final rawVid = startedTrip['vehicle_id'];
      final vehicleId = rawVid is int ? rawVid : int.tryParse(rawVid?.toString() ?? '');
      await LocationService.setActiveTripContext(
        tripId: startedTrip['trip_id']?.toString() ?? widget.tripId.toString(),
        vehicleId: vehicleId,
      );
      if (mounted) {
        context.push('/trip/${widget.tripId}/active');
      }
    }, successMessage: 'Trip started with selfie verification.');
  }

  Future<void> _showDelaySheet() async {
    final reasonCtrl = TextEditingController();
    final minsCtrl = TextEditingController(text: '30');
    bool saving = false;

    await VahanBottomSheet.show(
      context,
      title: 'Report Trip Delay',
      subtitle: 'Notify dispatch operations with reason and estimated delay.',
      child: StatefulBuilder(
        builder: (ctx, setSheet) => Column(
          children: [
            TextField(
              controller: reasonCtrl,
              maxLines: 2,
              decoration: const InputDecoration(
                labelText: 'Delay Reason *',
                hintText:
                    'e.g. Heavy fog, border checkpost queue, loading wait',
              ),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: minsCtrl,
              keyboardType: TextInputType.number,
              decoration: const InputDecoration(
                labelText: 'Estimated Delay (minutes)',
              ),
            ),
            const SizedBox(height: 16),
            PrimaryButton(
              label: 'Submit Delay Notice',
              isLoading: saving,
              onPressed: () async {
                if (reasonCtrl.text.trim().isEmpty) return;
                setSheet(() => saving = true);
                try {
                  await ref
                      .read(tripRepositoryProvider)
                      .delayTrip(
                    widget.tripId,
                    reason: reasonCtrl.text.trim(),
                        estimatedDelayMinutes: int.tryParse(
                          minsCtrl.text.trim(),
                        ),
                  );
                  if (ctx.mounted) Navigator.pop(ctx);
                  _refreshTrip();
                } catch (e) {
                  setSheet(() => saving = false);
                  if (mounted) {
                    ScaffoldMessenger.of(context).showSnackBar(
                      SnackBar(
                        content: Text(extractErrorMessage(e)),
                        backgroundColor: AppColors.error,
                      ),
                    );
                  }
                }
              },
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _completeTrip() async {
    final confirmed = await ConfirmationDialog.show(
      context,
      title: 'Complete Trip?',
      message:
          'Ensure cargo is delivered and Proof of Delivery (POD) is submitted before completing this trip.',
      confirmLabel: 'Complete Trip',
    );
    if (!confirmed || !mounted) return;
    await _runAction(
      () async {
        await ref.read(tripRepositoryProvider).completeTrip(widget.tripId);
        await LocationService.setActiveTripContext(tripId: null, vehicleId: null);
      },
      successMessage: 'Trip marked as COMPLETED.',
    );
  }

  Future<void> _launchTurnByTurn(
    double originLat,
    double originLng,
    double destLat,
    double destLng,
  ) async {
    final uri = Uri.https('www.google.com', '/maps/dir/', {
      'api': '1',
      'origin': '$originLat,$originLng',
      'destination': '$destLat,$destLng',
      'travelmode': 'driving',
    });
    if (await canLaunchUrl(uri)) {
      await launchUrl(uri, mode: LaunchMode.externalApplication);
    } else if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Could not open external navigation app')),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final tripAsync = ref.watch(singleTripProvider(widget.tripId.toString()));

    return Scaffold(
      appBar: VahanAppHeader(
        title: 'Trip #${widget.tripId}',
        showBack: true,
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh_rounded),
            onPressed: _refreshTrip,
          ),
        ],
      ),
      body: tripAsync.when(
        loading: () => const LoadingState(message: 'Loading trip details...'),
        error: (err, _) => ErrorState(
          message: err.toString().replaceFirst('Exception: ', ''),
          onRetry: _refreshTrip,
        ),
        data: (trip) {
          final status = (trip['status'] ?? 'CREATED').toString().toUpperCase();
          final canAccept = status == 'CREATED' || status == 'ASSIGNED';
          final canStart =
              status == 'CREATED' ||
              status == 'ASSIGNED' ||
              status == 'ACCEPTED';
          final isInProgress = status == 'IN_PROGRESS';
          final isPausedOrDelayed =
              status == 'PAUSED' ||
              status == 'DELAYED' ||
              status == 'ON_HOLD' ||
              status == 'OBSTRUCTION_REPORTED';
          final isFinished = status == 'COMPLETED' || status == 'CANCELLED';

          final destLat = (trip['destination_lat'] as num?)?.toDouble();
          final destLng = (trip['destination_lng'] as num?)?.toDouble();
          final originLat = (trip['origin_lat'] as num?)?.toDouble();
          final originLng = (trip['origin_lng'] as num?)?.toDouble();
          final hasTripCoordinates =
              originLat != null &&
              originLng != null &&
              destLat != null &&
              destLng != null &&
              originLat >= -90 &&
              originLat <= 90 &&
              destLat >= -90 &&
              destLat <= 90 &&
              originLng >= -180 &&
              originLng <= 180 &&
              destLng >= -180 &&
              destLng <= 180;

          return Stack(
            children: [
              ListView(
                padding: const EdgeInsets.fromLTRB(16, 12, 16, 32),
                children: [
                  InformationCard(
                    gradient: AppColors.softGreenGradient,
                    borderColor: AppColors.mintBorder,
                    margin: const EdgeInsets.only(bottom: 14),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          mainAxisAlignment: MainAxisAlignment.spaceBetween,
                          children: [
                            Text(
                              trip['trip_id']?.toString() ??
                                  'TRIP-${widget.tripId}',
                              style: const TextStyle(
                                fontSize: 17,
                                fontWeight: FontWeight.w800,
                                color: AppColors.primaryDark,
                              ),
                            ),
                            StatusBadge.fromStatus(status),
                          ],
                        ),
                        const SizedBox(height: 12),
                        _RoutePoint(
                          icon: Icons.radio_button_checked,
                          color: AppColors.primary,
                          label: 'Pickup',
                          value:
                              trip['origin_location']?.toString() ??
                              'Not specified',
                        ),
                        const SizedBox(height: 10),
                        _RoutePoint(
                          icon: Icons.location_on_rounded,
                          color: AppColors.error,
                          label: 'Destination',
                          value:
                              trip['destination_location']?.toString() ??
                              'Not specified',
                        ),
                        const Divider(height: 22),
                        Row(
                          mainAxisAlignment: MainAxisAlignment.spaceBetween,
                          children: [
                            _StatCol(
                              label: 'Distance',
                              value: trip['actual_distance'] != null
                                  ? '${trip['actual_distance']} km'
                                  : '${trip['route_distance_km'] ?? trip['planned_distance'] ?? '--'} km',
                            ),
                            _StatCol(
                              label: 'Est. Time',
                              value: trip['eta_minutes'] != null
                                  ? '${trip['eta_minutes']} min'
                                  : (trip['route_duration_hours'] != null
                                      ? '${((trip['route_duration_hours'] as num) * 60).round()} min'
                                      : '--'),
                            ),
                            _StatCol(
                              label: 'Toll Est.',
                              value: trip['route_toll_estimate'] != null
                                  ? '₹${trip['route_toll_estimate']}'
                                  : 'N/A',
                            ),
                          ],
                        ),
                      ],
                    ),
                  ),
                  if (trip['customer_name'] != null ||
                      trip['receiver_name'] != null)
                    InformationCard(
                      margin: const EdgeInsets.only(bottom: 14),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Text(
                            'Consignee & Receiver',
                            style: TextStyle(
                              fontWeight: FontWeight.w700,
                              fontSize: 15,
                            ),
                          ),
                          const SizedBox(height: 8),
                          if (trip['customer_name'] != null)
                            Text(
                              'Customer: ${trip['customer_name']}',
                              style: const TextStyle(
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                          if (trip['receiver_name'] != null)
                            Text('Receiver: ${trip['receiver_name']}'),
                          if (trip['receiver_phone'] != null)
                            Text('Phone: ${trip['receiver_phone']}'),
                          if (trip['instructions'] != null &&
                              trip['instructions'].toString().isNotEmpty) ...[
                            const SizedBox(height: 6),
                            Text(
                              'Instructions: ${trip['instructions']}',
                              style: const TextStyle(
                                color: AppColors.coolGray,
                                fontSize: 13,
                              ),
                            ),
                          ],
                          const SizedBox(height: 10),
                          Row(
                            children: [
                              if (trip['receiver_phone'] != null)
                                Expanded(
                                  child: SecondaryButton(
                                    label: 'Call Receiver',
                                    icon: Icons.phone_outlined,
                                    onPressed: () async {
                                      final url = Uri.parse(
                                        'tel:${trip['receiver_phone']}',
                                      );
                                      if (await canLaunchUrl(url)) {
                                        await launchUrl(url);
                                      }
                                    },
                                  ),
                                ),
                              if (trip['receiver_phone'] != null &&
                                  destLat != null &&
                                  destLng != null)
                                const SizedBox(width: 10),
                              if (hasTripCoordinates)
                                Expanded(
                                  child: SecondaryButton(
                                    label: 'Navigate',
                                    icon: Icons.directions_rounded,
                                    onPressed: () => _launchTurnByTurn(
                                      originLat,
                                      originLng,
                                      destLat,
                                      destLng,
                                    ),
                                  ),
                                ),
                            ],
                          ),
                        ],
                      ),
                    ),
                  if (canAccept) ...[
                    SecondaryButton(
                      label: 'Accept Trip Assignment',
                      icon: Icons.check_circle_outline_rounded,
                      onPressed: () => _runAction(
                        () => ref
                            .read(tripRepositoryProvider)
                            .acceptTrip(widget.tripId),
                        successMessage: 'Trip accepted!',
                      ),
                    ),
                    const SizedBox(height: 10),
                  ],
                  if (canStart)
                    PrimaryButton(
                      label: 'Start Trip (With Selfie)',
                      icon: Icons.camera_alt_rounded,
                      onPressed: _startTripWithSelfie,
                    ),
                  if (isInProgress) ...[
                    PrimaryButton(
                      label: 'Open Live Navigation',
                      icon: Icons.navigation_rounded,
                      onPressed: () =>
                          context.push('/trip/${widget.tripId}/active'),
                    ),
                    const SizedBox(height: 10),
                    Row(
                      children: [
                        Expanded(
                          child: SecondaryButton(
                            label: 'Pause',
                            icon: Icons.pause_circle_outline_rounded,
                            onPressed: () => _runAction(
                              () => ref
                                  .read(tripRepositoryProvider)
                                  .pauseTrip(widget.tripId),
                              successMessage: 'Trip paused.',
                            ),
                          ),
                        ),
                        const SizedBox(width: 10),
                        Expanded(
                          child: SecondaryButton(
                            label: 'Report Delay',
                            icon: Icons.schedule_rounded,
                            color: AppColors.warning,
                            onPressed: _showDelaySheet,
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 10),
                    Row(
                      children: [
                        Expanded(
                          child: SecondaryButton(
                            label: 'Capture POD',
                            icon: Icons.assignment_turned_in_outlined,
                            onPressed: () =>
                                context.push('/pod/${widget.tripId}'),
                          ),
                        ),
                        const SizedBox(width: 10),
                        Expanded(
                          child: PrimaryButton(
                            label: 'Complete Trip',
                            backgroundColor: AppColors.primaryDark,
                            onPressed: _completeTrip,
                          ),
                        ),
                      ],
                    ),
                  ],
                  if (isPausedOrDelayed) ...[
                    PrimaryButton(
                      label: 'Resume Trip',
                      icon: Icons.play_arrow_rounded,
                      onPressed: () => _runAction(
                        () => ref
                            .read(tripRepositoryProvider)
                            .resumeTrip(widget.tripId),
                        successMessage: 'Trip resumed.',
                      ),
                    ),
                    const SizedBox(height: 10),
                    SecondaryButton(
                      label: 'Open Live Navigation',
                      icon: Icons.navigation_rounded,
                      onPressed: () =>
                          context.push('/trip/${widget.tripId}/active'),
                    ),
                  ],
                  if (isFinished)
                    InformationCard(
                      child: Row(
                        children: [
                          Icon(
                            status == 'COMPLETED'
                                ? Icons.verified_rounded
                                : Icons.cancel_outlined,
                            color: status == 'COMPLETED'
                                ? AppColors.success
                                : AppColors.error,
                          ),
                          const SizedBox(width: 10),
                          Expanded(
                            child: Text(
                              status == 'COMPLETED'
                                  ? 'Trip completed. Proof of delivery & distance recorded.'
                                  : 'This trip has been cancelled.',
                              style: const TextStyle(
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                ],
              ),
              if (_isLoading)
                Container(
                  color: Colors.black38,
                  child: const LoadingState(message: 'Updating trip status...'),
                ),
            ],
          );
        },
      ),
    );
  }
}

class _RoutePoint extends StatelessWidget {
  const _RoutePoint({
    required this.icon,
    required this.color,
    required this.label,
    required this.value,
  });
  final IconData icon;
  final Color color;
  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(icon, color: color, size: 18),
        const SizedBox(width: 10),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                label,
                style: const TextStyle(
                  fontSize: 11.5,
                  color: AppColors.coolGray,
                ),
              ),
              Text(
                value,
                style: const TextStyle(
                  fontSize: 14,
                  fontWeight: FontWeight.w700,
                  color: AppColors.ink,
                ),
              ),
            ],
          ),
        ),
      ],
    );
  }
}

class _StatCol extends StatelessWidget {
  const _StatCol({required this.label, required this.value});
  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          label,
          style: const TextStyle(fontSize: 11.5, color: AppColors.coolGray),
        ),
        const SizedBox(height: 2),
        Text(
          value,
          style: const TextStyle(
            fontWeight: FontWeight.w800,
            fontSize: 14.5,
            color: AppColors.ink,
          ),
        ),
      ],
    );
  }
}
