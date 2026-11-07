import ai.kylinlab.kylinkeystore.KylinKeystore;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.List;

/**
 * sampleLinuxJavaTest — thin CLI client for the KylinKeystore Java wrapper.
 *
 * <p>The sample is glue only: it parses argv, reads a value from stdin, and
 * calls the public static methods of {@code ai.kylinlab.kylinkeystore
 * .KylinKeystore}. It contains no keystore logic, no retries, and no storage of
 * its own.
 *
 * <p>The secret value never appears on argv and never reaches stdout/stderr:
 * <ul>
 *   <li>{@code --set <name>}      value from stdin</li>
 *   <li>{@code --get <name>}      prints {@code len=<n> sha256=<first 16 hex>}</li>
 *   <li>{@code --exists <name>}   prints {@code 1} or {@code 0}</li>
 *   <li>{@code --delete <name>}   prints {@code ok}</li>
 *   <li>{@code --backend}         prints the wrapper's backend name</li>
 *   <li>{@code --self-test}       runs the shared in-process case subset</li>
 * </ul>
 *
 * <p>Exit codes: 0 pass, 1 assertion/usage/error, 2 core library not loadable,
 * 3 backend unavailable.
 */
public final class Sample {

    private static final String SAMPLE = "sampleLinuxJavaTest";

    private static final String USAGE =
            "usage: Sample --self-test | --backend | --set <name> | --get <name> | "
                    + "--delete <name> | --exists <name>\n"
                    + "  the value for --set is read from stdin (never from argv)";

    private Sample() {
    }

    // -----------------------------------------------------------------------
    // CLI plumbing
    // -----------------------------------------------------------------------

    private static int usageError(String detail) {
        System.err.println("usage error: " + detail);
        System.err.println(USAGE);
        return 1;
    }

    /** Read all of stdin, then drop one trailing newline. */
    private static String readStdinValue() throws IOException {
        String value = new String(System.in.readAllBytes(), StandardCharsets.UTF_8);
        if (value.endsWith("\n")) {
            value = value.substring(0, value.length() - 1);
        }
        if (value.endsWith("\r")) {
            value = value.substring(0, value.length() - 1);
        }
        return value;
    }

    private static String digestPrefix(String value) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256")
                    .digest(value.getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(digest).substring(0, 16);
        } catch (NoSuchAlgorithmException unavailable) {
            throw new IllegalStateException("SHA-256 is required by the JDK", unavailable);
        }
    }

    /** A wrapper failure maps onto the shared exit contract. */
    private static int exitCodeFor(KylinKeystore.KylinKeystoreError error) {
        if (KylinKeystore.CODE_BACKEND_UNAVAILABLE.equals(error.code())) {
            return "load".equals(error.op()) ? 2 : 3;
        }
        return 1;
    }

    // -----------------------------------------------------------------------
    // Self-test
    // -----------------------------------------------------------------------

    /** An assertion inside a case; the message is the reason token. */
    private static final class CaseFail extends RuntimeException {
        CaseFail(String reason) {
            super(reason);
        }
    }

    private static void expect(boolean condition, String reason) {
        if (!condition) {
            throw new CaseFail(reason);
        }
    }

    @FunctionalInterface
    private interface CaseBody {
        String[] run() throws Exception;
    }

    private static final class SelfTest {
        private final String namespace;
        private final List<String> names = new ArrayList<>();
        private final List<String> lines = new ArrayList<>();
        private boolean anyFail;
        private boolean loadFailed;
        private boolean backendUnavailable;

        SelfTest() {
            this.namespace = "kylinkeystore.sample." + SAMPLE + "."
                    + ProcessHandle.current().pid();
        }

        String name(String suffix) {
            String full = namespace + "." + suffix;
            names.add(full);
            return full;
        }

        void skip(String caseId, String reason) {
            lines.add("case=" + caseId + " result=skip reason=" + reason);
        }

        void runCase(String caseId, CaseBody body) {
            String result;
            String reason;
            try {
                String[] outcome = body.run();
                result = outcome[0];
                reason = outcome[1];
            } catch (CaseFail failure) {
                result = "fail";
                reason = failure.getMessage();
            } catch (KylinKeystore.KylinKeystoreError error) {
                if (KylinKeystore.CODE_BACKEND_UNAVAILABLE.equals(error.code())) {
                    if ("load".equals(error.op())) {
                        loadFailed = true;
                    } else {
                        backendUnavailable = true;
                    }
                }
                result = "fail";
                reason = error.code();
            } catch (Exception other) {
                result = "fail";
                reason = "exception";
            }
            if ("fail".equals(result)) {
                anyFail = true;
            }
            lines.add("case=" + caseId + " result=" + result + " reason=" + reason);
        }

        int run() {
            runCase("E2E-01", this::caseLoad);
            runCase("E2E-02", this::caseBackendIdentity);
            runCase("E2E-03", this::caseRoundTrip);
            runCase("E2E-04", this::caseOverwrite);
            runCase("E2E-05", this::caseMissingGet);
            runCase("E2E-06", this::caseDeleteIdempotent);
            runCase("E2E-07", this::caseExistsSemantics);
            runCase("E2E-08", this::caseEmptyValue);
            runCase("E2E-09", this::caseUnicode);
            runCase("E2E-10", this::caseLongValue);
            skip("E2E-13", "cross_process");
            runCase("E2E-14", this::caseMasking);
            runCase("E2E-15", this::caseErrorText);
            runCase("E2E-16", this::caseThreadIsolation);
            skip("E2E-17", "requires_no_backend_host");
            skip("E2E-18", "cross_process");

            for (String stored : names) {
                try {
                    KylinKeystore.delete(stored); // best effort
                } catch (KylinKeystore.KylinKeystoreError ignored) {
                    // a load failure makes cleanup impossible by design
                }
            }
            for (String line : lines) {
                System.out.println(line);
            }
            if (loadFailed) {
                return 2;
            }
            if (backendUnavailable) {
                return 3;
            }
            return anyFail ? 1 : 0;
        }

        private String[] caseLoad() {
            expect("os-keystore".equals(KylinKeystore.backendName()), "unexpected_backend");
            return new String[] {"pass", "ok"};
        }

        private String[] caseBackendIdentity() {
            expect("os-keystore".equals(KylinKeystore.backendName()), "unexpected_backend");
            return new String[] {"pass", "ok"};
        }

        private String[] caseRoundTrip() {
            String name = name("e2e03");
            KylinKeystore.delete(name);
            expect(!KylinKeystore.exists(name), "exists_after_delete");
            String value = "correct horse battery staple";
            KylinKeystore.set(name, value);
            expect(value.equals(KylinKeystore.get(name).expose()), "value_mismatch");
            expect(KylinKeystore.exists(name), "exists_after_set");
            KylinKeystore.delete(name);
            expect(!KylinKeystore.exists(name), "exists_after_second_delete");
            return new String[] {"pass", "ok"};
        }

        private String[] caseOverwrite() {
            String name = name("e2e04");
            KylinKeystore.delete(name);
            KylinKeystore.set(name, "first-value");
            KylinKeystore.set(name, "second-value");
            expect("second-value".equals(KylinKeystore.get(name).expose()), "not_overwritten");
            expect(KylinKeystore.exists(name), "exists_after_overwrite");
            KylinKeystore.delete(name);
            return new String[] {"pass", "ok"};
        }

        private String[] caseMissingGet() {
            String name = name("e2e05");
            KylinKeystore.delete(name);
            try {
                KylinKeystore.get(name);
                throw new CaseFail("expected_not_found");
            } catch (KylinKeystore.KylinKeystoreError error) {
                expect(KylinKeystore.CODE_NOT_FOUND.equals(error.code()), "expected_not_found");
            }
            // The process must stay usable: a following operation succeeds.
            expect(!KylinKeystore.exists(name("e2e05.absent")), "unexpected_exists");
            return new String[] {"pass", "ok"};
        }

        private String[] caseDeleteIdempotent() {
            String name = name("e2e06");
            KylinKeystore.delete(name);
            KylinKeystore.delete(name);
            expect(!KylinKeystore.exists(name), "exists_after_delete");
            return new String[] {"pass", "ok"};
        }

        private String[] caseExistsSemantics() {
            String present = name("e2e07.present");
            String absent = name("e2e07.absent");
            KylinKeystore.delete(absent);
            KylinKeystore.set(present, "present");
            expect(KylinKeystore.exists(present), "expected_1");
            expect(!KylinKeystore.exists(absent), "expected_0");
            KylinKeystore.delete(present);
            return new String[] {"pass", "ok"};
        }

        private String[] caseEmptyValue() {
            String name = name("e2e08");
            KylinKeystore.delete(name);
            KylinKeystore.set(name, "");
            expect(KylinKeystore.get(name).isEmpty(), "expected_empty");
            expect(KylinKeystore.exists(name), "exists_after_empty_set");
            KylinKeystore.delete(name);
            return new String[] {"pass", "ok"};
        }

        private String[] caseUnicode() {
            String name = name("e2e09");
            String value = "密钥-🔑-café-ß-日本語";
            KylinKeystore.delete(name);
            KylinKeystore.set(name, value);
            boolean same = value.equals(KylinKeystore.get(name).expose());
            KylinKeystore.delete(name);
            expect(same, "value_mismatch");
            return new String[] {"pass", "ok"};
        }

        private String[] caseLongValue() {
            String name = name("e2e10");
            String value = "k".repeat(1200);
            KylinKeystore.delete(name);
            KylinKeystore.set(name, value);
            boolean same = value.equals(KylinKeystore.get(name).expose());
            KylinKeystore.delete(name);
            expect(same, "value_mismatch");
            return new String[] {"pass", "ok"};
        }

        private String[] caseMasking() {
            String name = name("e2e14");
            String value = "masking-sentinel-value";
            try {
                KylinKeystore.delete(name);
                KylinKeystore.set(name, value);
            } catch (KylinKeystore.KylinKeystoreError unavailable) {
                return new String[] {"skip", "requires_backend"};
            }
            KylinKeystore.Secret secret = KylinKeystore.get(name);
            String rendered = secret.toString();
            KylinKeystore.delete(name);
            expect(rendered.contains("****"), "mask_missing");
            expect(!rendered.contains(value), "value_in_render");
            expect(value.equals(secret.expose()), "expose_mismatch");
            return new String[] {"pass", "masked_renderings"};
        }

        private String[] caseErrorText() {
            String sentinel = "SENTINEL-" + ProcessHandle.current().pid() + "-DO-NOT-LEAK";
            // invalid_arg: rejected by the wrapper guard before the keystore is
            // touched; the message must not echo the value.
            try {
                KylinKeystore.set("e2e15\u0000name", sentinel);
                throw new CaseFail("expected_invalid_arg");
            } catch (KylinKeystore.KylinKeystoreError error) {
                expect(KylinKeystore.CODE_INVALID_ARG.equals(error.code()), "wrong_code");
                expect(!error.getMessage().contains(sentinel), "sentinel_leaked");
            }
            // not_found: the detail text names the secret, never its value.
            String absent = name("e2e15.absent");
            KylinKeystore.delete(absent);
            try {
                KylinKeystore.get(absent);
                throw new CaseFail("expected_not_found");
            } catch (KylinKeystore.KylinKeystoreError error) {
                expect(KylinKeystore.CODE_NOT_FOUND.equals(error.code()), "expected_not_found");
                expect(!error.getMessage().contains(sentinel), "sentinel_leaked");
            }
            return new String[] {"pass", "ok"};
        }

        /**
         * The wrapper reads the core's thread-local last-error text and embeds
         * it in the exception message, so concurrent failures on two threads
         * must each see their own name.
         */
        private String[] caseThreadIsolation() throws InterruptedException {
            String alpha = name("e2e16.alpha");
            String beta = name("e2e16.beta");
            KylinKeystore.delete(alpha);
            KylinKeystore.delete(beta);
            String[] messages = new String[2];
            Thread first = new Thread(() -> messages[0] = failureMessage(alpha), "e2e16-alpha");
            Thread second = new Thread(() -> messages[1] = failureMessage(beta), "e2e16-beta");
            first.start();
            second.start();
            first.join();
            second.join();
            expect(messages[0] != null && messages[0].contains("alpha"), "missing_alpha_detail");
            expect(messages[1] != null && messages[1].contains("beta"), "missing_beta_detail");
            expect(!messages[0].contains("beta"), "cross_thread_contamination");
            expect(!messages[1].contains("alpha"), "cross_thread_contamination");
            return new String[] {"pass", "ok"};
        }

        private static String failureMessage(String name) {
            try {
                KylinKeystore.get(name);
                return "";
            } catch (KylinKeystore.KylinKeystoreError error) {
                return error.getMessage();
            }
        }
    }

    // -----------------------------------------------------------------------
    // Entry point
    // -----------------------------------------------------------------------

    private static int run(String[] argv) throws IOException {
        if (argv.length < 1) {
            return usageError("missing command");
        }
        String command = argv[0];

        if ("--self-test".equals(command)) {
            if (argv.length != 1) {
                return usageError("--self-test takes no arguments");
            }
            return new SelfTest().run();
        }

        if ("--backend".equals(command)) {
            if (argv.length != 1) {
                return usageError("--backend takes no arguments");
            }
            try {
                System.out.println(KylinKeystore.backendName());
                return 0;
            } catch (KylinKeystore.KylinKeystoreError error) {
                System.err.println("error: " + error.code() + " (op=" + error.op() + ")");
                return exitCodeFor(error);
            }
        }

        if ("--set".equals(command) || "--get".equals(command)
                || "--delete".equals(command) || "--exists".equals(command)) {
            if (argv.length != 2) {
                return usageError(command + " takes exactly one name argument");
            }
            String name = argv[1];
            try {
                switch (command) {
                    case "--set": {
                        KylinKeystore.set(name, readStdinValue());
                        System.out.println("ok");
                        return 0;
                    }
                    case "--get": {
                        String value = KylinKeystore.get(name).expose();
                        System.out.println("len=" + value.getBytes(StandardCharsets.UTF_8).length
                                + " sha256=" + digestPrefix(value));
                        return 0;
                    }
                    case "--delete": {
                        KylinKeystore.delete(name);
                        System.out.println("ok");
                        return 0;
                    }
                    default: {
                        System.out.println(KylinKeystore.exists(name) ? "1" : "0");
                        return 0;
                    }
                }
            } catch (KylinKeystore.KylinKeystoreError error) {
                System.err.println("error: " + error.code() + " (op=" + error.op() + ")");
                return exitCodeFor(error);
            }
        }

        return usageError("unknown command: " + command);
    }

    public static void main(String[] argv) throws IOException {
        System.exit(run(argv));
    }
}
