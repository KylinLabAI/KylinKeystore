import XCTest
@testable import sampleIOSSwiftTest

/// E2E-23 on the iOS simulator: the app bundle carries the statically linked
/// `.xcframework` slice and every smoke case runs in-process against the real
/// iOS Keychain.
final class SampleTests: XCTestCase {
    func testMobileSmoke() throws {
        let report = SelfTest.run()
        for line in report.lines {
            print(line)
        }
        if report.failed == 0 {
            print("case=E2E-23 result=pass reason=ok")
        } else {
            let firstFailure = report.lines.first { $0.hasPrefix("FAIL") } ?? "unknown"
            print("case=E2E-23 result=fail reason=\(firstFailure.replacingOccurrences(of: " ", with: "_"))")
        }
        XCTAssertEqual(report.failed, 0, "E2E-23 reported failures")
        XCTAssertEqual(report.total, 7)
    }
}
