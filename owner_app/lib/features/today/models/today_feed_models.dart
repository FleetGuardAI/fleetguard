class TodaySummary {
  final int leaksCaughtMtdInr;
  final int pendingCount;
  final int activeTrucks;
  final int totalTrucks;
  final String? briefingAudioUrl;
  final String briefingPreviewText;

  const TodaySummary({
    required this.leaksCaughtMtdInr,
    required this.pendingCount,
    required this.activeTrucks,
    required this.totalTrucks,
    this.briefingAudioUrl,
    required this.briefingPreviewText,
  });

  factory TodaySummary.fromJson(Map<String, dynamic> json) {
    return TodaySummary(
      leaksCaughtMtdInr: (json['leaks_caught_mtd_inr'] as num?)?.toInt() ?? 0,
      pendingCount: (json['pending_count'] as num?)?.toInt() ?? 0,
      activeTrucks: (json['active_trucks'] as num?)?.toInt() ?? 0,
      totalTrucks: (json['total_trucks'] as num?)?.toInt() ?? 0,
      briefingAudioUrl: json['briefing_audio_url']?.toString(),
      briefingPreviewText: (json['briefing_preview_text'] ??
              'Aaj sab clear hai — koi pending action nahi hai.')
          .toString(),
    );
  }

  Map<String, dynamic> toJson() => {
        'leaks_caught_mtd_inr': leaksCaughtMtdInr,
        'pending_count': pendingCount,
        'active_trucks': activeTrucks,
        'total_trucks': totalTrucks,
        'briefing_audio_url': briefingAudioUrl,
        'briefing_preview_text': briefingPreviewText,
      };

  TodaySummary copyWith({
    int? leaksCaughtMtdInr,
    int? pendingCount,
    int? activeTrucks,
    int? totalTrucks,
    String? briefingAudioUrl,
    String? briefingPreviewText,
  }) {
    return TodaySummary(
      leaksCaughtMtdInr: leaksCaughtMtdInr ?? this.leaksCaughtMtdInr,
      pendingCount: pendingCount ?? this.pendingCount,
      activeTrucks: activeTrucks ?? this.activeTrucks,
      totalTrucks: totalTrucks ?? this.totalTrucks,
      briefingAudioUrl: briefingAudioUrl ?? this.briefingAudioUrl,
      briefingPreviewText: briefingPreviewText ?? this.briefingPreviewText,
    );
  }
}

class TodayActionCard {
  final String id;
  final String cardType; // FUEL_LEAK | GPS_DROPOUT | SETTLEMENT_READY | COMPLIANCE_EXPIRY
  final String title;
  final String explanation;
  final int rupeeImpact;
  final String? evidenceUrl;
  final String? driverPhone;
  final int? vehicleId;
  final String? docType;
  final String? expiryDate;
  final int? daysRemaining;
  final String? severity;

  const TodayActionCard({
    required this.id,
    required this.cardType,
    required this.title,
    required this.explanation,
    required this.rupeeImpact,
    this.evidenceUrl,
    this.driverPhone,
    this.vehicleId,
    this.docType,
    this.expiryDate,
    this.daysRemaining,
    this.severity,
  });

  factory TodayActionCard.fromJson(Map<String, dynamic> json) {
    return TodayActionCard(
      id: (json['id'] ?? '').toString(),
      cardType: (json['card_type'] ?? 'FUEL_LEAK').toString().toUpperCase(),
      title: (json['title'] ?? 'Pending Action').toString(),
      explanation: (json['explanation'] ?? '').toString(),
      rupeeImpact: (json['rupee_impact'] as num?)?.toInt() ?? 0,
      evidenceUrl: json['evidence_url']?.toString(),
      driverPhone: json['driver_phone']?.toString(),
      vehicleId: (json['vehicle_id'] as num?)?.toInt(),
      docType: json['doc_type']?.toString(),
      expiryDate: json['expiry_date']?.toString(),
      daysRemaining: (json['days_remaining'] as num?)?.toInt(),
      severity: json['severity']?.toString(),
    );
  }

  Map<String, dynamic> toJson() => {
        'id': id,
        'card_type': cardType,
        'title': title,
        'explanation': explanation,
        'rupee_impact': rupeeImpact,
        'evidence_url': evidenceUrl,
        'driver_phone': driverPhone,
        if (vehicleId != null) 'vehicle_id': vehicleId,
        if (docType != null) 'doc_type': docType,
        if (expiryDate != null) 'expiry_date': expiryDate,
        if (daysRemaining != null) 'days_remaining': daysRemaining,
        if (severity != null) 'severity': severity,
      };
}

class ActiveTripPreview {
  final String tripId;
  final String vehicleNumber;
  final String routeLabel;
  final String statusPill; // On Time | GPS Offline | Bill Pending

  const ActiveTripPreview({
    required this.tripId,
    required this.vehicleNumber,
    required this.routeLabel,
    required this.statusPill,
  });

  factory ActiveTripPreview.fromJson(Map<String, dynamic> json) {
    return ActiveTripPreview(
      tripId: (json['trip_id'] ?? '').toString(),
      vehicleNumber: (json['vehicle_number'] ?? 'Unassigned').toString(),
      routeLabel: (json['route_label'] ?? '').toString(),
      statusPill: (json['status_pill'] ?? 'On Time').toString(),
    );
  }

  Map<String, dynamic> toJson() => {
        'trip_id': tripId,
        'vehicle_number': vehicleNumber,
        'route_label': routeLabel,
        'status_pill': statusPill,
      };
}

class TodayFeedData {
  final TodaySummary summary;
  final List<TodayActionCard> actionCards;
  final List<ActiveTripPreview> activeTripsPreview;
  final bool isFromCache;

  const TodayFeedData({
    required this.summary,
    required this.actionCards,
    required this.activeTripsPreview,
    this.isFromCache = false,
  });

  factory TodayFeedData.fromJson(
    Map<String, dynamic> json, {
    bool isFromCache = false,
  }) {
    final summaryMap = json['summary'] is Map
        ? Map<String, dynamic>.from(json['summary'] as Map)
        : <String, dynamic>{};
    final rawCards = json['action_cards'] is List
        ? json['action_cards'] as List
        : const [];
    final rawTrips = json['active_trips_preview'] is List
        ? json['active_trips_preview'] as List
        : const [];

    return TodayFeedData(
      summary: TodaySummary.fromJson(summaryMap),
      actionCards: rawCards
          .whereType<Map>()
          .map((e) => TodayActionCard.fromJson(Map<String, dynamic>.from(e)))
          .toList(),
      activeTripsPreview: rawTrips
          .whereType<Map>()
          .map((e) => ActiveTripPreview.fromJson(Map<String, dynamic>.from(e)))
          .toList(),
      isFromCache: isFromCache,
    );
  }

  Map<String, dynamic> toJson() => {
        'summary': summary.toJson(),
        'action_cards': actionCards.map((c) => c.toJson()).toList(),
        'active_trips_preview':
            activeTripsPreview.map((t) => t.toJson()).toList(),
      };

  TodayFeedData copyWith({
    TodaySummary? summary,
    List<TodayActionCard>? actionCards,
    List<ActiveTripPreview>? activeTripsPreview,
    bool? isFromCache,
  }) {
    return TodayFeedData(
      summary: summary ?? this.summary,
      actionCards: actionCards ?? this.actionCards,
      activeTripsPreview: activeTripsPreview ?? this.activeTripsPreview,
      isFromCache: isFromCache ?? this.isFromCache,
    );
  }
}
