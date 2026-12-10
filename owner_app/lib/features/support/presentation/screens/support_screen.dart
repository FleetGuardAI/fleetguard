import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';
import '../../../../core/network/api_client.dart';
import '../../../../core/theme/app_colors.dart';
import '../../../../core/widgets/empty_state_widget.dart';
import '../../../../core/widgets/error_state_widget.dart';
import '../../../../core/widgets/vahan_components.dart';

class SupportScreen extends ConsumerStatefulWidget {
  const SupportScreen({super.key});

  @override
  ConsumerState<SupportScreen> createState() => _SupportScreenState();
}

class _SupportScreenState extends ConsumerState<SupportScreen> {
  List<Map<String, dynamic>> _tickets = [];
  bool _loading = true;
  String? _error;
  String _statusFilter = 'ALL';

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final query = <String, dynamic>{};
      if (_statusFilter != 'ALL') {
        query['status'] = _statusFilter;
      }
      final res = await ref
          .read(apiClientProvider)
          .dio
          .get('/api/v1/support/tickets', queryParameters: query);
      final list = res.data is List ? res.data as List : const [];
      if (!mounted) return;
      setState(() {
        _tickets = list
            .whereType<Map>()
            .map((e) => Map<String, dynamic>.from(e))
            .toList();
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = ApiException.fromDio(e).message;
        _loading = false;
      });
    }
  }

  Future<void> _showCreateTicketDialog() async {
    final titleCtrl = TextEditingController();
    final descCtrl = TextEditingController();
    String category = 'TECHNICAL';
    String priority = 'MEDIUM';
    bool submitting = false;

    await showDialog(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: const Text('New Support Ticket'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                TextField(
                  controller: titleCtrl,
                  decoration: const InputDecoration(
                    labelText: 'Subject *',
                    border: OutlineInputBorder(),
                  ),
                ),
                const SizedBox(height: 12),
                DropdownButtonFormField<String>(
                  initialValue: category,
                  decoration: const InputDecoration(
                    labelText: 'Category',
                    border: OutlineInputBorder(),
                  ),
                  items: const [
                    DropdownMenuItem(
                        value: 'TECHNICAL', child: Text('Technical / GPS')),
                    DropdownMenuItem(value: 'TRIP', child: Text('Trip Issue')),
                    DropdownMenuItem(
                        value: 'VEHICLE', child: Text('Vehicle Issue')),
                    DropdownMenuItem(
                        value: 'DRIVER', child: Text('Driver Issue')),
                    DropdownMenuItem(
                        value: 'EXPENSE', child: Text('Expenses')),
                    DropdownMenuItem(
                        value: 'PAYMENT', child: Text('Payments')),
                    DropdownMenuItem(
                        value: 'DOCUMENT', child: Text('Documents')),
                    DropdownMenuItem(value: 'OTHER', child: Text('Other')),
                  ],
                  onChanged: (v) {
                    if (v != null) setDialogState(() => category = v);
                  },
                ),
                const SizedBox(height: 12),
                DropdownButtonFormField<String>(
                  initialValue: priority,
                  decoration: const InputDecoration(
                    labelText: 'Priority',
                    border: OutlineInputBorder(),
                  ),
                  items: const [
                    DropdownMenuItem(value: 'LOW', child: Text('Low')),
                    DropdownMenuItem(value: 'MEDIUM', child: Text('Medium')),
                    DropdownMenuItem(value: 'HIGH', child: Text('High')),
                    DropdownMenuItem(value: 'URGENT', child: Text('Urgent')),
                  ],
                  onChanged: (v) {
                    if (v != null) setDialogState(() => priority = v);
                  },
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: descCtrl,
                  maxLines: 3,
                  decoration: const InputDecoration(
                    labelText: 'Description *',
                    border: OutlineInputBorder(),
                  ),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: submitting ? null : () => Navigator.pop(ctx),
              child: const Text('Cancel'),
            ),
            ElevatedButton(
              onPressed: submitting
                  ? null
                  : () async {
                      if (titleCtrl.text.trim().isEmpty ||
                          descCtrl.text.trim().isEmpty) {
                        ScaffoldMessenger.of(ctx).showSnackBar(
                          const SnackBar(
                              content:
                                  Text('Subject and description are required.')),
                        );
                        return;
                      }
                      setDialogState(() => submitting = true);
                      try {
                        await ref
                            .read(apiClientProvider)
                            .dio
                            .post('/api/v1/support/tickets', data: {
                          'title': titleCtrl.text.trim(),
                          'description': descCtrl.text.trim(),
                          'category': category,
                          'priority': priority,
                        });
                        if (ctx.mounted) Navigator.pop(ctx);
                        await _load();
                        if (mounted) {
                          ScaffoldMessenger.of(context).showSnackBar(
                            const SnackBar(
                              content: Text('Support ticket submitted.'),
                              backgroundColor: AppColors.primary,
                            ),
                          );
                        }
                      } catch (e) {
                        setDialogState(() => submitting = false);
                        if (ctx.mounted) {
                          ScaffoldMessenger.of(ctx).showSnackBar(
                            SnackBar(
                              content: Text(ApiException.fromDio(e).message),
                              backgroundColor: Colors.red,
                            ),
                          );
                        }
                      }
                    },
              child: submitting
                  ? const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const Text('Submit Ticket'),
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _openTicketThread(Map<String, dynamic> ticket) async {
    final ticketId = ticket['id'].toString();
    final msgCtrl = TextEditingController();
    List<Map<String, dynamic>> messages = [];
    bool loadingMsgs = true;
    bool sending = false;

    await showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setSheetState) {
          if (loadingMsgs && messages.isEmpty) {
            ref
                .read(apiClientProvider)
                .dio
                .get('/api/v1/support/tickets/$ticketId/messages')
                .then((res) {
              if (!ctx.mounted) return;
              final list = res.data is List ? res.data as List : const [];
              setSheetState(() {
                messages = list
                    .whereType<Map>()
                    .map((e) => Map<String, dynamic>.from(e))
                    .toList();
                loadingMsgs = false;
              });
            }).catchError((_) {
              if (!ctx.mounted) return;
              setSheetState(() => loadingMsgs = false);
            });
          }

          return Padding(
            padding: EdgeInsets.fromLTRB(
              16,
              16,
              16,
              MediaQuery.of(ctx).viewInsets.bottom + 16,
            ),
            child: SizedBox(
              height: MediaQuery.of(ctx).size.height * 0.72,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text(
                          '${ticket['ticket_id'] ?? '#$ticketId'} • ${ticket['title'] ?? 'Ticket'}',
                          style: const TextStyle(
                              fontWeight: FontWeight.bold, fontSize: 16),
                        ),
                      ),
                      VahanStatusBadge.semantic(
                          (ticket['status'] ?? 'OPEN').toString()),
                    ],
                  ),
                  const SizedBox(height: 6),
                  Text(
                    'Category: ${ticket['category'] ?? '-'} • Priority: ${ticket['priority'] ?? '-'}',
                    style: const TextStyle(fontSize: 12, color: Colors.grey),
                  ),
                  const Divider(height: 18),
                  Expanded(
                    child: loadingMsgs
                        ? const Center(child: CircularProgressIndicator())
                        : messages.isEmpty
                            ? Text((ticket['description'] ?? '').toString())
                            : ListView.builder(
                                itemCount: messages.length,
                                itemBuilder: (_, idx) {
                                  final m = messages[idx];
                                  final sender =
                                      (m['sender_name'] ?? m['sender_type'] ?? 'User')
                                          .toString();
                                  final dt = DateTime.tryParse(
                                      m['created_at']?.toString() ?? '');
                                  return Container(
                                    margin: const EdgeInsets.only(bottom: 10),
                                    padding: const EdgeInsets.all(12),
                                    decoration: BoxDecoration(
                                      color: Colors.grey.withValues(alpha: 0.08),
                                      borderRadius: BorderRadius.circular(12),
                                    ),
                                    child: Column(
                                      crossAxisAlignment:
                                          CrossAxisAlignment.start,
                                      children: [
                                        Row(
                                          mainAxisAlignment:
                                              MainAxisAlignment.spaceBetween,
                                          children: [
                                            Text(sender,
                                                style: const TextStyle(
                                                    fontWeight: FontWeight.w700,
                                                    fontSize: 12)),
                                            if (dt != null)
                                              Text(
                                                DateFormat('MMM d, HH:mm')
                                                    .format(dt.toLocal()),
                                                style: const TextStyle(
                                                    fontSize: 11,
                                                    color: Colors.grey),
                                              ),
                                          ],
                                        ),
                                        const SizedBox(height: 4),
                                        Text((m['content'] ?? '').toString()),
                                      ],
                                    ),
                                  );
                                },
                              ),
                  ),
                  const SizedBox(height: 8),
                  Row(
                    children: [
                      Expanded(
                        child: TextField(
                          controller: msgCtrl,
                          decoration: const InputDecoration(
                            hintText: 'Write a reply...',
                            border: OutlineInputBorder(),
                            contentPadding: EdgeInsets.symmetric(
                                horizontal: 12, vertical: 10),
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                      IconButton.filled(
                        onPressed: sending
                            ? null
                            : () async {
                                final text = msgCtrl.text.trim();
                                if (text.isEmpty) return;
                                setSheetState(() => sending = true);
                                try {
                                  final res = await ref
                                      .read(apiClientProvider)
                                      .dio
                                      .post(
                                        '/api/v1/support/tickets/$ticketId/messages',
                                        data: {
                                          'content': text,
                                          'message_type': 'PUBLIC',
                                        },
                                      );
                                  msgCtrl.clear();
                                  if (res.data is Map) {
                                    setSheetState(() {
                                      messages.add(Map<String, dynamic>.from(
                                          res.data as Map));
                                      sending = false;
                                    });
                                  }
                                } catch (e) {
                                  setSheetState(() => sending = false);
                                  if (ctx.mounted) {
                                    ScaffoldMessenger.of(ctx).showSnackBar(
                                      SnackBar(
                                          content: Text(
                                              ApiException.fromDio(e).message)),
                                    );
                                  }
                                }
                              },
                        icon: const Icon(Icons.send_rounded),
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
    return Scaffold(
      appBar: AppBar(
        title: const Text('Help & Support Tickets'),
        actions: [
          IconButton(icon: const Icon(Icons.refresh), onPressed: _load),
        ],
      ),
      body: Column(
        children: [
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            child: Row(
              children: ['ALL', 'OPEN', 'IN_PROGRESS', 'RESOLVED', 'CLOSED']
                  .map((s) => Padding(
                        padding: const EdgeInsets.only(right: 8),
                        child: ChoiceChip(
                          label: Text(s.replaceAll('_', ' ')),
                          selected: _statusFilter == s,
                          onSelected: (_) {
                            setState(() => _statusFilter = s);
                            _load();
                          },
                        ),
                      ))
                  .toList(),
            ),
          ),
          Expanded(
            child: _loading
                ? const Center(child: CircularProgressIndicator())
                : _error != null
                    ? ErrorStateWidget(message: _error!, onRetry: _load)
                    : _tickets.isEmpty
                        ? EmptyStateWidget(
                            icon: Icons.support_agent_rounded,
                            title: 'No Support Tickets',
                            message:
                                'Need help with GPS hardware, trips or billing? Open a support ticket.',
                            actionLabel: 'New Ticket',
                            onAction: _showCreateTicketDialog,
                          )
                        : RefreshIndicator(
                            onRefresh: _load,
                            child: ListView.builder(
                              padding: const EdgeInsets.fromLTRB(16, 8, 16, 88),
                              itemCount: _tickets.length,
                              itemBuilder: (_, idx) {
                                final t = _tickets[idx];
                                final status =
                                    (t['status'] ?? 'OPEN').toString();
                                final created = DateTime.tryParse(
                                    t['created_at']?.toString() ?? '');
                                return Padding(
                                  padding: const EdgeInsets.only(bottom: 12),
                                  child: VahanCard(
                                    padding: const EdgeInsets.all(14),
                                    onTap: () => _openTicketThread(t),
                                    child: Column(
                                      crossAxisAlignment:
                                          CrossAxisAlignment.start,
                                      children: [
                                        Row(
                                          children: [
                                            Expanded(
                                              child: Text(
                                                (t['title'] ??
                                                        t['ticket_id'] ??
                                                        'Support Ticket')
                                                    .toString(),
                                                style: const TextStyle(
                                                    fontWeight: FontWeight.bold,
                                                    fontSize: 15),
                                              ),
                                            ),
                                            VahanStatusBadge.semantic(status),
                                          ],
                                        ),
                                        const SizedBox(height: 6),
                                        Text(
                                          '${t['ticket_id'] ?? ''} • ${t['category'] ?? 'GENERAL'} • ${t['priority'] ?? 'MEDIUM'}',
                                          style: const TextStyle(
                                              fontSize: 12, color: Colors.grey),
                                        ),
                                        const SizedBox(height: 6),
                                        Text(
                                          (t['description'] ?? '').toString(),
                                          maxLines: 2,
                                          overflow: TextOverflow.ellipsis,
                                        ),
                                        if (created != null) ...[
                                          const SizedBox(height: 8),
                                          Text(
                                            'Created ${DateFormat('MMM d, HH:mm').format(created.toLocal())}',
                                            style: const TextStyle(
                                                fontSize: 11,
                                                color: Colors.grey),
                                          ),
                                        ],
                                      ],
                                    ),
                                  ),
                                );
                              },
                            ),
                          ),
          ),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _showCreateTicketDialog,
        backgroundColor: AppColors.primary,
        foregroundColor: Colors.white,
        icon: const Icon(Icons.add_comment_rounded),
        label: const Text('New Ticket'),
      ),
    );
  }
}
