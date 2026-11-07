'use strict';

// Thin per-sample entry: the shared implementation carries the CLI + self-test.
process.exitCode = require('../_shared/js-lite/sample.js').main();
