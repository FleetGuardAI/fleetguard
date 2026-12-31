import 'package:flutter/material.dart';
import 'invite_driver_screen.dart';

/// Legacy route entry point replaced by QR & WhatsApp driver onboarding.
class AddDriverScreen extends StatelessWidget {
  const AddDriverScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return const InviteDriverScreen();
  }
}
