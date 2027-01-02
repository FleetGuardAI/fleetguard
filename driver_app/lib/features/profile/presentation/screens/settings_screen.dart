import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../../core/config/app_config.dart';
import '../../../../core/config/theme/app_colors.dart';
import '../../../../core/services/location_service.dart';
import '../../../../core/storage/local_database.dart';
import '../../../../core/widgets/vahan_widgets.dart';
import '../../../../services/sync_service.dart';

class SettingsScreen extends ConsumerStatefulWidget {
  const SettingsScreen({super.key});

  @override
  ConsumerState<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends ConsumerState<SettingsScreen> {
  bool _tracking = false;
  bool _syncing = false;
  int _pendingGpsCount = 0;

  @override
  void initState() {
    super.initState();
    _loadState();
  }

  Future<void> _loadState() async {
    final gps = kIsWeb
        ? const <Map<String, dynamic>>[]
        : await LocalDatabase.getUnSyncedLocations(limit: 500);
    if (!mounted) return;
    setState(() {
      _tracking = LocationService.isTracking;
      _pendingGpsCount = gps.length;
    });
  }

  Future<void> _toggleTracking(bool enabled) async {
    if (enabled) {
      await LocationService.startTracking();
    } else {
      await LocationService.stopTracking();
    }
    await _loadState();
  }

  Future<void> _syncNow() async {
    if (kIsWeb) return;
    setState(() => _syncing = true);
    try {
      await LocationService.flushPendingLocations();
      final sync = await SyncService.init();
      await sync.syncPendingRecords();
      await _loadState();
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(const SnackBar(content: Text('Offline records synced'), backgroundColor: AppColors.success));
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text('Sync failed: $e'), backgroundColor: AppColors.error));
      }
    } finally {
      if (mounted) setState(() => _syncing = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: const VahanAppHeader(title: 'App Settings', showBack: true),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          InformationCard(
            margin: const EdgeInsets.only(bottom: 12),
            child: SwitchListTile(
              contentPadding: EdgeInsets.zero,
              activeThumbColor: AppColors.primary,
              title: const Text('Background GPS Tracking', style: TextStyle(fontWeight: FontWeight.w700)),
              subtitle: const Text('Stream live vehicle telemetry while on duty or active trip'),
              value: _tracking,
              onChanged: _toggleTracking,
            ),
          ),
          InformationCard(
            margin: const EdgeInsets.only(bottom: 12),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text('Offline Data Synchronization', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 15)),
                const SizedBox(height: 6),
                Text(
                  'Queued GPS telemetry points waiting for sync: $_pendingGpsCount',
                  style: const TextStyle(color: AppColors.coolGray, fontSize: 13),
                ),
                const SizedBox(height: 12),
                PrimaryButton(
                  label: 'Sync Pending Data Now',
                  icon: Icons.sync_rounded,
                  isLoading: _syncing,
                  onPressed: _syncNow,
                ),
              ],
            ),
          ),
          InformationCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text('Application & Server', style: TextStyle(fontWeight: FontWeight.w700, fontSize: 15)),
                const SizedBox(height: 10),
                const Text('App Name: ${AppConfig.appName}', style: TextStyle(fontSize: 13, color: AppColors.slate)),
                const SizedBox(height: 4),
                const Text('Version: ${AppConfig.appVersion}', style: TextStyle(fontSize: 13, color: AppColors.slate)),
                const SizedBox(height: 4),
                Text('Backend: ${AppConfig.apiBaseUrl}', style: const TextStyle(fontSize: 12.5, color: AppColors.coolGray)),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
