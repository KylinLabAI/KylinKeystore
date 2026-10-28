package ai.kylinlab.kylinkeystore;

/**
 * End-to-end tests for the Java wrapper against the real OS keystore.
 *
 * <p>Run (after compiling to a temp dir, see wrappers/README.md):
 * {@code java -cp <classes>;<jna.jar> ai.kylinlab.kylinkeystore.KylinKeystoreTest}
 *
 * <p>No test framework is used on purpose: the wrapper ships no dependencies
 * beyond JNA and must build offline. Every test uses a unique secret name and
 * deletes it afterwards.
 */
public final class KylinKeystoreTest {

    private static int failures = 0;
    private static long counter = 0;

    private static void check(boolean condition, String what) {
        if (!condition) {
            failures++;
            System.out.println("FAIL: " + what);
        }
    }

    private static String uniqueName(String label) {
        return "kylinkeystore.wrapper-java.test." + label + "."
                + System.nanoTime() + "." + (++counter);
    }

    private static void expectCode(String what, String expected, Runnable op) {
        try {
            op.run();
            failures++;
            System.out.println("FAIL: " + what + " did not throw");
        } catch (KylinKeystore.KylinKeystoreError error) {
            if (!expected.equals(error.code())) {
                failures++;
                System.out.println("FAIL: " + what + " -> code '" + error.code()
                        + "' != '" + expected + "'");
            }
        }
    }

    private static void roundTrip() {
        String name = uniqueName("round-trip");
        String value = "correct horse battery staple";

        check(!KylinKeystore.exists(name), "exists before set is false");
        KylinKeystore.set(name, value);
        check(KylinKeystore.exists(name), "exists after set is true");

        KylinKeystore.Secret secret = KylinKeystore.get(name);
        check(secret.expose().equals(value), "get returns the stored value");

        KylinKeystore.delete(name);
        check(!KylinKeystore.exists(name), "exists after delete is false");
        expectCode("get after delete", KylinKeystore.CODE_NOT_FOUND,
                () -> KylinKeystore.get(name));
    }

    private static void overwrite() {
        String name = uniqueName("overwrite");
        KylinKeystore.set(name, "first");
        KylinKeystore.set(name, "second");
        check(KylinKeystore.get(name).expose().equals("second"),
                "overwrite replaces the previous value");
        KylinKeystore.delete(name);
    }

    private static void missingGet() {
        String name = uniqueName("missing");
        expectCode("get missing", KylinKeystore.CODE_NOT_FOUND,
                () -> KylinKeystore.get(name));
        check(!KylinKeystore.exists(name), "missing secret does not exist");
    }

    private static void deleteMissingIsOk() {
        String name = uniqueName("delete-missing");
        KylinKeystore.delete(name);
        KylinKeystore.delete(name);
    }

    private static void emptyValue() {
        String name = uniqueName("empty");
        KylinKeystore.set(name, "");
        KylinKeystore.Secret secret = KylinKeystore.get(name);
        check(secret.expose().isEmpty(), "empty value round trips");
        check(secret.isEmpty(), "Secret.isEmpty for empty value");
        KylinKeystore.delete(name);
    }

    private static void unicodeValue() {
        String name = uniqueName("unicode");
        String value = "密钥-🔑-café-ß-日本語";
        KylinKeystore.set(name, value);
        check(KylinKeystore.get(name).expose().equals(value),
                "unicode value round trips");
        KylinKeystore.delete(name);
    }

    private static void longValue() {
        String name = uniqueName("long");
        // Windows Credential Manager rejects secrets around 1400+ bytes, so
        // the cross-language fixture (and this test) stay at 1200. This size
        // forces the get() buffer past its 1024-byte start.
        String value = "k".repeat(1200);
        KylinKeystore.set(name, value);
        check(KylinKeystore.get(name).expose().equals(value),
                "1200-byte value round trips");
        KylinKeystore.delete(name);
    }

    private static void embeddedNulRejected() {
        expectCode("set with NUL", KylinKeystore.CODE_INVALID_ARG,
                () -> KylinKeystore.set("kylinkeystore.test.nul", "a\u0000b"));
        expectCode("get with NUL", KylinKeystore.CODE_INVALID_ARG,
                () -> KylinKeystore.get("a\u0000b"));
        expectCode("delete with NUL", KylinKeystore.CODE_INVALID_ARG,
                () -> KylinKeystore.delete("a\u0000b"));
        expectCode("exists with NUL", KylinKeystore.CODE_INVALID_ARG,
                () -> KylinKeystore.exists("a\u0000b"));

        // The failure message must not contain the attempted value.
        try {
            KylinKeystore.set("kylinkeystore.test.nul", "s3cr3t-value\u0000");
            check(false, "set with trailing NUL throws");
        } catch (KylinKeystore.KylinKeystoreError error) {
            check(!error.getMessage().contains("s3cr3t-value"),
                    "error message masks the value");
        }
    }

    private static void loneSurrogateRejected() {
        // String.getBytes(UTF_8) would silently replace a lone surrogate;
        // the wrapper must reject it instead of corrupting the value.
        expectCode("set with lone surrogate", KylinKeystore.CODE_INVALID_UTF8,
                () -> KylinKeystore.set("kylinkeystore.test.surrogate", "bad\uD800tail"));
    }

    private static void redaction() {
        String name = uniqueName("redaction");
        String value = "hunter2-do-not-print";
        KylinKeystore.set(name, value);
        KylinKeystore.Secret secret = KylinKeystore.get(name);
        check(!secret.toString().contains(value), "toString never contains value");
        check(secret.toString().equals("****"), "toString renders ****");
        check(secret.expose().equals(value), "expose returns the value");
        KylinKeystore.delete(name);
    }

    private static void backendName() {
        check("os-keystore".equals(KylinKeystore.backendName()),
                "backend name is os-keystore");
    }

    public static void main(String[] args) {
        roundTrip();
        overwrite();
        missingGet();
        deleteMissingIsOk();
        emptyValue();
        unicodeValue();
        longValue();
        embeddedNulRejected();
        loneSurrogateRejected();
        redaction();
        backendName();
        if (failures == 0) {
            System.out.println("all tests passed");
            System.exit(0);
        }
        System.out.println(failures + " check(s) failed");
        System.exit(1);
    }
}
