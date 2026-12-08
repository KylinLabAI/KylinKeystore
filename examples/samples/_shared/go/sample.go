// Package shared implements the desktop sample CLI contract for the Go
// samples (`sampleWinGoTest`, `sampleLinuxGoTest`, `sampleMacGoTest`).
//
// Build input: the packaged core slice (loaded at run time from the app-owned
// bundle) + the Go wrapper source (`wrappers/go/kylinkeystore`), never the
// repo's `core/src`.
//
// CLI contract (plan §3.1/§3.2): `--self-test`, `--backend`, `--set <name>`
// (value on stdin), `--get <name>` (size + SHA-256 only), `--delete <name>`,
// `--exists <name>`. Exit codes: 0 pass, 1 assertion/operation failure,
// 2 core library not loadable, 3 backend unavailable.
package shared

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"strings"
	"time"

	"gitee.com/KylinLab/KylinKeystore/wrappers/go/kylinkeystore"
)

const (
	mask     = "****"
	sentinel = "sentinel-do-not-print-7f3a"
	usage    = "usage: sample --self-test | --backend | --set <name> (value on stdin) | " +
		"--get <name> | --delete <name> | --exists <name>"
)

var (
	longValue    = strings.Repeat("k", 1200)
	unicodeValue = "密钥-🔑-café-ß-日本語"
)

// A case this single-process CLI cannot run; `reason` names its owner.
type skipError struct{ reason string }

func (s skipError) Error() string { return s.reason }

// A failed sample assertion.
type assertion struct{ reason string }

func (a assertion) Error() string { return a.reason }

func check(condition bool, reason string) error {
	if condition {
		return nil
	}
	return assertion{reason: reason}
}

func emit(caseID, result, reason string) {
	fmt.Printf("case=%s result=%s reason=%s\n", caseID, result, reason)
}

func runCase(caseID string, body func() error) bool {
	err := body()
	if err != nil {
		var skip skipError
		var ksErr *kylinkeystore.Error
		switch {
		case errors.As(err, &skip):
			emit(caseID, "skip", skip.reason)
			return true
		case errors.As(err, &ksErr):
			emit(caseID, "fail", ksErr.Code)
			return false
		default:
			var failed assertion
			if errors.As(err, &failed) {
				emit(caseID, "fail", failed.reason)
			} else {
				emit(caseID, "fail", "unexpected_error")
			}
			return false
		}
	}
	emit(caseID, "pass", "ok")
	return true
}

func namespace() string {
	return fmt.Sprintf("kylinkeystore-sample-go-%d-%d", time.Now().UnixNano(), os.Getpid())
}

func selfTest() int {
	base := namespace()
	created := make([]string, 0, 16)

	name := func(suffix string) string {
		full := base + "." + suffix
		created = append(created, full)
		return full
	}

	roundTrip := func(value, suffix string) error {
		entry := name(suffix)
		_ = kylinkeystore.Delete(entry)
		if present, err := kylinkeystore.Exists(entry); err != nil {
			return err
		} else if err := check(!present, "entry must not exist before set"); err != nil {
			return err
		}
		if err := kylinkeystore.Set(entry, value); err != nil {
			return err
		}
		if present, err := kylinkeystore.Exists(entry); err != nil {
			return err
		} else if err := check(present, "entry must exist after set"); err != nil {
			return err
		}
		secret, err := kylinkeystore.Get(entry)
		if err != nil {
			return err
		}
		if err := check(secret.Expose() == value, "round trip value mismatch"); err != nil {
			return err
		}
		if err := kylinkeystore.Delete(entry); err != nil {
			return err
		}
		if present, err := kylinkeystore.Exists(entry); err != nil {
			return err
		} else if err := check(!present, "entry must be gone after delete"); err != nil {
			return err
		}
		return nil
	}

	outcomes := make([]bool, 0, 15)
	outcomes = append(outcomes, runCase("E2E-01", func() error {
		backend, err := kylinkeystore.BackendName()
		if err != nil {
			return err
		}
		return check(backend != "", "backend name is empty")
	}))
	outcomes = append(outcomes, runCase("E2E-02", func() error {
		backend, err := kylinkeystore.BackendName()
		if err != nil {
			return err
		}
		return check(backend == "os-keystore", "unexpected backend "+backend)
	}))
	outcomes = append(outcomes, runCase("E2E-03", func() error {
		return roundTrip("correct horse battery staple", "round-trip")
	}))
	outcomes = append(outcomes, runCase("E2E-04", func() error {
		entry := name("overwrite")
		if err := kylinkeystore.Set(entry, "first"); err != nil {
			return err
		}
		if err := kylinkeystore.Set(entry, "second"); err != nil {
			return err
		}
		secret, err := kylinkeystore.Get(entry)
		if err != nil {
			return err
		}
		return check(secret.Expose() == "second", "overwrite did not take effect")
	}))
	outcomes = append(outcomes, runCase("E2E-05", func() error {
		entry := name("missing")
		_ = kylinkeystore.Delete(entry)
		_, err := kylinkeystore.Get(entry)
		var ksErr *kylinkeystore.Error
		if !errors.As(err, &ksErr) {
			return assertion{reason: "get of a missing entry must fail"}
		}
		if err := check(ksErr.Code == kylinkeystore.CodeNotFound, "expected not_found"); err != nil {
			return err
		}
		if err := kylinkeystore.Set(entry, "usable"); err != nil {
			return err
		}
		secret, err := kylinkeystore.Get(entry)
		if err != nil {
			return err
		}
		return check(secret.Expose() == "usable", "entry unusable after not_found")
	}))
	outcomes = append(outcomes, runCase("E2E-06", func() error {
		entry := name("delete-idempotent")
		if err := kylinkeystore.Delete(entry); err != nil {
			return err
		}
		if err := kylinkeystore.Delete(entry); err != nil {
			return err
		}
		present, err := kylinkeystore.Exists(entry)
		if err != nil {
			return err
		}
		return check(!present, "entry must not exist")
	}))
	outcomes = append(outcomes, runCase("E2E-07", func() error {
		present := name("exists-present")
		absent := name("exists-absent")
		if err := kylinkeystore.Set(present, "v"); err != nil {
			return err
		}
		_ = kylinkeystore.Delete(absent)
		has, err := kylinkeystore.Exists(present)
		if err != nil {
			return err
		}
		if err := check(has, "present entry reports exists=false"); err != nil {
			return err
		}
		has, err = kylinkeystore.Exists(absent)
		if err != nil {
			return err
		}
		return check(!has, "absent entry reports exists=true")
	}))
	outcomes = append(outcomes, runCase("E2E-08", func() error {
		entry := name("empty")
		if err := kylinkeystore.Set(entry, ""); err != nil {
			return err
		}
		secret, err := kylinkeystore.Get(entry)
		if err != nil {
			return err
		}
		if err := check(secret.Expose() == "", "empty value mismatch"); err != nil {
			return err
		}
		if err := check(secret.IsEmpty(), "IsEmpty must be true"); err != nil {
			return err
		}
		present, err := kylinkeystore.Exists(entry)
		if err != nil {
			return err
		}
		return check(present, "empty value must still exist")
	}))
	outcomes = append(outcomes, runCase("E2E-09", func() error {
		return roundTrip(unicodeValue, "unicode")
	}))
	outcomes = append(outcomes, runCase("E2E-10", func() error {
		return roundTrip(longValue, "long")
	}))
	outcomes = append(outcomes, runCase("E2E-11", func() error {
		entry := name("embedded-nul")
		err := kylinkeystore.Set(entry, "a\x00b")
		var ksErr *kylinkeystore.Error
		if !errors.As(err, &ksErr) {
			return assertion{reason: "an embedded NUL must be rejected"}
		}
		if err := check(ksErr.Code == kylinkeystore.CodeInvalidArgument, "expected invalid_arg"); err != nil {
			return err
		}
		present, err := kylinkeystore.Exists(entry)
		if err != nil {
			return err
		}
		return check(!present, "rejected value must not be stored")
	}))
	outcomes = append(outcomes, runCase("E2E-12", func() error {
		entry := name("invalid-utf8")
		err := kylinkeystore.Set(entry, "\xff\xfe")
		var ksErr *kylinkeystore.Error
		if !errors.As(err, &ksErr) {
			return assertion{reason: "invalid UTF-8 must be rejected"}
		}
		if err := check(ksErr.Code == kylinkeystore.CodeInvalidUTF8, "expected invalid_utf8"); err != nil {
			return err
		}
		present, err := kylinkeystore.Exists(entry)
		if err != nil {
			return err
		}
		return check(!present, "rejected value must not be stored")
	}))
	outcomes = append(outcomes, runCase("E2E-13", func() error {
		return skipError{reason: "cross_language_harness"}
	}))
	outcomes = append(outcomes, runCase("E2E-14", func() error {
		entry := name("masking")
		if err := kylinkeystore.Set(entry, sentinel); err != nil {
			return err
		}
		secret, err := kylinkeystore.Get(entry)
		if err != nil {
			return err
		}
		if err := check(secret.Expose() == sentinel, "expose must return the value"); err != nil {
			return err
		}
		if err := check(secret.String() == mask, "String must be masked"); err != nil {
			return err
		}
		for _, rendering := range []string{
			fmt.Sprintf("%v", secret),
			fmt.Sprintf("%s", secret),
			fmt.Sprintf("%#v", secret),
			secret.GoString(),
		} {
			if err := check(!strings.Contains(rendering, sentinel), "rendering leaked the value"); err != nil {
				return err
			}
		}
		encoded, err := json.Marshal(secret)
		if err != nil {
			return err
		}
		return check(!strings.Contains(string(encoded), sentinel), "JSON leaked the value")
	}))
	outcomes = append(outcomes, runCase("E2E-15", func() error {
		entry := name("error-text")
		if err := kylinkeystore.Set(entry, sentinel); err != nil {
			return err
		}
		missing := name("error-text-missing")
		_ = kylinkeystore.Delete(missing)
		_, err := kylinkeystore.Get(missing)
		var ksErr *kylinkeystore.Error
		if !errors.As(err, &ksErr) {
			return assertion{reason: "a missing entry must report an error"}
		}
		if err := check(ksErr.Code == kylinkeystore.CodeNotFound, "expected not_found"); err != nil {
			return err
		}
		if err := check(!strings.Contains(err.Error(), sentinel), "error text leaked the value"); err != nil {
			return err
		}
		err = kylinkeystore.Set(missing, sentinel+"\x00")
		if !errors.As(err, &ksErr) {
			return assertion{reason: "an embedded NUL must report an error"}
		}
		return check(!strings.Contains(err.Error(), sentinel), "error text leaked the value")
	}))

	emit("E2E-16", "skip", "thread_harness")
	emit("E2E-17", "skip", "requires_no_dbus_session")
	emit("E2E-18", "skip", "multi_process_harness")

	for _, entry := range created {
		_ = kylinkeystore.Delete(entry)
	}
	for _, outcome := range outcomes {
		if !outcome {
			return 1
		}
	}
	return 0
}

func readStdinValue() string {
	data, err := io.ReadAll(os.Stdin)
	if err != nil {
		return ""
	}
	text := string(data)
	text = strings.TrimSuffix(text, "\r\n")
	text = strings.TrimSuffix(text, "\n")
	return text
}

func loadFailureExit(err error) int {
	var ksErr *kylinkeystore.Error
	if errors.As(err, &ksErr) && ksErr.Code == kylinkeystore.CodeBackendUnavailable && ksErr.Op != "load" {
		return 3
	}
	return 2
}

func operationFailure(err error) int {
	var ksErr *kylinkeystore.Error
	if errors.As(err, &ksErr) && ksErr.Code == kylinkeystore.CodeBackendUnavailable {
		return 3
	}
	return 1
}

// Main runs the CLI contract and returns the process exit code.
func Main(args []string) int {
	if len(args) == 0 || args[0] == "-h" || args[0] == "--help" {
		fmt.Println(usage)
		return 0
	}
	op := args[0]

	if _, err := kylinkeystore.BackendName(); err != nil {
		fmt.Fprintf(os.Stderr, "kylinkeystore: %v\n", err)
		return loadFailureExit(err)
	}

	switch op {
	case "--self-test":
		return selfTest()
	case "--backend":
		backend, err := kylinkeystore.BackendName()
		if err != nil {
			fmt.Fprintf(os.Stderr, "kylinkeystore: %v\n", err)
			return operationFailure(err)
		}
		fmt.Println(backend)
		return 0
	case "--set":
		if len(args) != 2 {
			fmt.Fprintln(os.Stderr, usage)
			return 1
		}
		if err := kylinkeystore.Set(args[1], readStdinValue()); err != nil {
			fmt.Fprintf(os.Stderr, "kylinkeystore --set: %v\n", err)
			return operationFailure(err)
		}
		fmt.Println("ok")
		return 0
	case "--get":
		if len(args) != 2 {
			fmt.Fprintln(os.Stderr, usage)
			return 1
		}
		secret, err := kylinkeystore.Get(args[1])
		if err != nil {
			fmt.Fprintf(os.Stderr, "kylinkeystore --get: %v\n", err)
			return operationFailure(err)
		}
		value := secret.Expose()
		digest := sha256.Sum256([]byte(value))
		fmt.Printf("size=%d sha256=%s\n", len(value), hex.EncodeToString(digest[:])[:16])
		return 0
	case "--delete":
		if len(args) != 2 {
			fmt.Fprintln(os.Stderr, usage)
			return 1
		}
		if err := kylinkeystore.Delete(args[1]); err != nil {
			fmt.Fprintf(os.Stderr, "kylinkeystore --delete: %v\n", err)
			return operationFailure(err)
		}
		fmt.Println("ok")
		return 0
	case "--exists":
		if len(args) != 2 {
			fmt.Fprintln(os.Stderr, usage)
			return 1
		}
		present, err := kylinkeystore.Exists(args[1])
		if err != nil {
			fmt.Fprintf(os.Stderr, "kylinkeystore --exists: %v\n", err)
			return operationFailure(err)
		}
		fmt.Printf("exists=%t\n", present)
		return 0
	default:
		fmt.Fprintln(os.Stderr, usage)
		return 1
	}
}
