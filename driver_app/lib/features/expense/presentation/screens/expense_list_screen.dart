import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';
import '../providers/expense_provider.dart';

class ExpenseListScreen extends ConsumerStatefulWidget {
  const ExpenseListScreen({super.key});

  @override
  ConsumerState<ExpenseListScreen> createState() => _ExpenseListScreenState();
}

class _ExpenseListScreenState extends ConsumerState<ExpenseListScreen> {
  String _selectedStatusFilter = 'ALL';

  @override
  Widget build(BuildContext context) {
    final expensesAsync = ref.watch(driverExpensesProvider);

    return Scaffold(
      backgroundColor: const Color(0xFFF8FAFC),
      appBar: AppBar(
        title: const Text('My Expenses', style: TextStyle(fontWeight: FontWeight.bold)),
        backgroundColor: Colors.white,
        elevation: 0.5,
        foregroundColor: const Color(0xFF1E293B),
        actions: [
          IconButton(
            icon: const Icon(Icons.refresh),
            tooltip: 'Refresh',
            onPressed: () => ref.refresh(driverExpensesProvider),
          ),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () async {
          await context.push('/expense/create');
          ref.refresh(driverExpensesProvider);
        },
        backgroundColor: const Color(0xFF25845B),
        foregroundColor: Colors.white,
        icon: const Icon(Icons.add_a_photo),
        label: const Text('Add Expense', style: TextStyle(fontWeight: FontWeight.bold)),
      ),
      body: Column(
        children: [
          _buildFilterChips(),
          Expanded(
            child: expensesAsync.when(
              data: (expenses) {
                final filtered = _filterExpenses(expenses);

                if (filtered.isEmpty) {
                  return RefreshIndicator(
                    onRefresh: () async => ref.refresh(driverExpensesProvider),
                    child: ListView(
                      physics: const AlwaysScrollableScrollPhysics(),
                      children: [
                        SizedBox(height: MediaQuery.of(context).size.height * 0.25),
                        Center(
                          child: Column(
                            mainAxisAlignment: MainAxisAlignment.center,
                            children: [
                              Icon(Icons.receipt_long_outlined, size: 64, color: Colors.grey.shade400),
                              const SizedBox(height: 16),
                              Text(
                                _selectedStatusFilter == 'ALL'
                                    ? 'No expense claims submitted yet'
                                    : 'No expenses matching $_selectedStatusFilter',
                                style: TextStyle(
                                  fontSize: 16,
                                  fontWeight: FontWeight.w600,
                                  color: Colors.grey.shade700,
                                ),
                              ),
                              const SizedBox(height: 8),
                              Text(
                                'Tap "+ Add Expense" to record a new claim with receipt.',
                                style: TextStyle(fontSize: 13, color: Colors.grey.shade500),
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  );
                }

                return RefreshIndicator(
                  onRefresh: () async => ref.refresh(driverExpensesProvider),
                  child: ListView.builder(
                    padding: const EdgeInsets.only(left: 16, right: 16, top: 12, bottom: 88),
                    itemCount: filtered.length,
                    itemBuilder: (context, index) {
                      final exp = filtered[index];
                      return _buildExpenseCard(context, exp);
                    },
                  ),
                );
              },
              loading: () => const Center(
                child: CircularProgressIndicator(color: Color(0xFF25845B)),
              ),
              error: (err, stack) => Center(
                child: Padding(
                  padding: const EdgeInsets.all(24.0),
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      const Icon(Icons.error_outline, size: 48, color: Colors.redAccent),
                      const SizedBox(height: 12),
                      Text(
                        'Failed to load expenses',
                        style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 16),
                      ),
                      const SizedBox(height: 6),
                      Text(
                        err.toString(),
                        textAlign: TextAlign.center,
                        style: TextStyle(fontSize: 13, color: Colors.grey.shade600),
                      ),
                      const SizedBox(height: 16),
                      ElevatedButton.icon(
                        onPressed: () => ref.refresh(driverExpensesProvider),
                        icon: const Icon(Icons.refresh),
                        label: const Text('Retry'),
                        style: ElevatedButton.styleFrom(
                          backgroundColor: const Color(0xFF25845B),
                          foregroundColor: Colors.white,
                        ),
                      )
                    ],
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildFilterChips() {
    final filters = [
      {'key': 'ALL', 'label': 'All'},
      {'key': 'PENDING_REVIEW', 'label': 'Pending'},
      {'key': 'APPROVED', 'label': 'Approved'},
      {'key': 'REJECTED', 'label': 'Rejected'},
      {'key': 'PAID', 'label': 'Paid'},
    ];

    return Container(
      color: Colors.white,
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
      child: SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: Row(
          children: filters.map((f) {
            final isSelected = _selectedStatusFilter == f['key'];
            return Padding(
              padding: const EdgeInsets.only(right: 8),
              child: FilterChip(
                label: Text(f['label']!),
                selected: isSelected,
                onSelected: (selected) {
                  setState(() {
                    _selectedStatusFilter = f['key']!;
                  });
                },
                selectedColor: const Color(0xFF25845B).withOpacity(0.15),
                checkmarkColor: const Color(0xFF25845B),
                labelStyle: TextStyle(
                  color: isSelected ? const Color(0xFF25845B) : const Color(0xFF64748B),
                  fontWeight: isSelected ? FontWeight.bold : FontWeight.w500,
                  fontSize: 13,
                ),
                backgroundColor: const Color(0xFFF1F5F9),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(20),
                  side: BorderSide(
                    color: isSelected ? const Color(0xFF25845B) : Colors.transparent,
                    width: 1,
                  ),
                ),
              ),
            );
          }).toList(),
        ),
      ),
    );
  }

  List<Map<String, dynamic>> _filterExpenses(List<Map<String, dynamic>> expenses) {
    if (_selectedStatusFilter == 'ALL') return expenses;
    return expenses.where((e) {
      final status = (e['status'] ?? '').toString().toUpperCase();
      if (_selectedStatusFilter == 'PENDING_REVIEW') {
        return status == 'PENDING_REVIEW' || status == 'SUBMITTED' || status == 'QUEUED_OFFLINE';
      }
      return status == _selectedStatusFilter;
    }).toList();
  }

  Widget _buildExpenseCard(BuildContext context, Map<String, dynamic> exp) {
    final category = (exp['category'] ?? 'MISCELLANEOUS').toString().toUpperCase();
    final status = (exp['status'] ?? 'SUBMITTED').toString().toUpperCase();
    final rejectionReason = exp['rejection_reason'] ?? exp['reviewer_notes'];
    final receiptUrl = exp['receipt_url'] ?? exp['receipt_reference'];
    final isOffline = exp['is_offline'] == true || status == 'QUEUED_OFFLINE';

    // Parse date
    final dateStr = exp['expense_date'] ?? exp['created_at'];
    DateTime date = DateTime.now();
    if (dateStr != null) {
      try {
        date = DateTime.parse(dateStr).toLocal();
      } catch (_) {}
    }
    final formattedDate = DateFormat('dd MMM yyyy • hh:mm a').format(date);

    final amount = double.tryParse(exp['amount']?.toString() ?? '0') ?? 0.0;
    final approvedAmount = exp['approved_amount'] != null
        ? double.tryParse(exp['approved_amount'].toString())
        : null;

    final categoryConfig = _getCategoryConfig(category);
    final statusConfig = _getStatusConfig(status, isOffline: isOffline);

    return Card(
      margin: const EdgeInsets.only(bottom: 12),
      elevation: 0,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(14),
        side: BorderSide(color: const Color(0xFFE2E8F0), width: 1),
      ),
      color: Colors.white,
      child: InkWell(
        borderRadius: BorderRadius.circular(14),
        onTap: () => _showExpenseDetailsBottomSheet(context, exp, categoryConfig, statusConfig),
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              // Header row: Category Icon & Title & Status Badge
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Container(
                    width: 44,
                    height: 44,
                    decoration: BoxDecoration(
                      color: categoryConfig.color.withOpacity(0.12),
                      borderRadius: BorderRadius.circular(10),
                    ),
                    child: Icon(categoryConfig.icon, color: categoryConfig.color, size: 22),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          exp['title'] != null && exp['title'].toString().isNotEmpty
                              ? exp['title'].toString()
                              : '${categoryConfig.name} Claim',
                          style: const TextStyle(
                            fontWeight: FontWeight.bold,
                            fontSize: 15,
                            color: Color(0xFF0F172A),
                          ),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                        const SizedBox(height: 3),
                        Text(
                          formattedDate,
                          style: TextStyle(
                            fontSize: 12,
                            color: Colors.grey.shade600,
                          ),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 8),
                  // Status Badge
                  _buildStatusBadge(statusConfig),
                ],
              ),

              const SizedBox(height: 12),

              // Description if present
              if (exp['description'] != null && exp['description'].toString().isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(bottom: 8.0),
                  child: Text(
                    exp['description'].toString(),
                    style: TextStyle(fontSize: 13, color: Colors.grey.shade800),
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),

              // Metadata Row: Vehicle Plate + Receipt Chip + Amount
              Row(
                children: [
                  if (exp['vehicle_plate'] != null || exp['vehicle_id'] != null)
                    Container(
                      margin: const EdgeInsets.only(right: 8),
                      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                      decoration: BoxDecoration(
                        color: const Color(0xFFF1F5F9),
                        borderRadius: BorderRadius.circular(6),
                      ),
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          const Icon(Icons.directions_car, size: 13, color: Color(0xFF475569)),
                          const SizedBox(width: 4),
                          Text(
                            exp['vehicle_plate'] ?? 'ID: ${exp['vehicle_id']}',
                            style: const TextStyle(
                              fontSize: 11,
                              fontWeight: FontWeight.w600,
                              color: Color(0xFF334155),
                            ),
                          ),
                        ],
                      ),
                    ),

                  if (receiptUrl != null && receiptUrl.toString().isNotEmpty)
                    Container(
                      margin: const EdgeInsets.only(right: 8),
                      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                      decoration: BoxDecoration(
                        color: Colors.blue.withOpacity(0.08),
                        borderRadius: BorderRadius.circular(6),
                      ),
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          const Icon(Icons.receipt_outlined, size: 13, color: Colors.blue),
                          const SizedBox(width: 4),
                          const Text(
                            'Receipt',
                            style: TextStyle(fontSize: 11, fontWeight: FontWeight.w600, color: Colors.blue),
                          ),
                        ],
                      ),
                    )
                  else
                    Container(
                      margin: const EdgeInsets.only(right: 8),
                      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                      decoration: BoxDecoration(
                        color: Colors.grey.withOpacity(0.1),
                        borderRadius: BorderRadius.circular(6),
                      ),
                      child: const Text(
                        'No Receipt',
                        style: TextStyle(fontSize: 11, color: Colors.grey),
                      ),
                    ),

                  const Spacer(),

                  // Amount
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.end,
                    children: [
                      Text(
                        '₹${amount.toStringAsFixed(2)}',
                        style: const TextStyle(
                          fontSize: 16,
                          fontWeight: FontWeight.bold,
                          color: Color(0xFF0F172A),
                        ),
                      ),
                      if (approvedAmount != null && approvedAmount != amount && status == 'APPROVED')
                        Text(
                          'Approved: ₹${approvedAmount.toStringAsFixed(2)}',
                          style: const TextStyle(
                            fontSize: 11,
                            fontWeight: FontWeight.w600,
                            color: Color(0xFF16A34A),
                          ),
                        ),
                    ],
                  ),
                ],
              ),

              // CRITICAL REJECTION / REMARKS BANNER
              if (rejectionReason != null && rejectionReason.toString().isNotEmpty && (status == 'REJECTED' || status == 'CORRECTION_REQUESTED' || status == 'UNDER_REVIEW')) ...[
                const SizedBox(height: 12),
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: status == 'REJECTED' ? const Color(0xFFFEF2F2) : const Color(0xFFFAF5FF),
                    borderRadius: BorderRadius.circular(8),
                    border: Border.all(
                      color: status == 'REJECTED' ? const Color(0xFFFECACA) : const Color(0xFFE9D5FF),
                      width: 1,
                    ),
                  ),
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Icon(
                        status == 'REJECTED' ? Icons.cancel_outlined : Icons.info_outline,
                        size: 16,
                        color: status == 'REJECTED' ? const Color(0xFFDC2626) : const Color(0xFF7C3AED),
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              status == 'REJECTED' ? 'Rejection Reason:' : 'Correction Requested:',
                              style: TextStyle(
                                fontSize: 11,
                                fontWeight: FontWeight.bold,
                                color: status == 'REJECTED' ? const Color(0xFFDC2626) : const Color(0xFF7C3AED),
                              ),
                            ),
                            const SizedBox(height: 2),
                            Text(
                              rejectionReason.toString(),
                              style: TextStyle(
                                fontSize: 12,
                                color: status == 'REJECTED' ? const Color(0xFF991B1B) : const Color(0xFF581C87),
                              ),
                            ),
                            if (status == 'UNDER_REVIEW' || status == 'CORRECTION_REQUESTED')
                              Padding(
                                padding: const EdgeInsets.only(top: 8.0),
                                child: OutlinedButton.icon(
                                  onPressed: () async {
                                    await context.push('/expense/create', extra: exp);
                                    ref.refresh(driverExpensesProvider);
                                  },
                                  icon: const Icon(Icons.edit, size: 14),
                                  label: const Text('Edit & Resubmit'),
                                ),
                              ),
                          ],
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildStatusBadge(_StatusConfig config) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
      decoration: BoxDecoration(
        color: config.backgroundColor,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: config.borderColor, width: 1),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(config.icon, size: 12, color: config.textColor),
          const SizedBox(width: 4),
          Text(
            config.label,
            style: TextStyle(
              color: config.textColor,
              fontWeight: FontWeight.bold,
              fontSize: 11,
            ),
          ),
        ],
      ),
    );
  }

  void _showExpenseDetailsBottomSheet(
    BuildContext context,
    Map<String, dynamic> exp,
    _CategoryConfig catConfig,
    _StatusConfig statConfig,
  ) {
    final receiptUrl = exp['receipt_url'] ?? exp['receipt_reference'];
    final rejectionReason = exp['rejection_reason'] ?? exp['reviewer_notes'];
    final metadata = exp['expense_metadata'] as Map<String, dynamic>?;

    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.white,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
      ),
      builder: (context) {
        return DraggableScrollableSheet(
          initialChildSize: 0.65,
          maxChildSize: 0.92,
          minChildSize: 0.4,
          expand: false,
          builder: (context, scrollController) {
            return SingleChildScrollView(
              controller: scrollController,
              padding: const EdgeInsets.all(20),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Center(
                    child: Container(
                      width: 40,
                      height: 4,
                      margin: const EdgeInsets.only(bottom: 16),
                      decoration: BoxDecoration(
                        color: Colors.grey.shade300,
                        borderRadius: BorderRadius.circular(2),
                      ),
                    ),
                  ),
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Text(
                        'Claim Details',
                        style: const TextStyle(fontSize: 18, fontWeight: FontWeight.bold),
                      ),
                      _buildStatusBadge(statConfig),
                    ],
                  ),
                  const SizedBox(height: 16),
                  Container(
                    padding: const EdgeInsets.all(16),
                    decoration: BoxDecoration(
                      color: const Color(0xFFF8FAFC),
                      borderRadius: BorderRadius.circular(12),
                      border: Border.all(color: const Color(0xFFE2E8F0)),
                    ),
                    child: Column(
                      children: [
                        _buildDetailRow('Claim ID', exp['business_id'] ?? '#${exp['id'] ?? 'N/A'}'),
                        const Divider(height: 16),
                        _buildDetailRow('Category', catConfig.name),
                        const Divider(height: 16),
                        _buildDetailRow('Claimed Amount', '₹${exp['amount'] ?? 0}'),
                        if (exp['approved_amount'] != null) ...[
                          const Divider(height: 16),
                          _buildDetailRow('Approved Amount', '₹${exp['approved_amount']}', isHighlight: true),
                        ],
                        if (exp['payment_status'] != null) ...[
                          const Divider(height: 16),
                          _buildDetailRow('Payment Status', exp['payment_status'].toString()),
                        ],
                        if (exp['vehicle_plate'] != null) ...[
                          const Divider(height: 16),
                          _buildDetailRow('Vehicle', exp['vehicle_plate'].toString()),
                        ],
                      ],
                    ),
                  ),

                  // Category Specific Details
                  if (metadata != null && metadata.isNotEmpty) ...[
                    const SizedBox(height: 16),
                    const Text('Specific Details', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 14)),
                    const SizedBox(height: 8),
                    Container(
                      padding: const EdgeInsets.all(14),
                      decoration: BoxDecoration(
                        color: const Color(0xFFF8FAFC),
                        borderRadius: BorderRadius.circular(12),
                        border: Border.all(color: const Color(0xFFE2E8F0)),
                      ),
                      child: Column(
                        children: metadata.entries.map((entry) {
                          return Padding(
                            padding: const EdgeInsets.symmetric(vertical: 4),
                            child: _buildDetailRow(
                              entry.key.replaceAll('_', ' ').toUpperCase(),
                              entry.value.toString(),
                            ),
                          );
                        }).toList(),
                      ),
                    ),
                  ],

                  // Reviewer notes if rejected or correction requested
                  if (rejectionReason != null && rejectionReason.toString().isNotEmpty) ...[
                    const SizedBox(height: 16),
                    Container(
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        color: const Color(0xFFFEF2F2),
                        borderRadius: BorderRadius.circular(10),
                        border: Border.all(color: const Color(0xFFFECACA)),
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Text(
                            'Reviewer Remarks / Reason:',
                            style: TextStyle(fontWeight: FontWeight.bold, color: Color(0xFFDC2626), fontSize: 13),
                          ),
                          const SizedBox(height: 4),
                          Text(
                            rejectionReason.toString(),
                            style: const TextStyle(color: Color(0xFF7F1D1D), fontSize: 13),
                          ),
                        ],
                      ),
                    ),
                  ],

                  // Receipt Section
                  const SizedBox(height: 20),
                  const Text('Receipt Image', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 14)),
                  const SizedBox(height: 8),
                  if (receiptUrl != null && receiptUrl.toString().isNotEmpty)
                    ClipRRect(
                      borderRadius: BorderRadius.circular(12),
                      child: Image.network(
                        receiptUrl.toString(),
                        height: 220,
                        width: double.infinity,
                        fit: BoxFit.cover,
                        loadingBuilder: (context, child, progress) {
                          if (progress == null) return child;
                          return Container(
                            height: 220,
                            color: Colors.grey.shade100,
                            child: const Center(child: CircularProgressIndicator(color: Color(0xFF25845B))),
                          );
                        },
                        errorBuilder: (context, error, stackTrace) {
                          return Container(
                            height: 120,
                            color: Colors.grey.shade100,
                            child: Center(
                              child: Column(
                                mainAxisAlignment: MainAxisAlignment.center,
                                children: [
                                  Icon(Icons.broken_image, color: Colors.grey.shade400, size: 36),
                                  const SizedBox(height: 6),
                                  Text('Unable to preview receipt', style: TextStyle(color: Colors.grey.shade600, fontSize: 12)),
                                ],
                              ),
                            ),
                          );
                        },
                      ),
                    )
                  else
                    Container(
                      height: 80,
                      decoration: BoxDecoration(
                        color: const Color(0xFFF1F5F9),
                        borderRadius: BorderRadius.circular(10),
                      ),
                      child: Center(
                        child: Text(
                          'No receipt image submitted for this claim.',
                          style: TextStyle(color: Colors.grey.shade600, fontSize: 13),
                        ),
                      ),
                    ),

                  const SizedBox(height: 24),
                ],
              ),
            );
          },
        );
      },
    );
  }

  Widget _buildDetailRow(String label, String value, {bool isHighlight = false}) {
    return Row(
      mainAxisAlignment: MainAxisAlignment.spaceBetween,
      children: [
        Text(label, style: TextStyle(color: Colors.grey.shade600, fontSize: 13)),
        Text(
          value,
          style: TextStyle(
            fontWeight: FontWeight.bold,
            color: isHighlight ? const Color(0xFF16A34A) : const Color(0xFF1E293B),
            fontSize: 13,
          ),
        ),
      ],
    );
  }

  _CategoryConfig _getCategoryConfig(String cat) {
    switch (cat) {
      case 'FUEL':
        return _CategoryConfig('Fuel', Icons.local_gas_station, const Color(0xFFF59E0B));
      case 'MAINTENANCE':
      case 'REPAIR':
        return _CategoryConfig('Maintenance & Repair', Icons.build, const Color(0xFF3B82F6));
      case 'TOLL':
        return _CategoryConfig('Toll Charges', Icons.alt_route, const Color(0xFF8B5CF6));
      case 'PARKING':
        return _CategoryConfig('Parking', Icons.local_parking, const Color(0xFF06B6D4));
      case 'FINE':
      case 'CHALLAN':
        return _CategoryConfig('Challan / Fine', Icons.warning_amber_rounded, const Color(0xFFEF4444));
      case 'FOOD':
      case 'ALLOWANCE':
      case 'DRIVER_ALLOWANCE':
        return _CategoryConfig('Driver Allowance', Icons.restaurant, const Color(0xFF10B981));
      default:
        return _CategoryConfig('Miscellaneous', Icons.receipt_long, const Color(0xFF64748B));
    }
  }

  _StatusConfig _getStatusConfig(String status, {bool isOffline = false}) {
    if (isOffline) {
      return _StatusConfig(
        'Offline Queued',
        Icons.cloud_off,
        const Color(0xFF475569),
        const Color(0xFFF1F5F9),
        const Color(0xFFCBD5E1),
      );
    }
    switch (status) {
      case 'APPROVED':
        return _StatusConfig(
          'Approved',
          Icons.check_circle,
          const Color(0xFF16A34A),
          const Color(0xFFF0FDF4),
          const Color(0xFFBBF7D0),
        );
      case 'REJECTED':
        return _StatusConfig(
          'Rejected',
          Icons.cancel,
          const Color(0xFFDC2626),
          const Color(0xFFFEF2F2),
          const Color(0xFFFECACA),
        );
      case 'CORRECTION_REQUESTED':
      case 'ACTION_REQUIRED':
        return _StatusConfig(
          'Correction Needed',
          Icons.error_outline,
          const Color(0xFF7C3AED),
          const Color(0xFFFAF5FF),
          const Color(0xFFE9D5FF),
        );
      case 'PAID':
        return _StatusConfig(
          'Paid',
          Icons.task_alt,
          const Color(0xFF0D9488),
          const Color(0xFFF0FDFA),
          const Color(0xFF99F6E4),
        );
      case 'PENDING_REVIEW':
      case 'SUBMITTED':
      default:
        return _StatusConfig(
          'Pending Review',
          Icons.access_time_filled,
          const Color(0xFFD97706),
          const Color(0xFFFFFBEB),
          const Color(0xFFFDE68A),
        );
    }
  }
}

class _CategoryConfig {
  final String name;
  final IconData icon;
  final Color color;
  _CategoryConfig(this.name, this.icon, this.color);
}

class _StatusConfig {
  final String label;
  final IconData icon;
  final Color textColor;
  final Color backgroundColor;
  final Color borderColor;
  _StatusConfig(this.label, this.icon, this.textColor, this.backgroundColor, this.borderColor);
}
