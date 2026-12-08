//go:build windows

package kylinkeystore

import (
	"fmt"
	"syscall"
	"unsafe"
)

// winABI loads the DLL with the standard library (no cgo) and calls its
// exported symbols through syscall.LazyProc.
type winABI struct {
	setProc     *syscall.LazyProc
	getProc     *syscall.LazyProc
	deleteProc  *syscall.LazyProc
	existsProc  *syscall.LazyProc
	backendProc *syscall.LazyProc
}

func loadABI() (abi, error) {
	path, err := libraryPath()
	if err != nil {
		return nil, err
	}
	dll := syscall.NewLazyDLL(path)
	if err := dll.Load(); err != nil {
		return nil, fmt.Errorf("load %s: %w", path, err)
	}

	a := &winABI{
		setProc:     dll.NewProc("kylinkeystore_set"),
		getProc:     dll.NewProc("kylinkeystore_get"),
		deleteProc:  dll.NewProc("kylinkeystore_delete"),
		existsProc:  dll.NewProc("kylinkeystore_exists"),
		backendProc: dll.NewProc("kylinkeystore_backend_name"),
	}
	for _, p := range []*syscall.LazyProc{a.setProc, a.getProc, a.deleteProc, a.existsProc, a.backendProc} {
		if err := p.Find(); err != nil {
			return nil, fmt.Errorf("resolve %s: %w", p.Name, err)
		}
	}
	return a, nil
}

func (a *winABI) set(name, value string) int {
	cn, err := syscall.BytePtrFromString(name)
	if err != nil {
		return cErrNullArg
	}
	cv, err := syscall.BytePtrFromString(value)
	if err != nil {
		return cErrNullArg
	}
	r, _, _ := a.setProc.Call(uintptr(unsafe.Pointer(cn)), uintptr(unsafe.Pointer(cv)))
	return int(r)
}

func (a *winABI) get(name string, buf []byte) (int, int) {
	cn, err := syscall.BytePtrFromString(name)
	if err != nil {
		return cErrNullArg, 0
	}
	var outLen uintptr
	r, _, _ := a.getProc.Call(
		uintptr(unsafe.Pointer(cn)),
		uintptr(unsafe.Pointer(&buf[0])),
		uintptr(len(buf)),
		uintptr(unsafe.Pointer(&outLen)),
	)
	return int(r), int(outLen)
}

func (a *winABI) delete(name string) int {
	cn, err := syscall.BytePtrFromString(name)
	if err != nil {
		return cErrNullArg
	}
	r, _, _ := a.deleteProc.Call(uintptr(unsafe.Pointer(cn)))
	return int(r)
}

func (a *winABI) exists(name string) int {
	cn, err := syscall.BytePtrFromString(name)
	if err != nil {
		return -cErrNullArg
	}
	r, _, _ := a.existsProc.Call(uintptr(unsafe.Pointer(cn)))
	return int(r)
}

func (a *winABI) backendName(buf []byte) int {
	r, _, _ := a.backendProc.Call(
		uintptr(unsafe.Pointer(&buf[0])),
		uintptr(len(buf)),
	)
	return int(r)
}
