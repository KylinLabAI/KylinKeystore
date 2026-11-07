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

  # The iOS slice is a static library; Dart FFI has no ObjC symbol referencing
  # it, so `-force_load` keeps every object in the link.
  s.vendored_libraries = 'Frameworks/libkylinkeystore.a'
  s.pod_target_xcconfig = {
    'DEFINES_MODULE' => 'YES',
    'EXCLUDED_ARCHS[sdk=iphonesimulator*]' => 'i386',
    'OTHER_LDFLAGS' => '-force_load "${PODS_TARGET_SRCROOT}/Frameworks/libkylinkeystore.a" -framework Security -framework CoreFoundation'
  }
  s.swift_version = '5.0'
end
