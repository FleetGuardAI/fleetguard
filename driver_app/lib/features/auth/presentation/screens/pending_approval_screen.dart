import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../../core/config/theme/app_colors.dart';
import '../../../../core/services/auth_service.dart';
import '../../../../core/storage/secure_storage.dart';
import '../../../../core/widgets/vahan_widgets.dart';
import '../../data/auth_repository.dart';

class PendingApprovalScreen extends ConsumerStatefulWidget {
  const PendingApprovalScreen({super.key});

  @override
  ConsumerState<PendingApprovalScreen> createState() => _PendingApprovalScreenState();
}

class _PendingApprovalScreenState extends ConsumerState<PendingApprovalScreen> {
  String _companyName = '';
  String _verificationStatus = 'PENDING_APPROVAL';
  String _driverStatus = 'INACTIVE';
  String? _rejectionReason;
  bool _isChecking = false;

  @override
  void initState() {
    super.initState();
    _loadInitial();
  }

  Future<void> _loadInitial() async {
    final name = await SecureStorage.getCompanyName();
    final vStatus = await SecureStorage.getVerificationStatus();
    final dStatus = await SecureStorage.getDriverStatus();
    if (mounted) {
      setState(() {
        _companyName = name ?? '';
        _verificationStatus = vStatus ?? 'PENDING_APPROVAL';
        _driverStatus = dStatus ?? 'INACTIVE';
      });
    }
    await _checkStatus(silent: true);
  }

  Future<void> _checkStatus({bool silent = false}) async {
    setState(() => _isChecking = true);
    try {
      final repo = ref.read(authRepositoryProvider);
      final profile = await repo.getProfile();
      final status = profile['verification_status']?.toString() ?? 'PENDING_APPROVAL';
      final driverStatus = profile['status']?.toString() ?? 'INACTIVE';
      final compName = profile['company_name']?.toString();
      final reason = profile['rejection_reason']?.toString();

      await SecureStorage.setVerificationStatus(status);
      await SecureStorage.setDriverStatus(driverStatus);
      if (compName != null && compName.isNotEmpty) {
        await SecureStorage.setCompanyName(compName);
      }

      if (!mounted) return;
      setState(() {
        _verificationStatus = status;
        _driverStatus = driverStatus;
        _rejectionReason = reason;
        if (compName != null) _companyName = compName;
      });

      if (status == 'APPROVED' && driverStatus != 'SUSPENDED') {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Approved! Welcome to SC1 Driver.'),
            backgroundColor: AppColors.success,
          ),
        );
        context.go('/dashboard');
      } else if (!silent) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              driverStatus == 'SUSPENDED'
                  ? 'Account is suspended by fleet administration.'
                  : 'Current status: ${status.replaceAll('_', ' ')}',
            ),
            backgroundColor: driverStatus == 'SUSPENDED' || status == 'REJECTED'
                ? AppColors.error
                : AppColors.warning,
          ),
        );
      }
    } catch (e) {
      if (!silent && mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Error checking status: $e'), backgroundColor: AppColors.error),
        );
      }
    } finally {
      if (mounted) setState(() => _isChecking = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final isRejected = _verificationStatus == 'REJECTED';
    final isSuspended = _driverStatus == 'SUSPENDED';

    final IconData heroIcon = isSuspended
        ? Icons.block_rounded
        : (isRejected ? Icons.report_problem_rounded : Icons.hourglass_top_rounded);
    final Color heroColor = (isSuspended || isRejected) ? AppColors.error : AppColors.warning;
    final String titleText = isSuspended
        ? 'Account Suspended'
        : (isRejected ? 'Verification Rejected' : 'Waiting for Owner Approval');
    final String bodyText = isSuspended
        ? 'Your driver access has been suspended by your fleet administrator. Contact your fleet manager for reinstatement.'
        : (isRejected
            ? (_rejectionReason?.isNotEmpty == true
                ? 'Reason: $_rejectionReason\n\nPlease re-upload corrected KYC documents to continue.'
                : 'Some submitted documents were rejected. Please re-upload clear photos with valid dates.')
            : 'Your profile and documents have been submitted. A fleet administrator will review and approve your account shortly.');

    return Scaffold(
      appBar: VahanAppHeader(
        title: 'Account Verification',
        actions: [
          IconButton(
            icon: const Icon(Icons.logout_rounded),
            tooltip: 'Sign Out',
            onPressed: () => ref.read(authServiceProvider).logout(),
          ),
        ],
      ),
      body: Container(
        decoration: const BoxDecoration(gradient: AppColors.softGreenGradient),
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(24),
            child: InformationCard(
              padding: const EdgeInsets.all(24),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Container(
                    padding: const EdgeInsets.all(22),
                    decoration: BoxDecoration(
                      color: heroColor.withValues(alpha: 0.12),
                      shape: BoxShape.circle,
                    ),
                    child: Icon(heroIcon, size: 64, color: heroColor),
                  ),
                  const SizedBox(height: 20),
                  Text(
                    titleText,
                    textAlign: TextAlign.center,
                    style: const TextStyle(fontSize: 21, fontWeight: FontWeight.w800, color: AppColors.ink),
                  ),
                  if (_companyName.isNotEmpty) ...[
                    const SizedBox(height: 8),
                    StatusBadge(label: _companyName, color: AppColors.primaryDark, icon: Icons.business_rounded),
                  ],
                  const SizedBox(height: 14),
                  Text(
                    bodyText,
                    textAlign: TextAlign.center,
                    style: const TextStyle(fontSize: 14, color: AppColors.slate, height: 1.5),
                  ),
                  const SizedBox(height: 28),
                  if (isRejected && !isSuspended) ...[
                    PrimaryButton(
                      label: 'Re-upload Documents',
                      icon: Icons.upload_file_rounded,
                      onPressed: () => context.go('/auth/documents'),
                    ),
                    const SizedBox(height: 12),
                  ],
                  PrimaryButton(
                    label: _isChecking ? 'Checking...' : 'Refresh Approval Status',
                    icon: Icons.refresh_rounded,
                    isLoading: _isChecking,
                    backgroundColor: isRejected ? AppColors.primaryDark : AppColors.primary,
                    onPressed: _checkStatus,
                  ),
                  const SizedBox(height: 12),
                  SecondaryButton(
                    label: 'Sign Out / Switch Account',
                    icon: Icons.logout_rounded,
                    color: AppColors.slate,
                    onPressed: () => ref.read(authServiceProvider).logout(),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
