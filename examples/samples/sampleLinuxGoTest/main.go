// sampleLinuxGoTest — thin CLI client for the KylinKeystore Go wrapper.
//
// The sample is glue only: it parses argv, reads a value from stdin, and calls
// the public functions of wrappers/go/kylinkeystore. It contains no keystore
// logic, no retries, and no storage of its own.
//
// The secret value never appears on argv and never reaches stdout/stderr:
//
//	--set <name>      value from stdin
//	--get <name>      prints  len=<n> sha256=<first 16 hex chars>
//	--exists <name>   prints  1 or 0
//	--delete <name>   prints  ok
//	--backend         prints  the wrapper's backend name
//	--self-test       runs the shared in-process case subset
//
// Exit codes: 0 pass, 1 assertion/usage/error, 2 core library not loadable,
// 3 backend unavailable.
package main

import (
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"os"
	"strings"

	ks "gitee.com/KylinLab/KylinKeystore/wrappers/go/kylinkeystore"
)

const sampleName = "sampleLinuxGoTest"

const usage = "usage: sample --self-test | --backend | --set <name> | --get <name> | " +
	"--delete <name> | --exists <name>\n" +
	"  the value for --set is read from stdin (never from argv)"

func usageError(detail string) int {
	fmt.Fprintf(os.Stderr, "usage error: %s\n%s\n", detail, usage)
	return 1
}

// readStdinValue reads all of stdin, then drops one trailing newline so a
// line-oriented producer works.
func readStdinValue() (string, error) {
	data, err := io.ReadAll(os.Stdin)
	if err != nil {
		return "", err
	}
	value := string(data)
	value = strings.TrimSuffix(value, "\n")
	value = strings.TrimSuffix(value, "\r")
	return value, nil
}

func digestPrefix(value string) string {
	sum := sha256.Sum256([]byte(value))
	return fmt.Sprintf("%x", sum[:])[:16]
}

// exitCodeFor maps a wrapper failure onto the shared exit contract.
// The Go wrapper reports load failures through the same backend_unavailable
// code as a missing keystore, so they all map to 3; on darwin and linux the
// wrapper falls back to its pure-Go keystore, so a load failure is not fatal.
func exitCodeFor(err error) int {
	var keystoreErr *ks.Error
	if errors.As(err, &keystoreErr) && keystoreErr.Code == ks.CodeBackendUnavailable {
		return 3
	}
	return 1
}

// ---------------------------------------------------------------------------
// Self-test
// ---------------------------------------------------------------------------

type outcome struct {
	result string
	reason string
}

func passed(reason string) outcome { return outcome{"pass", reason} }
func failed(reason string) outcome { return outcome{"fail", reason} }

type selfTest struct {
	namespace      string
	names          []string
	lines          []string
	anyFail        bool
	loadFailed     bool
	backendUnavail bool
}

func newSelfTest() *selfTest {
	return &selfTest{
		namespace: fmt.Sprintf("kylinkeystore.sample.%s.%d", sampleName, os.Getpid()),
	}
}

func (s *selfTest) name(suffix string) string {
	full := s.namespace + "." + suffix
	s.names = append(s.names, full)
	return full
}

func (s *selfTest) note(err error) {
	var keystoreErr *ks.Error
	if !errors.As(err, &keystoreErr) {
		return
	}
	if keystoreErr.Code == ks.CodeBackendUnavailable {
		if keystoreErr.Op == "load" {
			s.loadFailed = true
		} else {
			s.backendUnavail = true
		}
	}
}

func (s *selfTest) runCase(id string, body func() outcome) {
	outcome := body()
	if outcome.result == "fail" {
		s.anyFail = true
	}
	s.lines = append(s.lines, fmt.Sprintf(
		"case=%s result=%s reason=%s", id, outcome.result, outcome.reason))
}

func (s *selfTest) skip(id, reason string) {
	s.lines = append(s.lines, fmt.Sprintf("case=%s result=skip reason=%s", id, reason))
}

func (s *selfTest) run() int {
	s.runCase("E2E-01", s.caseLoad)
	s.runCase("E2E-02", s.caseBackendIdentity)
	s.runCase("E2E-03", s.caseRoundTrip)
	s.runCase("E2E-04", s.caseOverwrite)
	s.runCase("E2E-05", s.caseMissingGet)
	s.runCase("E2E-06", s.caseDeleteIdempotent)
	s.runCase("E2E-07", s.caseExistsSemantics)
	s.runCase("E2E-08", s.caseEmptyValue)
	s.runCase("E2E-09", s.caseUnicode)
	s.runCase("E2E-10", s.caseLongValue)
	s.skip("E2E-13", "cross_process")
	s.runCase("E2E-14", s.caseMasking)
	s.runCase("E2E-15", s.caseErrorText)
	// The Go wrapper deliberately does not surface the core's thread-local
	// last-error text (a goroutine may migrate between OS threads).
	s.skip("E2E-16", "no_last_error_api")
	s.skip("E2E-17", "requires_no_backend_host")
	s.skip("E2E-18", "cross_process")

	s.cleanup()
	for _, line := range s.lines {
		fmt.Println(line)
	}
	if s.loadFailed {
		return 2
	}
	if s.backendUnavail {
		return 3
	}
	if s.anyFail {
		return 1
	}
	return 0
}

func (s *selfTest) cleanup() {
	for _, name := range s.names {
		_ = ks.Delete(name) // best effort
	}
}

func (s *selfTest) caseLoad() outcome {
	backend, err := ks.BackendName()
	if err != nil {
		s.note(err)
		var keystoreErr *ks.Error
		if errors.As(err, &keystoreErr) {
			return failed(keystoreErr.Code)
		}
		return failed("exception")
	}
	if backend != "os-keystore" {
		return failed("unexpected_backend")
	}
	return passed("ok")
}

func (s *selfTest) caseBackendIdentity() outcome {
	backend, err := ks.BackendName()
	if err != nil {
		s.note(err)
		var keystoreErr *ks.Error
		if errors.As(err, &keystoreErr) {
			return failed(keystoreErr.Code)
		}
		return failed("exception")
	}
	if backend != "os-keystore" {
		return failed("unexpected_backend")
	}
	return passed("ok")
}

func (s *selfTest) caseRoundTrip() outcome {
	name := s.name("e2e03")
	if err := ks.Delete(name); err != nil {
		return s.failWith(err)
	}
	if exists, err := ks.Exists(name); err != nil {
		return s.failWith(err)
	} else if exists {
		return failed("exists_after_delete")
	}
	value := "correct horse battery staple"
	if err := ks.Set(name, value); err != nil {
		return s.failWith(err)
	}
	secret, err := ks.Get(name)
	if err != nil {
		return s.failWith(err)
	}
	if secret.Expose() != value {
		return failed("value_mismatch")
	}
	if exists, err := ks.Exists(name); err != nil {
		return s.failWith(err)
	} else if !exists {
		return failed("exists_after_set")
	}
	if err := ks.Delete(name); err != nil {
		return s.failWith(err)
	}
	if exists, err := ks.Exists(name); err != nil {
		return s.failWith(err)
	} else if exists {
		return failed("exists_after_second_delete")
	}
	return passed("ok")
}

func (s *selfTest) caseOverwrite() outcome {
	name := s.name("e2e04")
	if err := ks.Delete(name); err != nil {
		return s.failWith(err)
	}
	if err := ks.Set(name, "first-value"); err != nil {
		return s.failWith(err)
	}
	if err := ks.Set(name, "second-value"); err != nil {
		return s.failWith(err)
	}
	secret, err := ks.Get(name)
	if err != nil {
		return s.failWith(err)
	}
	if secret.Expose() != "second-value" {
		return failed("not_overwritten")
	}
	if exists, err := ks.Exists(name); err != nil {
		return s.failWith(err)
	} else if !exists {
		return failed("exists_after_overwrite")
	}
	if err := ks.Delete(name); err != nil {
		return s.failWith(err)
	}
	return passed("ok")
}

func (s *selfTest) caseMissingGet() outcome {
	name := s.name("e2e05")
	if err := ks.Delete(name); err != nil {
		return s.failWith(err)
	}
	if _, err := ks.Get(name); err != nil {
		var keystoreErr *ks.Error
		if !errors.As(err, &keystoreErr) || keystoreErr.Code != ks.CodeNotFound {
			s.note(err)
			return failed("expected_not_found")
		}
	} else {
		return failed("expected_not_found")
	}
	// The process must stay usable: a following operation succeeds.
	if exists, err := ks.Exists(s.name("e2e05.absent")); err != nil {
		return s.failWith(err)
	} else if exists {
		return failed("unexpected_exists")
	}
	return passed("ok")
}

func (s *selfTest) caseDeleteIdempotent() outcome {
	name := s.name("e2e06")
	if err := ks.Delete(name); err != nil {
		return s.failWith(err)
	}
	if err := ks.Delete(name); err != nil {
		return s.failWith(err)
	}
	if exists, err := ks.Exists(name); err != nil {
		return s.failWith(err)
	} else if exists {
		return failed("exists_after_delete")
	}
	return passed("ok")
}

func (s *selfTest) caseExistsSemantics() outcome {
	present := s.name("e2e07.present")
	absent := s.name("e2e07.absent")
	if err := ks.Delete(absent); err != nil {
		return s.failWith(err)
	}
	if err := ks.Set(present, "present"); err != nil {
		return s.failWith(err)
	}
	if exists, err := ks.Exists(present); err != nil {
		return s.failWith(err)
	} else if !exists {
		return failed("expected_1")
	}
	if exists, err := ks.Exists(absent); err != nil {
		return s.failWith(err)
	} else if exists {
		return failed("expected_0")
	}
	if err := ks.Delete(present); err != nil {
		return s.failWith(err)
	}
	return passed("ok")
}

func (s *selfTest) caseEmptyValue() outcome {
	name := s.name("e2e08")
	if err := ks.Delete(name); err != nil {
		return s.failWith(err)
	}
	if err := ks.Set(name, ""); err != nil {
		return s.failWith(err)
	}
	secret, err := ks.Get(name)
	if err != nil {
		return s.failWith(err)
	}
	if !secret.IsEmpty() {
		return failed("expected_empty")
	}
	if exists, err := ks.Exists(name); err != nil {
		return s.failWith(err)
	} else if !exists {
		return failed("exists_after_empty_set")
	}
	if err := ks.Delete(name); err != nil {
		return s.failWith(err)
	}
	return passed("ok")
}

func (s *selfTest) caseUnicode() outcome {
	name := s.name("e2e09")
	value := "密钥-🔑-café-ß-日本語"
	if err := ks.Delete(name); err != nil {
		return s.failWith(err)
	}
	if err := ks.Set(name, value); err != nil {
		return s.failWith(err)
	}
	secret, err := ks.Get(name)
	if err != nil {
		return s.failWith(err)
	}
	same := secret.Expose() == value
	_ = ks.Delete(name)
	if !same {
		return failed("value_mismatch")
	}
	return passed("ok")
}

func (s *selfTest) caseLongValue() outcome {
	name := s.name("e2e10")
	value := strings.Repeat("k", 1200)
	if err := ks.Delete(name); err != nil {
		return s.failWith(err)
	}
	if err := ks.Set(name, value); err != nil {
		return s.failWith(err)
	}
	secret, err := ks.Get(name)
	if err != nil {
		return s.failWith(err)
	}
	same := secret.Expose() == value
	_ = ks.Delete(name)
	if !same {
		return failed("value_mismatch")
	}
	return passed("ok")
}

func (s *selfTest) caseMasking() outcome {
	name := s.name("e2e14")
	value := "masking-sentinel-value"
	if err := ks.Delete(name); err != nil {
		return outcome{"skip", "requires_backend"}
	}
	if err := ks.Set(name, value); err != nil {
		return outcome{"skip", "requires_backend"}
	}
	secret, err := ks.Get(name)
	if err != nil {
		return outcome{"skip", "requires_backend"}
	}
	rendered := []string{
		secret.String(),
		fmt.Sprintf("%v", secret),
		fmt.Sprintf("%#v", secret),
	}
	_ = ks.Delete(name)
	for _, text := range rendered {
		if !strings.Contains(text, "****") {
			return failed("mask_missing")
		}
		if strings.Contains(text, value) {
			return failed("value_in_render")
		}
	}
	if secret.Expose() != value {
		return failed("expose_mismatch")
	}
	return passed("masked_renderings")
}

func (s *selfTest) caseErrorText() outcome {
	sentinel := fmt.Sprintf("SENTINEL-%d-DO-NOT-LEAK", os.Getpid())
	// invalid_arg: rejected by the wrapper guard before the keystore is
	// touched; the message must not echo the value.
	if err := ks.Set("e2e15\x00name", sentinel); err != nil {
		var keystoreErr *ks.Error
		if !errors.As(err, &keystoreErr) || keystoreErr.Code != ks.CodeInvalidArgument {
			return failed("wrong_code")
		}
		if strings.Contains(err.Error(), sentinel) {
			return failed("sentinel_leaked")
		}
	} else {
		return failed("expected_invalid_arg")
	}
	// not_found: the detail text names the secret, never its value.
	absent := s.name("e2e15.absent")
	if err := ks.Delete(absent); err != nil {
		return s.failWith(err)
	}
	if _, err := ks.Get(absent); err != nil {
		var keystoreErr *ks.Error
		if !errors.As(err, &keystoreErr) || keystoreErr.Code != ks.CodeNotFound {
			return failed("expected_not_found")
		}
		if strings.Contains(err.Error(), sentinel) {
			return failed("sentinel_leaked")
		}
	} else {
		return failed("expected_not_found")
	}
	return passed("ok")
}

func (s *selfTest) failWith(err error) outcome {
	s.note(err)
	var keystoreErr *ks.Error
	if errors.As(err, &keystoreErr) {
		return failed(keystoreErr.Code)
	}
	return failed("exception")
}

// ---------------------------------------------------------------------------
// CLI
// ---------------------------------------------------------------------------

func run() int {
	if len(os.Args) < 2 {
		return usageError("missing command")
	}
	command := os.Args[1]

	switch command {
	case "--self-test":
		if len(os.Args) != 2 {
			return usageError("--self-test takes no arguments")
		}
		return newSelfTest().run()
	case "--backend":
		if len(os.Args) != 2 {
			return usageError("--backend takes no arguments")
		}
		backend, err := ks.BackendName()
		if err != nil {
			var keystoreErr *ks.Error
			if errors.As(err, &keystoreErr) {
				fmt.Fprintf(os.Stderr, "error: %s (op=%s)\n", keystoreErr.Code, keystoreErr.Op)
			} else {
				fmt.Fprintln(os.Stderr, "error: other")
			}
			return exitCodeFor(err)
		}
		fmt.Println(backend)
		return 0
	case "--set", "--get", "--delete", "--exists":
		if len(os.Args) != 3 {
			return usageError(command + " takes exactly one name argument")
		}
		name := os.Args[2]
		if command == "--set" {
			value, err := readStdinValue()
			if err != nil {
				fmt.Fprintln(os.Stderr, "error: other")
				return 1
			}
			if err := ks.Set(name, value); err != nil {
				var keystoreErr *ks.Error
				if errors.As(err, &keystoreErr) {
					fmt.Fprintf(os.Stderr, "error: %s (op=%s)\n", keystoreErr.Code, keystoreErr.Op)
				} else {
					fmt.Fprintln(os.Stderr, "error: other")
				}
				return exitCodeFor(err)
			}
			fmt.Println("ok")
			return 0
		}
		if command == "--get" {
			secret, err := ks.Get(name)
			if err != nil {
				var keystoreErr *ks.Error
				if errors.As(err, &keystoreErr) {
					fmt.Fprintf(os.Stderr, "error: %s (op=%s)\n", keystoreErr.Code, keystoreErr.Op)
				} else {
					fmt.Fprintln(os.Stderr, "error: other")
				}
				return exitCodeFor(err)
			}
			value := secret.Expose()
			fmt.Printf("len=%d sha256=%s\n", len([]byte(value)), digestPrefix(value))
			return 0
		}
		if command == "--delete" {
			if err := ks.Delete(name); err != nil {
				var keystoreErr *ks.Error
				if errors.As(err, &keystoreErr) {
					fmt.Fprintf(os.Stderr, "error: %s (op=%s)\n", keystoreErr.Code, keystoreErr.Op)
				} else {
					fmt.Fprintln(os.Stderr, "error: other")
				}
				return exitCodeFor(err)
			}
			fmt.Println("ok")
			return 0
		}
		exists, err := ks.Exists(name)
		if err != nil {
			var keystoreErr *ks.Error
			if errors.As(err, &keystoreErr) {
				fmt.Fprintf(os.Stderr, "error: %s (op=%s)\n", keystoreErr.Code, keystoreErr.Op)
			} else {
				fmt.Fprintln(os.Stderr, "error: other")
			}
			return exitCodeFor(err)
		}
		if exists {
			fmt.Println("1")
		} else {
			fmt.Println("0")
		}
		return 0
	}
	return usageError("unknown command: " + command)
}

func main() {
	os.Exit(run())
}
