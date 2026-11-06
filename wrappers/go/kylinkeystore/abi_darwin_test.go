//go:build darwin

package kylinkeystore

import "testing"

func TestDarwinPureGoRoundTrip(t *testing.T) {
	a, err := loadPureGoABI()
	if err != nil {
		t.Skipf("pure-Go keychain backend unavailable: %v", err)
	}
	runPureGoRoundTrip(t, a, "pure-darwin")
}

func TestSecurityPasswordParsing(t *testing.T) {
	cases := []struct {
		stderr string
		want   string
		ok     bool
	}{
		{"password: \"plain-ascii\"\nkeychain: \"/Users/x/Library/Keychains\"\n", "plain-ascii", true},
		{"password: 0x686921  \"hi!\"\nkeychain: \"/Users/x\"\n", "hi!", true},
		{"password: 0x414243  \"a\\142c\"\n", "abc", true},
		{"password: 0x41  \"a\\012b\"\n", "a\nb", true},
		{"password: 0x  \"quote\\\"tail\"\n", "quote\"tail", true},
		{"password: \nkeychain: \"/Users/x\"\n", "", true},
		{"security: SecKeychainSearchCopyNext: The specified item could not be found.\n", "", false},
	}
	for _, c := range cases {
		got, ok := securityPassword([]byte(c.stderr))
		if ok != c.ok || got != c.want {
			t.Errorf("securityPassword(%q) = (%q, %v), want (%q, %v)", c.stderr, got, ok, c.want, c.ok)
		}
	}
}
