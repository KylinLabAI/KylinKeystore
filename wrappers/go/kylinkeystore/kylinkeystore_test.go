package kylinkeystore

import (
	"errors"
	"fmt"
	"os"
	"strings"
	"testing"
	"time"
)

// testName returns a unique secret name and deletes it when the test ends.
func testName(t *testing.T, label string) string {
	t.Helper()
	name := fmt.Sprintf(
		"kylinkeystore.wrapper-go.test.%s.%d.%d",
		label, os.Getpid(), time.Now().UnixNano(),
	)
	_ = Delete(name)
	t.Cleanup(func() { _ = Delete(name) })
	return name
}

func TestRoundTrip(t *testing.T) {
	name := testName(t, "round-trip")
	value := "correct horse battery staple"

	if exists, err := Exists(name); err != nil || exists {
		t.Fatalf("Exists before Set = (%v, %v), want (false, nil)", exists, err)
	}
	if err := Set(name, value); err != nil {
		t.Fatalf("Set: %v", err)
	}
	if exists, err := Exists(name); err != nil || !exists {
		t.Fatalf("Exists after Set = (%v, %v), want (true, nil)", exists, err)
	}

	secret, err := Get(name)
	if err != nil {
		t.Fatalf("Get: %v", err)
	}
	if got := secret.Expose(); got != value {
		t.Fatalf("Expose() = %q, want %q", got, value)
	}

	if err := Delete(name); err != nil {
		t.Fatalf("Delete: %v", err)
	}
	if exists, err := Exists(name); err != nil || exists {
		t.Fatalf("Exists after Delete = (%v, %v), want (false, nil)", exists, err)
	}
	if _, err := Get(name); !errors.Is(err, ErrNotFound) {
		t.Fatalf("Get after Delete error = %v, want ErrNotFound", err)
	}
}

func TestOverwriteReplacesValue(t *testing.T) {
	name := testName(t, "overwrite")

	if err := Set(name, "first"); err != nil {
		t.Fatalf("Set first: %v", err)
	}
	if err := Set(name, "second"); err != nil {
		t.Fatalf("Set second: %v", err)
	}

	secret, err := Get(name)
	if err != nil {
		t.Fatalf("Get: %v", err)
	}
	if got := secret.Expose(); got != "second" {
		t.Fatalf("Expose() = %q, want %q", got, "second")
	}
}

func TestMissingSecretIsNotFound(t *testing.T) {
	name := testName(t, "missing")

	secret, err := Get(name)
	if secret != nil || !errors.Is(err, ErrNotFound) {
		t.Fatalf("Get missing = (%v, %v), want (nil, ErrNotFound)", secret, err)
	}
}

func TestDeleteMissingIsNotAnError(t *testing.T) {
	name := testName(t, "delete-missing")

	if err := Delete(name); err != nil {
		t.Fatalf("first Delete: %v", err)
	}
	if err := Delete(name); err != nil {
		t.Fatalf("second Delete: %v", err)
	}
}

func TestEmptyValueRoundTrips(t *testing.T) {
	name := testName(t, "empty")

	if err := Set(name, ""); err != nil {
		t.Fatalf("Set empty: %v", err)
	}
	secret, err := Get(name)
	if err != nil {
		t.Fatalf("Get: %v", err)
	}
	if !secret.IsEmpty() || secret.Expose() != "" {
		t.Fatalf("empty secret = %q, want empty", secret.Expose())
	}
}

func TestUnicodeValueRoundTrips(t *testing.T) {
	name := testName(t, "unicode")
	value := "密钥-🔑-café-ß-日本語"

	if err := Set(name, value); err != nil {
		t.Fatalf("Set unicode: %v", err)
	}
	secret, err := Get(name)
	if err != nil {
		t.Fatalf("Get: %v", err)
	}
	if got := secret.Expose(); got != value {
		t.Fatalf("Expose() = %q, want %q", got, value)
	}
}

func TestLongValueRoundTrips(t *testing.T) {
	name := testName(t, "long")
	// Windows Credential Manager rejects secrets around 1400+ bytes, so the
	// cross-language fixture (and this test) stay at 1200.
	value := strings.Repeat("k", 1200)

	if err := Set(name, value); err != nil {
		t.Fatalf("Set long: %v", err)
	}
	secret, err := Get(name)
	if err != nil {
		t.Fatalf("Get: %v", err)
	}
	if got := secret.Expose(); got != value {
		t.Fatalf("Expose() length = %d, want %d", len(got), len(value))
	}
}

func TestEmbeddedNULIsRejected(t *testing.T) {
	name := testName(t, "nul")

	if err := Set(name, "a\x00b"); !errors.Is(err, ErrInvalidArgument) {
		t.Fatalf("Set with NUL error = %v, want ErrInvalidArgument", err)
	}
	if _, err := Get("a\x00b"); !errors.Is(err, ErrInvalidArgument) {
		t.Fatalf("Get with NUL error = %v, want ErrInvalidArgument", err)
	}
	if _, err := Exists("a\x00b"); !errors.Is(err, ErrInvalidArgument) {
		t.Fatalf("Exists with NUL error = %v, want ErrInvalidArgument", err)
	}
	if err := Delete("a\x00b"); !errors.Is(err, ErrInvalidArgument) {
		t.Fatalf("Delete with NUL error = %v, want ErrInvalidArgument", err)
	}
}

func TestSecretIsRedacted(t *testing.T) {
	name := testName(t, "redaction")
	value := "hunter2-do-not-print"

	if err := Set(name, value); err != nil {
		t.Fatalf("Set: %v", err)
	}
	secret, err := Get(name)
	if err != nil {
		t.Fatalf("Get: %v", err)
	}

	for _, rendered := range []string{
		fmt.Sprintf("%v", secret),
		fmt.Sprintf("%s", secret),
		fmt.Sprintf("%#v", secret),
	} {
		if strings.Contains(rendered, value) {
			t.Fatalf("rendered secret leaked the value: %q", rendered)
		}
	}
	if got := fmt.Sprintf("%v", secret); got != "****" {
		t.Fatalf("String() = %q, want ****", got)
	}
}

func TestBackendName(t *testing.T) {
	backend, err := BackendName()
	if err != nil {
		t.Fatalf("BackendName: %v", err)
	}
	if backend != "os-keystore" {
		t.Fatalf("BackendName() = %q, want os-keystore", backend)
	}
}
