// Thin entry point for `sampleLinuxGoTest`. The CLI + self-test implementation
// is shared (`../_shared/go`); this file only forwards to it.
package main

import (
	"os"

	shared "gitee.com/KylinLab/KylinKeystore/examples/samples/_shared/go"
)

func main() { os.Exit(shared.Main(os.Args[1:])) }
