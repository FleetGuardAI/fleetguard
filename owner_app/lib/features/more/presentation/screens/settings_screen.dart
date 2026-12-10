import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:fleetguard_owner/l10n/app_localizations.dart';
import '../../../../core/config/app_config.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/providers/settings_provider.dart';
import '../../../../core/storage/offline_cache_service.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/widgets/vahan_components.dart';

class SettingsScreen extends ConsumerWidget {
  const SettingsScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final settings = ref.watch(settingsProvider);
    final loc = AppLocalizations.of(context)!;
    final pendingSync = ref.watch(pendingSyncCountProvider);

    return Scaffold(
      appBar: AppBar(title: Text(loc.settings)),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          _sectionHeader(loc.theme),
          VahanCard(
            padding: const EdgeInsets.symmetric(vertical: 4),
            child: Column(
              children: [
                RadioListTile<ThemeMode>(
                  title: Text(loc.system),
                  value: ThemeMode.system,
                  groupValue: settings.themeMode,
                  onChanged: (mode) {
                    if (mode != null) {
                      ref.read(settingsProvider.notifier).setThemeMode(mode);
                    }
                  },
                ),
                RadioListTile<ThemeMode>(
                  title: Text(loc.light),
                  value: ThemeMode.light,
                  groupValue: settings.themeMode,
                  onChanged: (mode) {
                    if (mode != null) {
                      ref.read(settingsProvider.notifier).setThemeMode(mode);
                    }
                  },
                ),
                RadioListTile<ThemeMode>(
                  title: Text(loc.dark),
                  value: ThemeMode.dark,
                  groupValue: settings.themeMode,
                  onChanged: (mode) {
                    if (mode != null) {
                      ref.read(settingsProvider.notifier).setThemeMode(mode);
                    }
                  },
                ),
              ],
            ),
          ),
          const SizedBox(height: 20),
          _sectionHeader(loc.language),
          VahanCard(
            padding: const EdgeInsets.symmetric(vertical: 4),
            child: Column(
              children: [
                RadioListTile<String>(
                  title: const Text('English'),
                  value: 'en',
                  groupValue: settings.locale.languageCode,
                  onChanged: (code) {
                    if (code != null) {
                      ref
                          .read(settingsProvider.notifier)
                          .setLocale(Locale(code));
                    }
                  },
                ),
                RadioListTile<String>(
                  title: const Text('हिंदी (Hindi)'),
                  value: 'hi',
                  groupValue: settings.locale.languageCode,
                  onChanged: (code) {
                    if (code != null) {
                      ref
                          .read(settingsProvider.notifier)
                          .setLocale(Locale(code));
                    }
                  },
                ),
              ],
            ),
          ),
          const SizedBox(height: 20),
          _sectionHeader('OFFLINE CACHE & SYNC'),
          VahanCard(
            padding: const EdgeInsets.all(14),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Pending Queued Actions: $pendingSync',
                  style: const TextStyle(fontWeight: FontWeight.w600),
                ),
                const SizedBox(height: 4),
                Text(
                  'Backend API: ${AppConfig.normalizedApiBaseUrl}',
                  style: const TextStyle(fontSize: 12, color: Colors.grey),
                ),
                const SizedBox(height: 12),
                Row(
                  children: [
                    Expanded(
                      child: OutlinedButton.icon(
                        onPressed: () async {
                          await ref
                              .read(apiClientProvider)
                              .flushPendingActions();
                          final list = await ref
                              .read(offlineCacheServiceProvider)
                              .getPendingActions();
                          ref.read(pendingSyncCountProvider.notifier).state =
                              list.length;
                          if (context.mounted) {
                            ScaffoldMessenger.of(context).showSnackBar(
                              const SnackBar(
                                  content: Text('Sync check complete.')),
                            );
                          }
                        },
                        icon: const Icon(Icons.sync_rounded, size: 16),
                        label: const Text('Sync Queue'),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: OutlinedButton.icon(
                        style: OutlinedButton.styleFrom(
                          foregroundColor: AppColors.statusRed,
                        ),
                        onPressed: () async {
                          await ref
                              .read(offlineCacheServiceProvider)
                              .clearAllCaches();
                          ref.read(pendingSyncCountProvider.notifier).state = 0;
                          if (context.mounted) {
                            ScaffoldMessenger.of(context).showSnackBar(
                              const SnackBar(
                                  content: Text('Offline snapshots cleared.')),
                            );
                          }
                        },
                        icon: const Icon(Icons.delete_sweep_outlined, size: 16),
                        label: const Text('Clear Cache'),
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _sectionHeader(String title) {
    return Padding(
      padding: const EdgeInsets.only(left: 4, bottom: 8),
      child: Text(
        title.toUpperCase(),
        style: const TextStyle(
          color: Colors.grey,
          fontWeight: FontWeight.w700,
          letterSpacing: 1.0,
          fontSize: 12,
        ),
      ),
    );
  }
}
