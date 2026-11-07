import Flutter

/// The plugin exists only for Android's Keystore-context initialisation. On iOS
/// the static slice is linked into Runner, so registration is a no-op.
public class KylinkeystoreFlutterPlugin: NSObject, FlutterPlugin {
  public static func register(with registrar: FlutterPluginRegistrar) {}
}
