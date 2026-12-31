/// All API endpoint constants — single source of truth
class ApiEndpoints {
  ApiEndpoints._();

  // --- Driver App Auth ---
  static const String verifyInvite = '/api/v1/driver-app/verify-invite';
  static String driverMobileInviteLookup(String inviteCode) => '/api/v1/driver-mobile/invites/$inviteCode';
  static String driverMobileInviteAccept(String inviteCode) => '/api/v1/driver-mobile/invites/$inviteCode/accept';
  static const String sendOtp = '/api/v1/driver-app/send-otp';
  static const String resendOtp = '/api/v1/driver-app/resend-otp';
  static const String verifyOtp = '/api/v1/driver-app/verify-otp';
  static const String refreshToken = '/api/v1/driver-app/refresh-token';
  static const String resolveQr = '/api/v1/driver-app/qr/resolve';
  static const String fleetTransfer = '/api/v1/driver-app/fleet-transfer';
  static const String driverRegister = '/api/v1/driver-app/register';
  static const String uploadDocument = '/api/v1/driver-app/upload-document';
  static const String faceVerify = '/api/v1/driver-app/face-verify';
  static const String driverMe = '/api/v1/driver-app/me';
  static const String driverProfile = '/api/v1/driver-app/profile';
  static const String updateFcmToken = '/api/v1/driver-app/fcm-token';

  // --- Duty Management ---
  static const String dutyStart = '/api/v1/driver-app/duty/start';
  static const String dutyEnd = '/api/v1/driver-app/duty/end';
  static const String dutyBreak = '/api/v1/driver-app/duty/break';
  static const String dutyResume = '/api/v1/driver-app/duty/resume';

  // --- Trips ---
  static const String todayTrips = '/api/v1/driver-app/trips/today';
  static const String tripHistory = '/api/v1/driver-app/trips/history';
  static String tripDetail(int id) => '/api/v1/driver-app/trips/$id';
  static String tripAccept(int id) => '/api/v1/driver-app/trips/$id/accept';
  static String tripStart(int id) => '/api/v1/driver-app/trips/$id/start';
  static String tripPause(int id) => '/api/v1/driver-app/trips/$id/pause';
  static String tripResume(int id) => '/api/v1/driver-app/trips/$id/resume';
  static String tripDelay(int id) => '/api/v1/driver-app/trips/$id/delay';
  static String tripComplete(int id) => '/api/v1/driver-app/trips/$id/complete';
  static String tripStartSelfie(int id) => '/api/v1/driver-app/trips/$id/start-selfie';
  static String tripActiveRoute(int id) => '/api/v1/trips/$id/routes/active';
  static String tripDeviation(int id) => '/api/v1/driver-app/trips/$id/deviation-explanation';

  // --- Vehicle ---
  static const String assignedVehicle = '/api/v1/driver-app/vehicle';

  // --- Location ---
  static const String locationBatch = '/api/v1/driver-app/location/batch';

  // --- Expenses & Submissions ---
  static const String driverExpenses = '/api/v1/driver-app/expenses';
  static const String myExpenses = '/api/v1/expenses/driver/my-expenses';
  static const String expenseOcr = '/api/v1/driver-app/expenses/ocr';
  static const String expenseReceiptUpload = '/api/v1/expenses/receipt/upload';
  static const String driverSubmissionReceipt = '/api/v1/driver/submissions/receipt';
  static String expenseUpdate(int id) => '/api/v1/driver-app/expenses/$id';
  static String expenseResubmit(int id) => '/api/v1/driver-app/expenses/$id/resubmit';

  // --- Inspections ---
  static const String driverInspections = '/api/v1/driver-app/inspections';

  // --- POD ---
  static String pod(int tripId) => '/api/v1/driver-app/pod/$tripId';

  // --- Emergency, Breakdowns & Support ---
  static const String sos = '/api/v1/driver-app/sos';
  static const String sosResolveActive = '/api/v1/driver-app/sos/resolve-active';
  static const String activeSos = '/api/v1/driver-app/sos/active';
  static const String assistance = '/api/v1/driver-app/assistance';
  static String assistanceMessages(int ticketId) => '/api/v1/driver-app/assistance/$ticketId/messages';
  static String assistanceReopen(int ticketId) => '/api/v1/driver-app/assistance/$ticketId/reopen';
  static const String breakdowns = '/api/v1/driver-app/breakdowns';

  // --- Wallet ---
  static const String wallet = '/api/v1/driver-app/wallet';
  static const String advanceRequest = '/api/v1/driver-app/wallet/advance-request';

  // --- Documents ---
  static const String driverDocuments = '/api/v1/driver-app/documents';

  // --- Notifications ---
  static const String notifications = '/api/v1/driver-app/notifications';
  static String notificationRead(int id) => '/api/v1/driver-app/notifications/$id/read';

  // --- WebSocket ---
  static String driverWs(int driverId) => '/api/v1/ws/driver/$driverId';
}
