//go:build linux && !android

package kylinkeystore

import (
	"errors"
	"fmt"
	"sync"
	"unicode/utf8"

	"github.com/godbus/dbus/v5"
)

// Secret Service (org.freedesktop.secrets) D-Bus API, the same store the Rust
// core reaches through libsecret/keyring on Linux.
const (
	ssBusName        = "org.freedesktop.secrets"
	ssServiceIface   = "org.freedesktop.Secret.Service"
	ssItemIface      = "org.freedesktop.Secret.Item"
	ssSessionIface   = "org.freedesktop.Secret.Session"
	ssPlainAlgorithm = "plain"
	ssContentType    = "text/plain; charset=utf8"
	// ssAttrService and ssAttrUsername are the attribute keys the keyring crate
	// writes on Linux; matching them keeps the two implementations compatible.
	ssAttrService  = "service"
	ssAttrUsername = "username"
)

var (
	ssServicePath       = dbus.ObjectPath("/org/freedesktop/secrets")
	ssDefaultCollection = dbus.ObjectPath("/org/freedesktop/secrets/aliases/default")
	// ssUnlockPrompt is the D-Bus reply meaning "no prompt was needed".
	ssUnlockPrompt = dbus.ObjectPath("/")
	ssLockedErr    = errors.New("secret service requires an interactive unlock")
)

// ssSecret is the Secret Service secret struct (oayays).
type ssSecret struct {
	Session     dbus.ObjectPath
	Parameters  []byte
	Value       []byte
	ContentType string
}

// linuxPureABI stores secrets in the Secret Service (gnome-keyring,
// KWallet, KeePassXC) over D-Bus, without cgo and without the Rust core.
type linuxPureABI struct{}

func loadPureGoABI() (abi, error) { return &linuxPureABI{}, nil }

var (
	linuxBackendOnce sync.Once
	linuxBackend     int
)

// selectedLinuxBackend probes once per process: the Secret Service first, then
// `pass`. The choice is sticky so one secret is always read from the backend
// that wrote it.
func selectedLinuxBackend() int {
	linuxBackendOnce.Do(func() {
		linuxBackend = selectLinuxBackend(secretServiceProbeOK, availablePass)
	})
	return linuxBackend
}

// secretServiceProbeOK opens and closes a session without touching any item.
func secretServiceProbeOK() bool {
	ss, err := openSecretService()
	if err != nil {
		return false
	}
	ss.close()
	return true
}

func (a *linuxPureABI) set(name, value string) int {
	if selectedLinuxBackend() == linuxBackendPass {
		return newPassStore().set(name, value)
	}
	ss, err := openSecretService()
	if err != nil {
		return cErrBackendUnavailable
	}
	defer ss.close()

	items, err := ss.search(name)
	if err != nil {
		return secretServiceCode(err)
	}

	secret := ssSecret{Session: ss.session, Value: []byte(value), ContentType: ssContentType}
	if len(items) > 0 {
		if err := ss.item(items[0]).Call(ssItemIface+".SetSecret", 0, secret).Err; err != nil {
			return secretServiceCode(err)
		}
		return cOK
	}

	var item, prompt dbus.ObjectPath
	props := map[string]dbus.Variant{
		ssItemIface + ".Label":      dbus.MakeVariant(pureGoService),
		ssItemIface + ".Attributes": dbus.MakeVariant(attributes(name)),
	}
	if err := ss.service.Call(ssServiceIface+".CreateItem", 0, ssDefaultCollection, props, secret, true).
		Store(&item, &prompt); err != nil {
		return secretServiceCode(err)
	}
	return promptCode(prompt)
}

func (a *linuxPureABI) get(name string, buf []byte) (int, int) {
	if selectedLinuxBackend() == linuxBackendPass {
		return newPassStore().get(name, buf)
	}
	ss, err := openSecretService()
	if err != nil {
		return cErrBackendUnavailable, 0
	}
	defer ss.close()

	items, err := ss.search(name)
	if err != nil {
		return secretServiceCode(err), 0
	}
	if len(items) == 0 {
		return cErrNotFound, 0
	}

	var secret ssSecret
	if err := ss.item(items[0]).Call(ssItemIface+".GetSecret", 0, ss.session).Store(&secret); err != nil {
		return secretServiceCode(err), 0
	}
	if !utf8.Valid(secret.Value) {
		return cErrNotUTF8, 0
	}
	return writeValue(buf, string(secret.Value))
}

func (a *linuxPureABI) delete(name string) int {
	if selectedLinuxBackend() == linuxBackendPass {
		return newPassStore().delete(name)
	}
	ss, err := openSecretService()
	if err != nil {
		return cErrBackendUnavailable
	}
	defer ss.close()

	items, err := ss.search(name)
	if err != nil {
		return secretServiceCode(err)
	}
	for _, path := range items {
		var prompt dbus.ObjectPath
		if err := ss.item(path).Call(ssItemIface+".Delete", 0).Store(&prompt); err != nil {
			return secretServiceCode(err)
		}
		if code := promptCode(prompt); code != cOK {
			return code
		}
	}
	return cOK
}

func (a *linuxPureABI) exists(name string) int {
	if selectedLinuxBackend() == linuxBackendPass {
		return newPassStore().exists(name)
	}
	ss, err := openSecretService()
	if err != nil {
		return -cErrBackendUnavailable
	}
	defer ss.close()

	items, err := ss.search(name)
	if err != nil {
		return -secretServiceCode(err)
	}
	if len(items) > 0 {
		return 1
	}
	return 0
}

func (a *linuxPureABI) backendName(buf []byte) int { return writeBackendName(buf) }

// secretService is one connection plus session, created per operation so the
// backend holds no shared mutable state and stays goroutine-safe.
type secretService struct {
	conn    *dbus.Conn
	service dbus.BusObject
	session dbus.ObjectPath
}

func openSecretService() (*secretService, error) {
	conn, err := dbus.SessionBus()
	if err != nil {
		return nil, fmt.Errorf("dbus session bus: %w", err)
	}
	service := conn.Object(ssBusName, ssServicePath)

	// A plain session is not encrypted, which the Secret Service spec only
	// permits because the session bus is a local Unix socket.
	var output dbus.Variant
	var session dbus.ObjectPath
	if err := service.Call(ssServiceIface+".OpenSession", 0, ssPlainAlgorithm, dbus.MakeVariant("")).
		Store(&output, &session); err != nil {
		return nil, fmt.Errorf("secret service session: %w", err)
	}
	return &secretService{conn: conn, service: service, session: session}, nil
}

func (s *secretService) close() {
	if s.session == "" || s.session == ssUnlockPrompt {
		return
	}
	_ = s.conn.Object(ssBusName, s.session).Call(ssSessionIface+".Close", 0).Err
}

func (s *secretService) item(path dbus.ObjectPath) dbus.BusObject {
	return s.conn.Object(ssBusName, path)
}

// search returns the unlocked items for name, unlocking them when the
// collection is merely locked; a real prompt is reported as ssLockedErr.
func (s *secretService) search(name string) ([]dbus.ObjectPath, error) {
	var unlocked, locked []dbus.ObjectPath
	if err := s.service.Call(ssServiceIface+".SearchItems", 0, attributes(name)).
		Store(&unlocked, &locked); err != nil {
		return nil, err
	}
	if len(locked) == 0 {
		return unlocked, nil
	}

	var nowUnlocked []dbus.ObjectPath
	var prompt dbus.ObjectPath
	if err := s.service.Call(ssServiceIface+".Unlock", 0, locked).
		Store(&nowUnlocked, &prompt); err != nil {
		return nil, err
	}
	if prompt != "" && prompt != ssUnlockPrompt {
		return nil, ssLockedErr
	}
	return append(unlocked, nowUnlocked...), nil
}

func attributes(name string) map[string]string {
	return map[string]string{ssAttrService: pureGoService, ssAttrUsername: name}
}

// promptCode refuses the interactive path: this backend never drives a modal
// prompt, so a prompt means the user has to unlock the collection themselves.
func promptCode(prompt dbus.ObjectPath) int {
	if prompt == "" || prompt == ssUnlockPrompt {
		return cOK
	}
	return cErrAccessDenied
}

// secretServiceCode maps D-Bus failures onto the shared C ABI return codes.
func secretServiceCode(err error) int {
	if err == nil {
		return cOK
	}
	if errors.Is(err, ssLockedErr) {
		return cErrAccessDenied
	}
	var dbusErr dbus.Error
	if errors.As(err, &dbusErr) {
		switch dbusErr.Name {
		case "org.freedesktop.DBus.Error.AccessDenied", "org.freedesktop.Secret.Error.IsLocked":
			return cErrAccessDenied
		}
	}
	return cErrBackendUnavailable
}
