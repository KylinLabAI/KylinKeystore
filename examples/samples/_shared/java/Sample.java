package ai.kylinlab.samples;

import ai.kylinlab.kylinkeystore.KylinKeystore;
import ai.kylinlab.kylinkeystore.KylinKeystore.KylinKeystoreError;
import ai.kylinlab.kylinkeystore.KylinKeystore.Secret;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.List;
import java.util.Objects;
import java.util.UUID;

/**
 * KylinKeystore desktop sample — CLI + in-process self-test (Java).
 *
 * <p>Shared by {@code sampleWinJavaTest}, {@code sampleLinuxJavaTest} and
 * {@code sampleMacJavaTest}; each sample folder carries a thin {@code Main}
 * class (see examples/samples/README.md).
 *
 * <p>CLI contract (plan §3.1/§3.2): {@code --self-test}, {@code --backend},
 * {@code --set <name>} (value on stdin), {@code --get <name>} (size + SHA-256
 * only), {@code --delete <name>}, {@code --exists <name>}. Exit codes: 0 pass,
 * 1 assertion/operation failure, 2 core library not loadable, 3 backend
 * unavailable. Values never reach argv or the output.
 *
 * <p>Build input: the packaged core slice + the JNA wrapper source
 * ({@code wrappers/java}), never the repo's {@code core/src}.
 */
public final class Sample {

    private static final String MASK = "****";
    private static final String SENTINEL = "sentinel-do-not-print-7f3a";
    private static final String LONG_VALUE = "k".repeat(1200);
    private static final String UNICODE_VALUE = "\u5bc6\u94a5-\ud83d\udd11-caf\u00e9-\u00df-\u65e5\u672c\u8a9e";

    private static final String USAGE =
            "usage: sample --self-test | --backend | --set <name> (value on stdin) | "
                    + "--get <name> | --delete <name> | --exists <name>";

    private Sample() {
    }

    /** A case this single-process CLI cannot run; {@code reason} names its owner. */
    private static final class Skip extends Exception {
        Skip(String reason) {
            super(reason);
        }
    }

    /** A failed sample assertion. */
    private static final class Assertion extends Exception {
        Assertion(String reason) {
            super(reason);
        }
    }

    private static void emit(String caseId, String result, String reason) {
        System.out.println("case=" + caseId + " result=" + result + " reason=" + reason);
    }

    private static void check(boolean condition, String reason) throws Assertion {
        if (!condition) {
            throw new Assertion(reason);
        }
    }

    private static boolean runCase(String caseId, Case body) {
        try {
            body.run();
        } catch (Skip skip) {
            emit(caseId, "skip", skip.getMessage() == null ? "skipped" : skip.getMessage());
            return true;
        } catch (Assertion failure) {
            emit(caseId, "fail", failure.getMessage());
            return false;
        } catch (KylinKeystoreError error) {
            emit(caseId, "fail", error.code());
            return false;
        } catch (Throwable unexpected) {
            emit(caseId, "fail", "unexpected_error");
            return false;
        }
        emit(caseId, "pass", "ok");
        return true;
    }

    @FunctionalInterface
    private interface Case {
        void run() throws Exception;
    }

    private static String readStdinValue() throws IOException {
        String text = new String(System.in.readAllBytes(), StandardCharsets.UTF_8);
        if (text.endsWith("\r\n")) {
            return text.substring(0, text.length() - 2);
        }
        if (text.endsWith("\n")) {
            return text.substring(0, text.length() - 1);
        }
        return text;
    }

    private static String sha256Prefix(String value) {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            byte[] sum = digest.digest(value.getBytes(StandardCharsets.UTF_8));
            StringBuilder hex = new StringBuilder(sum.length * 2);
            for (byte b : sum) {
                hex.append(Character.forDigit((b >> 4) & 0xF, 16));
                hex.append(Character.forDigit(b & 0xF, 16));
            }
            return hex.substring(0, 16);
        } catch (NoSuchAlgorithmException impossible) {
            throw new IllegalStateException(impossible);
        }
    }

    private static int selfTest() {
        String namespace = "kylinkeystore-sample-java-"
                + UUID.randomUUID().toString().replace("-", "").substring(0, 16);
        List<String> created = new ArrayList<>();

        List<Boolean> outcomes = new ArrayList<>();

        outcomes.add(runCase("E2E-01", () -> {
            check(!KylinKeystore.backendName().isEmpty(), "backend name is empty");
        }));
        outcomes.add(runCase("E2E-02", () -> {
            check("os-keystore".equals(KylinKeystore.backendName()), "unexpected backend");
        }));
        outcomes.add(runCase("E2E-03", () -> {
            String entry = namespace + ".round-trip";
            created.add(entry);
            KylinKeystore.delete(entry);
            check(!KylinKeystore.exists(entry), "entry must not exist before set");
            KylinKeystore.set(entry, "correct horse battery staple");
            check(KylinKeystore.exists(entry), "entry must exist after set");
            check("correct horse battery staple".equals(KylinKeystore.get(entry).expose()),
                    "round trip value mismatch");
            KylinKeystore.delete(entry);
            check(!KylinKeystore.exists(entry), "entry must be gone after delete");
        }));
        outcomes.add(runCase("E2E-04", () -> {
            String entry = namespace + ".overwrite";
            created.add(entry);
            KylinKeystore.set(entry, "first");
            KylinKeystore.set(entry, "second");
            check("second".equals(KylinKeystore.get(entry).expose()), "overwrite did not take effect");
        }));
        outcomes.add(runCase("E2E-05", () -> {
            String entry = namespace + ".missing";
            created.add(entry);
            KylinKeystore.delete(entry);
            try {
                KylinKeystore.get(entry);
                throw new Assertion("get of a missing entry must fail");
            } catch (KylinKeystoreError error) {
                check(KylinKeystore.CODE_NOT_FOUND.equals(error.code()), "expected not_found");
            }
            KylinKeystore.set(entry, "usable");
            check("usable".equals(KylinKeystore.get(entry).expose()),
                    "entry unusable after not_found");
        }));
        outcomes.add(runCase("E2E-06", () -> {
            String entry = namespace + ".delete-idempotent";
            created.add(entry);
            KylinKeystore.delete(entry);
            KylinKeystore.delete(entry);
            check(!KylinKeystore.exists(entry), "entry must not exist");
        }));
        outcomes.add(runCase("E2E-07", () -> {
            String present = namespace + ".exists-present";
            String absent = namespace + ".exists-absent";
            created.add(present);
            created.add(absent);
            KylinKeystore.set(present, "v");
            KylinKeystore.delete(absent);
            check(KylinKeystore.exists(present), "present entry reports exists=false");
            check(!KylinKeystore.exists(absent), "absent entry reports exists=true");
        }));
        outcomes.add(runCase("E2E-08", () -> {
            String entry = namespace + ".empty";
            created.add(entry);
            KylinKeystore.set(entry, "");
            Secret secret = KylinKeystore.get(entry);
            check("".equals(secret.expose()), "empty value mismatch");
            check(secret.isEmpty(), "isEmpty must be true");
            check(KylinKeystore.exists(entry), "empty value must still exist");
        }));
        outcomes.add(runCase("E2E-09", () -> {
            String entry = namespace + ".unicode";
            created.add(entry);
            KylinKeystore.set(entry, UNICODE_VALUE);
            check(UNICODE_VALUE.equals(KylinKeystore.get(entry).expose()),
                    "unicode round trip mismatch");
        }));
        outcomes.add(runCase("E2E-10", () -> {
            String entry = namespace + ".long";
            created.add(entry);
            KylinKeystore.set(entry, LONG_VALUE);
            check(LONG_VALUE.equals(KylinKeystore.get(entry).expose()), "long value mismatch");
        }));
        outcomes.add(runCase("E2E-11", () -> {
            String entry = namespace + ".embedded-nul";
            created.add(entry);
            try {
                KylinKeystore.set(entry, "a\u0000b");
                throw new Assertion("an embedded NUL must be rejected");
            } catch (KylinKeystoreError error) {
                check(KylinKeystore.CODE_INVALID_ARG.equals(error.code()), "expected invalid_arg");
            }
            check(!KylinKeystore.exists(entry), "rejected value must not be stored");
        }));
        outcomes.add(runCase("E2E-12", () -> {
            String entry = namespace + ".invalid-utf8";
            created.add(entry);
            try {
                KylinKeystore.set(entry, "\ud800");
                throw new Assertion("a lone surrogate must be rejected");
            } catch (KylinKeystoreError error) {
                check(KylinKeystore.CODE_INVALID_UTF8.equals(error.code()),
                        "expected invalid_utf8");
            }
            check(!KylinKeystore.exists(entry), "rejected value must not be stored");
        }));
        outcomes.add(runCase("E2E-13", () -> {
            throw new Skip("cross_language_harness");
        }));
        outcomes.add(runCase("E2E-14", () -> {
            String entry = namespace + ".masking";
            created.add(entry);
            KylinKeystore.set(entry, SENTINEL);
            Secret secret = KylinKeystore.get(entry);
            check(SENTINEL.equals(secret.expose()), "expose must return the value");
            check(MASK.equals(secret.toString()), "toString must be masked");
            for (String rendering : new String[] {
                    String.valueOf(secret),
                    Objects.toString(secret),
                    "" + secret,
                    String.format("%s", secret),
            }) {
                check(!rendering.contains(SENTINEL), "rendering leaked the value");
            }
        }));
        outcomes.add(runCase("E2E-15", () -> {
            String entry = namespace + ".error-text";
            created.add(entry);
            KylinKeystore.set(entry, SENTINEL);
            String missing = namespace + ".error-text-missing";
            created.add(missing);
            KylinKeystore.delete(missing);
            try {
                KylinKeystore.get(missing);
                throw new Assertion("a missing entry must report an error");
            } catch (KylinKeystoreError error) {
                check(KylinKeystore.CODE_NOT_FOUND.equals(error.code()), "expected not_found");
                check(!error.getMessage().contains(SENTINEL), "error text leaked the value");
            }
            try {
                KylinKeystore.set(missing, SENTINEL + "\u0000");
                throw new Assertion("an embedded NUL must report an error");
            } catch (KylinKeystoreError error) {
                check(!error.getMessage().contains(SENTINEL), "error text leaked the value");
            }
        }));

        emit("E2E-16", "skip", "thread_harness");
        emit("E2E-17", "skip", "requires_no_dbus_session");
        emit("E2E-18", "skip", "multi_process_harness");

        for (String entry : created) {
            try {
                KylinKeystore.delete(entry);
            } catch (KylinKeystoreError ignored) {
                // best-effort cleanup
            }
        }

        for (Boolean outcome : outcomes) {
            if (!outcome) {
                return 1;
            }
        }
        return 0;
    }

    private static int loadFailureExit(KylinKeystoreError error) {
        if (KylinKeystore.CODE_BACKEND_UNAVAILABLE.equals(error.code())
                && !"load".equals(error.op())) {
            return 3;
        }
        return 2;
    }

    /** Runs the CLI contract and returns the process exit code. */
    public static int run(String[] args) {
        if (args.length == 0 || "-h".equals(args[0]) || "--help".equals(args[0])) {
            System.out.println(USAGE);
            return 0;
        }
        String op = args[0];

        try {
            KylinKeystore.backendName();
        } catch (KylinKeystoreError error) {
            System.err.println("kylinkeystore: " + error.code());
            return loadFailureExit(error);
        }

        try {
            switch (op) {
                case "--self-test":
                    return selfTest();
                case "--backend":
                    System.out.println(KylinKeystore.backendName());
                    return 0;
                case "--set":
                    if (args.length != 2) {
                        System.err.println(USAGE);
                        return 1;
                    }
                    KylinKeystore.set(args[1], readStdinValue());
                    System.out.println("ok");
                    return 0;
                case "--get": {
                    if (args.length != 2) {
                        System.err.println(USAGE);
                        return 1;
                    }
                    String value = KylinKeystore.get(args[1]).expose();
                    byte[] bytes = value.getBytes(StandardCharsets.UTF_8);
                    System.out.println("size=" + bytes.length + " sha256=" + sha256Prefix(value));
                    return 0;
                }
                case "--delete":
                    if (args.length != 2) {
                        System.err.println(USAGE);
                        return 1;
                    }
                    KylinKeystore.delete(args[1]);
                    System.out.println("ok");
                    return 0;
                case "--exists":
                    if (args.length != 2) {
                        System.err.println(USAGE);
                        return 1;
                    }
                    System.out.println("exists=" + KylinKeystore.exists(args[1]));
                    return 0;
                default:
                    System.err.println(USAGE);
                    return 1;
            }
        } catch (KylinKeystoreError error) {
            System.err.println("kylinkeystore " + op + ": " + error.code());
            return KylinKeystore.CODE_BACKEND_UNAVAILABLE.equals(error.code()) ? 3 : 1;
        } catch (IOException unexpected) {
            System.err.println("kylinkeystore " + op + ": unexpected_error");
            return 1;
        }
    }
}
