#
# KylinKeystore Flutter packaging (iOS).
#
# Stage the slice first:
#   python3 scripts/build.py build --platform ios-arm64 --lang rust
#   cp <stage>/lib/libkylinkeystore.a  ios/Frameworks/
#   cp <stage>/include/kylinkeystore.h ios/Frameworks/include/
#
Pod::Spec.new do |s|
  s.name             = 'kylinkeystore_flutter'
  s.version          = '0.1.0'
  s.summary          = 'KylinKeystore Flutter packaging (Android + iOS).'
  s.description      = <<-DESC
Flutter packaging for the KylinKeystore Dart FFI binding. The Dart API and the
C ABI surface live in the `kylinkeystore` package.
                       DESC
  s.homepage         = 'https://gitee.com/KylinLab/KylinKeystore'
  s.license          = { :type => 'Apache-2.0' }
  s.author           = { 'KylinLab' => 'dev@kylinlab.ai' }
  s.source           = { :path => '.' }
  s.source_files     = 'kylinkeystore_flutter/Sources/kylinkeystore_flutter/**/*'
  s.dependency 'Flutter'
  s.platform         = :ios, '15.0'

  # The iOS slice is a static xcframework (device + simulator); Dart FFI has no
  # symbol reference at link time, so the archive is force-loaded into the app.
  s.vendored_frameworks = 'Frameworks/KylinKeystore.xcframework'
  s.pod_target_xcconfig = {
    'DEFINES_MODULE' => 'YES',
    'EXCLUDED_ARCHS[sdk=iphonesimulator*]' => 'i386',
  }
  # `pod_target_xcconfig` does not reach the app's link step for a vendored
  # static library, so the force-load flag belongs to the user target. The
  # original slice is referenced (not CocoaPods' copy step) so Xcode sees the
  # file during build planning; Flutter stages plugins under `.symlinks/`.
  s.user_target_xcconfig = {
    'OTHER_LDFLAGS[sdk=iphonesimulator*]' => '$(inherited) -Wl,-export_dynamic ' \
      '-force_load "$(SRCROOT)/.symlinks/plugins/kylinkeystore_flutter/ios/Frameworks/KylinKeystore.xcframework/ios-arm64_x86_64-simulator/libkylinkeystore.a" ' \
      '-framework Security -framework CoreFoundation',
    'OTHER_LDFLAGS[sdk=iphoneos*]' => '$(inherited) -Wl,-export_dynamic ' \
      '-force_load "$(SRCROOT)/.symlinks/plugins/kylinkeystore_flutter/ios/Frameworks/KylinKeystore.xcframework/ios-arm64/libkylinkeystore.a" ' \
      '-framework Security -framework CoreFoundation',
  }
  s.swift_version = '5.0'
end
