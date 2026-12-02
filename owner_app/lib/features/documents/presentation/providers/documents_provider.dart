import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../data/documents_repository.dart';

final docFilterProvider = StateProvider<String>((ref) => 'ALL');

final ownerDocumentExpirySummaryProvider = FutureProvider.autoDispose<Map<String, dynamic>>((ref) async {
  return ref.watch(ownerDocumentsRepositoryProvider).getExpirySummary();
});

final ownerDocumentsListProvider = FutureProvider.autoDispose<List<Map<String, dynamic>>>((ref) async {
  final filter = ref.watch(docFilterProvider);
  final repo = ref.watch(ownerDocumentsRepositoryProvider);
  if (filter == 'PENDING') {
    return repo.listDocuments(verificationStatus: 'PENDING');
  }
  return repo.listDocuments(expiryStatus: filter);
});
