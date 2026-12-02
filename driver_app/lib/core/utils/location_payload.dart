int? validBatteryPercent(Object? value) {
  if (value is! num || !value.isFinite || value < 0 || value > 100) {
    return null;
  }
  return value.round();
}
