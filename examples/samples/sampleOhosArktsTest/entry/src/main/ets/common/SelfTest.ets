/*
 * In-app self-test (E2E-23): the five operations against the real OHOS Asset Store.
 *
 * Mirrors the Android/iOS samples: round trip, overwrite, exists, missing
 * lookup, delete, delete-when-missing, backend identifier, and that
 * `Secret.toString()` masks the value.
 */
import { KylinKeystore, Secret } from '@kylinlab/kylinkeystore';

const PREFIX = 'sample-ohos-arkts';

export function runSelfTest(): string {
  const lines: string[] = [];
  const name = `${PREFIX}/self-test/${Date.now()}-${Math.floor(Math.random() * 1000000)}`;
  const value = `value-${Date.now()}-${Math.floor(Math.random() * 1000000)}`;
  let passed = 0;
  let total = 0;

  const check = (label: string, body: () => void): void => {
    total += 1;
    try {
      body();
      passed += 1;
      lines.push(`PASS ${label}`);
    } catch (failure) {
      lines.push(`FAIL ${label}: ${(failure as Error).message}`);
    }
  };

  const key = `${name}/artifact`;

  const attemptThrows = (label: string, body: () => void, expected: string): void => {
    total += 1;
    try {
      body();
      lines.push(`FAIL ${label}: did not throw`);
    } catch (failure) {
      const message = (failure as Error).message;
      if (message.includes(expected)) {
        passed += 1;
        lines.push(`PASS ${label}`);
      } else {
        lines.push(`FAIL ${label}: ${message}`);
      }
    }
  };

  check('set/get round trip', () => {
    KylinKeystore.set(key, value);
    const secret: Secret | null = KylinKeystore.get(key);
    if (secret === null) {
      throw new Error('get returned null after set');
    }
    if (secret.expose() !== value) {
      throw new Error('value mismatch');
    }
    if (secret.toString() !== '****') {
      throw new Error('Secret.toString leaked');
    }
  });
  check('overwrite', () => {
    KylinKeystore.set(key, 'second');
    const secret: Secret | null = KylinKeystore.get(key);
    if (secret === null || secret.expose() !== 'second') {
      throw new Error('overwrite failed');
    }
  });
  check('exists', () => {
    if (!KylinKeystore.exists(key)) {
      throw new Error('exists false after set');
    }
  });
  attemptThrows('missing get is not_found', () => {
    KylinKeystore.get(`${key}-missing`);
    throw new Error('missing lookup succeeded');
  }, 'not_found');
  check('delete', () => {
    KylinKeystore.delete(key);
    if (KylinKeystore.exists(key)) {
      throw new Error('entry survived delete');
    }
  });
  check('delete missing is ok', () => KylinKeystore.delete(key));
  check('backend', () => {
    if (KylinKeystore.backendName() !== 'os-keystore') {
      throw new Error(`backend ${KylinKeystore.backendName()}`);
    }
  });

  lines.push(passed === total
    ? `E2E-23 PASS ${passed}/${total}`
    : `E2E-23 FAIL ${total - passed}/${total}`);
  return lines.join('\n');
}
