'use strict';

// Thin entry point for `sampleWinNodeTest`: the CLI + self-test implementation
// is shared by every Node sample (`../_shared/node/sample.js`).
process.exitCode = require('../_shared/node/sample.js').main();