// Command conformance-runner is the JSON-lines RPC endpoint used by
// test/runners/conformance.py to exercise the Go wrapper.
//
// Requests:  {"op":"set","name":"...","value":"..."}
//
//	{"op":"get","name":"..."}
//	{"op":"delete","name":"..."}
//	{"op":"exists","name":"..."}
//	{"op":"backend"}
//
// Responses: {"ok":true,...} or {"ok":false,"error":"<stable-code>","message":"..."}
//
// Values travel only over this pipe; the orchestrator compares them by bytes
// and never prints them.
package main

import (
	"bufio"
	"encoding/json"
	"errors"
	"fmt"
	"os"

	"gitee.com/KylinLab/KylinKeystore/wrappers/go/kylinkeystore"
)

type request struct {
	Op    string `json:"op"`
	Name  string `json:"name"`
	Value string `json:"value"`
}

type response struct {
	OK      bool    `json:"ok"`
	Error   string  `json:"error,omitempty"`
	Message string  `json:"message,omitempty"`
	Value   *string `json:"value,omitempty"`
	Exists  *bool   `json:"exists,omitempty"`
	Backend string  `json:"backend,omitempty"`
}

func errorResponse(op string, err error) response {
	var e *kylinkeystore.Error
	if errors.As(err, &e) {
		return response{Error: e.Code, Message: e.Error()}
	}
	return response{Error: kylinkeystore.CodeOther, Message: fmt.Sprintf("%s: %v", op, err)}
}

func handle(req request) response {
	switch req.Op {
	case "set":
		if err := kylinkeystore.Set(req.Name, req.Value); err != nil {
			return errorResponse(req.Op, err)
		}
		return response{OK: true}
	case "get":
		secret, err := kylinkeystore.Get(req.Name)
		if err != nil {
			return errorResponse(req.Op, err)
		}
		value := secret.Expose()
		return response{OK: true, Value: &value}
	case "delete":
		if err := kylinkeystore.Delete(req.Name); err != nil {
			return errorResponse(req.Op, err)
		}
		return response{OK: true}
	case "exists":
		exists, err := kylinkeystore.Exists(req.Name)
		if err != nil {
			return errorResponse(req.Op, err)
		}
		return response{OK: true, Exists: &exists}
	case "backend":
		backend, err := kylinkeystore.BackendName()
		if err != nil {
			return errorResponse(req.Op, err)
		}
		return response{OK: true, Backend: backend}
	default:
		return response{Error: kylinkeystore.CodeInvalidArgument, Message: "unknown op: " + req.Op}
	}
}

func main() {
	scanner := bufio.NewScanner(os.Stdin)
	// A 1200-byte fixture value plus JSON escaping fits comfortably, but keep
	// headroom for future long-value cases.
	scanner.Buffer(make([]byte, 64*1024), 4<<20)
	out := bufio.NewWriter(os.Stdout)
	defer out.Flush()

	for scanner.Scan() {
		line := scanner.Bytes()
		if len(line) == 0 {
			continue
		}
		var req request
		var resp response
		if err := json.Unmarshal(line, &req); err != nil {
			resp = response{Error: kylinkeystore.CodeInvalidArgument, Message: "invalid request: " + err.Error()}
		} else {
			resp = handle(req)
		}
		encoded, err := json.Marshal(resp)
		if err != nil {
			fmt.Fprintln(os.Stderr, "conformance-runner: encode response:", err)
			os.Exit(1)
		}
		if _, err := out.Write(encoded); err != nil {
			os.Exit(1)
		}
		if err := out.WriteByte('\n'); err != nil {
			os.Exit(1)
		}
		if err := out.Flush(); err != nil {
			os.Exit(1)
		}
	}
	if err := scanner.Err(); err != nil {
		fmt.Fprintln(os.Stderr, "conformance-runner: stdin:", err)
		os.Exit(1)
	}
}
