import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:shared_preferences/shared_preferences.dart';

enum DriverLocale { en, hi }

const String _kDriverLocalePrefsKey = 'driver_app_locale';

class DriverStrings {
  const DriverStrings(this.locale);

  final DriverLocale locale;
  bool get isHindi => locale == DriverLocale.hi;

  String get appTitle => 'SC1 Driver';
  String get englishLabel => 'English';
  String get hindiLabel => 'हिन्दी';

  String greeting(String name) =>
      isHindi ? 'नमस्ते, $name' : 'Namaste, $name';

  String get sos => 'SOS';
  String get truckAndTrip => isHindi ? 'ट्रक और ट्रिप' : 'Truck & Trip';
  String get tripActive => isHindi ? 'ट्रिप चालू' : 'Trip Active';
  String get tripPaused => isHindi ? 'ट्रिप रुकी है' : 'Trip Paused';
  String get inTransit => isHindi ? 'चल रही है' : 'In Transit';
  String get pauseTrip => isHindi ? 'ट्रिप रोकें' : 'Pause Trip';
  String get resumeTrip => isHindi ? 'ट्रिप फिर शुरू करें' : 'Resume Trip';
  String get completeTrip => isHindi ? 'ट्रिप पूरी करें' : 'Complete Trip';
  String get startTrip => isHindi ? 'ट्रिप शुरू करें' : 'Start Trip';
  String get noActiveTrip =>
      isHindi ? 'कोई सक्रिय ट्रिप नहीं' : 'No Active Trip';
  String get noActiveTripSub => isHindi
      ? 'नई ट्रिप शुरू करने के लिए नीचे दबाएं'
      : 'Tap below to start your assigned trip';
  String get noVehicleAssigned =>
      isHindi ? 'कोई ट्रक असाइन नहीं' : 'No truck assigned';

  String get odometerAndDiesel =>
      isHindi ? 'ओडोमीटर और डीजल' : 'Odometer & Diesel';
  String get odometer => isHindi ? 'ओडोमीटर' : 'Odometer';
  String get uploadPhoto => isHindi ? 'फोटो अपलोड' : 'Upload Photo';
  String get logDieselBill => isHindi ? 'डीजल बिल डालें' : 'Log Diesel Bill';
  String get logCashExpense =>
      isHindi ? 'नकद खर्चा लिखें' : 'Log Cash Expense';
  String get cashExpenseSub =>
      isHindi ? '(टोल, खाना, रिपेयर)' : '(Toll, Food, Repair)';

  String ownerMessage(String owner) =>
      isHindi ? 'मालिक का संदेश ($owner):' : 'Owner Message ($owner):';

  String get gpsWarning => isHindi
      ? 'फोन का जीपीएस चेक करें - कनेक्शन बंद है'
      : 'Check phone GPS - connection is inactive';

  String get callOwner => isHindi ? 'मालिक को कॉल करें' : 'Call Owner';
  String get helpSupport => isHindi ? 'मदद और सहायता' : 'Help & Support';

  String get navMyTrip => isHindi ? 'मेरी ट्रिप' : 'My Trip';
  String get navExpenses => isHindi ? 'खर्चे' : 'Expenses';
  String get navMyTruck => isHindi ? 'मेरा ट्रक' : 'My Truck';
  String get navHelp => isHindi ? 'मदद' : 'Help';

  // Dialog & action helpers
  String get completeTripConfirmTitle =>
      isHindi ? 'ट्रिप पूरी करें?' : 'Complete Trip?';
  String get completeTripConfirmBody => isHindi
      ? 'क्या आप इस ट्रिप को पूरा मार्क करना चाहते हैं?'
      : 'Are you sure you want to mark this trip as completed?';
  String get cancel => isHindi ? 'रद्द करें' : 'Cancel';
  String get confirm => isHindi ? 'पुष्टि करें' : 'Confirm';
  String get emergencySheetTitle =>
      isHindi ? 'आपातकालीन सहायता (SOS)' : 'Emergency Assistance (SOS)';
  String get emergencyHelpline =>
      isHindi ? 'आपातकालीन हेल्पलाइन (112)' : 'Emergency Helpline (112)';
  String get openFullSos =>
      isHindi ? 'लाइव SOS अलर्ट भेजें' : 'Send Live SOS Alert';
  String get ownerPhoneUnavailable => isHindi
      ? 'मालिक का फोन नंबर उपलब्ध नहीं है'
      : 'Owner phone number is unavailable';
  String get retry => isHindi ? 'फिर से कोशिश करें' : 'Retry';
  String get loading => isHindi ? 'लोड हो रहा है...' : 'Loading...';
}

class DriverLocaleController extends StateNotifier<DriverLocale> {
  DriverLocaleController({DriverLocale initialLocale = DriverLocale.en})
      : super(initialLocale) {
    loadLocale();
  }

  Future<void> loadLocale() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final saved = prefs.getString(_kDriverLocalePrefsKey);
      if (saved == 'hi') {
        state = DriverLocale.hi;
      } else if (saved == 'en') {
        state = DriverLocale.en;
      }
    } catch (_) {
      // Keep current locale if preferences are unavailable
    }
  }

  Future<void> setLocale(DriverLocale locale) async {
    state = locale;
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(
        _kDriverLocalePrefsKey,
        locale == DriverLocale.hi ? 'hi' : 'en',
      );
    } catch (_) {
      // Ignore persistence errors so UI toggle always remains responsive
    }
  }

  Locale get flutterLocale =>
      state == DriverLocale.hi ? const Locale('hi') : const Locale('en');
}

final driverLocaleProvider =
    StateNotifierProvider<DriverLocaleController, DriverLocale>(
  (ref) => DriverLocaleController(),
);

final driverStringsProvider = Provider<DriverStrings>((ref) {
  final locale = ref.watch(driverLocaleProvider);
  return DriverStrings(locale);
});
