import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../../core/config/theme/app_colors.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/network/api_endpoints.dart';
import '../../../../core/widgets/vahan_widgets.dart';
import '../../../../l10n/driver_strings.dart';
import '../../../../theme/sc1_theme.dart';

class SupportTicketsScreen extends ConsumerStatefulWidget {
  const SupportTicketsScreen({super.key});

  @override
  ConsumerState<SupportTicketsScreen> createState() => _SupportTicketsScreenState();
}

class _SupportTicketsScreenState extends ConsumerState<SupportTicketsScreen> {
  List<Map<String, dynamic>> _tickets = [];
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _loadTickets();
  }

  Future<void> _loadTickets() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final res = await ref.read(apiClientProvider).get(ApiEndpoints.assistance);
      final list = res.data is List ? res.data as List : [];
      if (!mounted) return;
      setState(() {
        _tickets = list.whereType<Map>().map((e) => Map<String, dynamic>.from(e)).toList();
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = extractErrorMessage(e);
        _loading = false;
      });
    }
  }

  Future<void> _createTicketSheet() async {
    String issueType = 'DISPATCH_SUPPORT';
    final msgCtrl = TextEditingController();
    bool submitting = false;

    await VahanBottomSheet.show(
      context,
      title: 'Create Support Ticket',
      subtitle: 'Your fleet manager will be notified immediately.',
      child: StatefulBuilder(
        builder: (ctx, setSheet) => Column(
          children: [
            DropdownButtonFormField<String>(
              initialValue: issueType,
              decoration: const InputDecoration(labelText: 'Category'),
              items: const [
                DropdownMenuItem(value: 'DISPATCH_SUPPORT', child: Text('Trip / Dispatch Help')),
                DropdownMenuItem(value: 'PAYMENT_ISSUE', child: Text('Wallet / Expense Payout')),
                DropdownMenuItem(value: 'DOCUMENT_HELP', child: Text('Document / KYC Verification')),
                DropdownMenuItem(value: 'VEHICLE_ISSUE', child: Text('Vehicle / Hardware Issue')),
                DropdownMenuItem(value: 'OTHER', child: Text('Other Support Request')),
              ],
              onChanged: (v) {
                if (v != null) setSheet(() => issueType = v);
              },
            ),
            const SizedBox(height: 12),
            TextField(
              controller: msgCtrl,
              maxLines: 4,
              decoration: const InputDecoration(
                labelText: 'Describe the issue *',
                hintText: 'Include trip ID, expense reference, or what help you need...',
              ),
            ),
            const SizedBox(height: 16),
            PrimaryButton(
              label: 'Submit Ticket',
              icon: Icons.send_rounded,
              isLoading: submitting,
              onPressed: () async {
                if (msgCtrl.text.trim().isEmpty) return;
                setSheet(() => submitting = true);
                try {
                  await ref
                      .read(apiClientProvider)
                      .post(ApiEndpoints.assistance, data: {'issue_type': issueType, 'message': msgCtrl.text.trim()});
                  if (!mounted || !ctx.mounted) return;
                  Navigator.pop(ctx);
                  await _loadTickets();
                  if (!mounted) return;
                  ScaffoldMessenger.of(context).showSnackBar(
                    const SnackBar(content: Text('Support ticket submitted'), backgroundColor: AppColors.success),
                  );
                } catch (e) {
                  if (ctx.mounted) setSheet(() => submitting = false);
                  if (mounted) {
                    ScaffoldMessenger.of(
                      context,
                    ).showSnackBar(SnackBar(content: Text(extractErrorMessage(e)), backgroundColor: AppColors.error));
                  }
                }
              },
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _openThreadSheet(Map<String, dynamic> ticket) async {
    final int id = ticket['id'] is int ? ticket['id'] as int : int.tryParse(ticket['id'].toString()) ?? 0;
    final replyCtrl = TextEditingController();
    List<dynamic> messages = [];
    bool loadingMsgs = true;
    bool sending = false;

    await showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setModalState) {
          if (loadingMsgs) {
            ref
                .read(apiClientProvider)
                .get(ApiEndpoints.assistanceMessages(id))
                .then((res) {
                  if (ctx.mounted) {
                    setModalState(() {
                      messages = res.data is List ? res.data as List : [];
                      loadingMsgs = false;
                    });
                  }
                })
                .catchError((_) {
                  if (ctx.mounted) setModalState(() => loadingMsgs = false);
                });
          }

          final status = ticket['status']?.toString() ?? 'OPEN';
          final canReopen = status == 'RESOLVED' || status == 'CLOSED';

          return Padding(
            padding: EdgeInsets.fromLTRB(16, 16, 16, MediaQuery.of(ctx).viewInsets.bottom + 16),
            child: SizedBox(
              height: MediaQuery.of(ctx).size.height * 0.65,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          '${ticket['ticket_id'] ?? '#$id'} • ${ticket['issue_type'] ?? 'Support'}',
                          style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 16),
                        ),
                      ),
                      StatusBadge.fromStatus(status, compact: true),
                    ],
                  ),
                  const SizedBox(height: 8),
                  Text(ticket['description']?.toString() ?? '', style: const TextStyle(color: AppColors.slate)),
                  const Divider(height: 20),
                  Expanded(
                    child: loadingMsgs
                        ? const LoadingState(message: 'Loading replies...')
                        : messages.isEmpty
                        ? const Center(
                            child: Text(
                              'No replies yet. Add a message below.',
                              style: TextStyle(color: AppColors.coolGray),
                            ),
                          )
                        : ListView.builder(
                            itemCount: messages.length,
                            itemBuilder: (_, idx) {
                              final m = messages[idx] as Map;
                              final sender = m['sender_role']?.toString() ?? 'USER';
                              final isDriver = sender.toUpperCase() == 'DRIVER';
                              return Align(
                                alignment: isDriver ? Alignment.centerRight : Alignment.centerLeft,
                                child: Container(
                                  margin: const EdgeInsets.only(bottom: 8),
                                  padding: const EdgeInsets.all(10),
                                  decoration: BoxDecoration(
                                    color: isDriver ? AppColors.mutedGreen : AppColors.lightInputFill,
                                    borderRadius: BorderRadius.circular(12),
                                  ),
                                  child: Text(m['message']?.toString() ?? ''),
                                ),
                              );
                            },
                          ),
                  ),
                  if (canReopen)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 8),
                      child: SecondaryButton(
                        label: 'Reopen Ticket',
                        icon: Icons.lock_open_rounded,
                        onPressed: () async {
                          await ref.read(apiClientProvider).post(ApiEndpoints.assistanceReopen(id));
                          if (ctx.mounted) Navigator.pop(ctx);
                          await _loadTickets();
                        },
                      ),
                    ),
                  Row(
                    children: [
                      Expanded(
                        child: TextField(
                          controller: replyCtrl,
                          decoration: const InputDecoration(hintText: 'Write a reply...'),
                        ),
                      ),
                      const SizedBox(width: 8),
                      IconButton.filled(
                        style: IconButton.styleFrom(backgroundColor: AppColors.primary),
                        onPressed: sending
                            ? null
                            : () async {
                                if (replyCtrl.text.trim().isEmpty) return;
                                setModalState(() => sending = true);
                                try {
                                  await ref
                                      .read(apiClientProvider)
                                      .post(
                                        ApiEndpoints.assistanceMessages(id),
                                        data: {'message': replyCtrl.text.trim()},
                                      );
                                  replyCtrl.clear();
                                  setModalState(() {
                                    sending = false;
                                    loadingMsgs = true;
                                  });
                                } catch (_) {
                                  setModalState(() => sending = false);
                                }
                              },
                        icon: const Icon(Icons.send_rounded, color: Colors.white),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          );
        },
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final isHi = ref.watch(driverLocaleProvider) == DriverLocale.hi;

    return Scaffold(
      backgroundColor: SC1Colors.warmPaper,
      appBar: AppBar(
        backgroundColor: SC1Colors.graphite,
        foregroundColor: Colors.white,
        automaticallyImplyLeading: false,
        title: Text(
          isHi ? 'मदद और सहायता' : 'Support & Helpdesk',
          style: SC1Typography.ui(
            fontSize: 18,
            fontWeight: FontWeight.w700,
            color: Colors.white,
          ),
        ),
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh_rounded, color: Colors.white),
            onPressed: _loadTickets,
          ),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        backgroundColor: SC1Colors.graphite,
        foregroundColor: Colors.white,
        elevation: 2,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
        onPressed: _createTicketSheet,
        icon: const Icon(Icons.add_rounded),
        label: Text(
          isHi ? 'नया टिकट' : 'New Ticket',
          style: SC1Typography.ui(
            fontSize: 13.5,
            fontWeight: FontWeight.w600,
            color: Colors.white,
          ),
        ),
      ),
      body: _loading
          ? const Center(
              child: CircularProgressIndicator(
                strokeWidth: 2.2,
                color: SC1Colors.graphite,
              ),
            )
          : _error != null
          ? ErrorState(message: _error!, onRetry: _loadTickets)
          : _tickets.isEmpty
          ? EmptyState(
              icon: Icons.support_agent_rounded,
              title: isHi ? 'कोई सपोर्ट टिकट नहीं' : 'No Support Tickets',
              subtitle: isHi
                  ? 'डिस्पैच, कागजात या पेमेंट सहायता के लिए नया टिकट बनाएं।'
                  : 'Need dispatch, document, or payment help? Create a support ticket anytime.',
              actionLabel: isHi ? 'टिकट बनाएं' : 'Create Ticket',
              onAction: _createTicketSheet,
            )
          : RefreshIndicator(
              color: SC1Colors.graphite,
              onRefresh: _loadTickets,
              child: ListView.builder(
                padding: const EdgeInsets.fromLTRB(16, 16, 16, 90),
                itemCount: _tickets.length,
                itemBuilder: (_, idx) {
                  final t = _tickets[idx];
                  return Container(
                    margin: const EdgeInsets.only(bottom: 12),
                    decoration: SC1Theme.cardDecoration,
                    child: InkWell(
                      borderRadius: BorderRadius.circular(16),
                      onTap: () => _openThreadSheet(t),
                      child: Padding(
                        padding: const EdgeInsets.all(14),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Row(
                              children: [
                                Text(
                                  t['ticket_id']?.toString() ?? 'Ticket #${t['id']}',
                                  style: SC1Typography.mono(
                                    fontSize: 13,
                                    fontWeight: FontWeight.w700,
                                    color: SC1Colors.textPrimary,
                                  ),
                                ),
                                const Spacer(),
                                StatusBadge.fromStatus(
                                  t['status']?.toString() ?? 'OPEN',
                                  compact: true,
                                ),
                              ],
                            ),
                            const SizedBox(height: 8),
                            Text(
                              (t['issue_type']?.toString() ?? 'SUPPORT').replaceAll('_', ' '),
                              style: SC1Typography.ui(
                                fontSize: 14.5,
                                fontWeight: FontWeight.w700,
                                color: SC1Colors.textPrimary,
                              ),
                            ),
                            const SizedBox(height: 4),
                            Text(
                              t['description']?.toString() ?? '',
                              maxLines: 2,
                              overflow: TextOverflow.ellipsis,
                              style: SC1Typography.ui(
                                fontSize: 13,
                                color: SC1Colors.textMuted,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  );
                },
              ),
            ),
    );
  }
}
