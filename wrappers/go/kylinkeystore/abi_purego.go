//go:build darwin || linux

package kylinkeystore

// pureGoService must stay equal to core::SERVICE: the pure-Go backends and the
// Rust core have to address the same OS keystore entries.
const pureGoService = "kylinkeystore"

// pureGoBackendName mirrors core::BACKEND_NAME — both pure-Go backends talk to
// the same OS keystore the Rust core uses.
const pureGoBackendName = "os-keystore"

// writeValue copies value into buf followed by the NUL terminator the C ABI
// promises, and reports the bytes written without the terminator. A short
// buffer returns cErrBufferTooSmall without touching buf or the length, exactly
// like core's write_out.
func writeValue(buf []byte, value string) (int, int) {
	if len(buf) < len(value)+1 {
		return cErrBufferTooSmall, 0
	}
	n := copy(buf, value)
	buf[n] = 0
	return cOK, n
}

// writeBackendName implements the C ABI's backend-name buffer contract.
func writeBackendName(buf []byte) int {
	code, _ := writeValue(buf, pureGoBackendName)
	return code
}
