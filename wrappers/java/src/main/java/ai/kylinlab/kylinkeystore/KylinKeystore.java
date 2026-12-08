package ai.kylinlab.kylinkeystore;

import com.sun.jna.Library;
import com.sun.jna.Native;
import com.sun.jna.ptr.LongByReference;

import java.io.File;
import java.net.URISyntaxException;
import java.nio.ByteBuffer;
import java.nio.CharBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.CharsetEncoder;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;

/**
 * KylinKeystore Java binding (JNA over the C-ABI core).
 *
 * <p>Thin glue only: load the prebuilt core library, call the C ABI declared in
 * {@code core/include/kylinkeystore.h}, and copy the caller-owned output buffer
 * into a Java type. No storage logic, no rules — the Rust core is the only
 * layer that talks to the OS keystore.
 *
 * <p>Library resolution uses only app-owned bundle paths relative to the
 * wrapper code source, the executable and their ancestors:
 * {@code build/<platform>/<config>/{lib,bin}}, {@code lib/}, {@code bin/} and
 * {@code stage/core/lib}. An explicit call-site path passed to
 * {@link #setLibraryPath(String)} is exclusive. No module-location environment
 * variable, bare name or global system-library search path is consulted.
 *
 * <p>Secret values are returned as a redacted {@link Secret} whose
 * {@link Secret#expose()} is the only reader; {@code toString()} renders
 * {@code ****} and the class implements no serialization.
 */
public final class KylinKeystore {

    /** Stable error codes shared with every KylinKeystore wrapper. */
    public static final String CODE_INVALID_ARG = "invalid_arg";
    public static final String CODE_INVALID_UTF8 = "invalid_utf8";
    public static final String CODE_NOT_FOUND = "not_found";
    public static final String CODE_BUFFER_TOO_SMALL = "buffer_too_small";
    public static final String CODE_BACKEND_UNAVAILABLE = "backend_unavailable";
    public static final String CODE_ACCESS_DENIED = "access_denied";
    public static final String CODE_NOT_UTF8 = "not_utf8";
    public static final String CODE_OTHER = "other";

    // C-ABI return codes (core/include/kylinkeystore.h).
    private static final int C_OK = 0;
    private static final int C_ERR_NULL_ARG = 1;
    private static final int C_ERR_INVALID_UTF8 = 2;
    private static final int C_ERR_NOT_FOUND = 3;
    private static final int C_ERR_BUFFER_TOO_SMALL = 4;
    private static final int C_ERR_BACKEND_UNAVAILABLE = 5;
    private static final int C_ERR_ACCESS_DENIED = 6;
    private static final int C_ERR_NOT_UTF8 = 7;
    private static final int C_ERR_OTHER = 8;

    /** The get() output buffer starts here and doubles up to MAX_BYTES. */
    private static final int INITIAL_BUFFER = 1024;
    private static final int MAX_BYTES = 16 << 20;

    /** A wrapper-level failure with a stable, language-neutral {@link #code()}. */
    public static final class KylinKeystoreError extends RuntimeException {
        private final String code;
        private final String op;

        public KylinKeystoreError(String code, String op, String detail) {
            super(buildMessage(code, op, detail));
            this.code = code;
            this.op = op;
        }

        private static String buildMessage(String code, String op, String detail) {
            String message = "kylinkeystore " + op + ": " + code;
            return detail == null || detail.isEmpty() ? message : message + ": " + detail;
        }

        public String code() {
            return code;
        }

        public String op() {
            return op;
        }
    }

    /**
     * A secret value read from the OS keystore. The value has no accessor
     * other than {@link #expose()}, {@code toString()} masks it, and the class
     * implements no {@code toJson}/serialization surface.
     */
    public static final class Secret {
        private final String value;

        private Secret(String value) {
            this.value = value;
        }

        /** The secret value. Never log, serialize, or print it. */
        public String expose() {
            return value;
        }

        public boolean isEmpty() {
            return value.isEmpty();
        }

        @Override
        public String toString() {
            return "****";
        }
    }

    /**
     * The C ABI, loaded from the resolved library path.
     *
     * <p>The C {@code size_t} parameters map to Java {@code long} (always 8
     * bytes) — NOT to JNA's {@code NativeLong}, which follows the platform C
     * {@code long} and is only 4 bytes on 64-bit Windows (LLP64). Using
     * {@code NativeLong} for a {@code size_t} out-parameter truncates the
     * write of the 8-byte length the core performs.
     */
    public interface Lib extends Library {
        int kylinkeystore_set(byte[] name, byte[] value);

        int kylinkeystore_get(byte[] name, byte[] outBuf, long outCap,
                              LongByReference outLen);

        int kylinkeystore_delete(byte[] name);

        int kylinkeystore_exists(byte[] name);

        int kylinkeystore_backend_name(byte[] outBuf, long outCap);

        int kylinkeystore_last_error(byte[] outBuf, long outCap);
    }

    private static final Object LOCK = new Object();
    private static Lib lib;
    private static String loadError;
    private static String explicitLibraryPath;

    private KylinKeystore() {
    }

    /**
     * Set an exclusive call-site path to the core library. A wrong path fails
     * with that exact path; no other location is attempted.
     */
    public static void setLibraryPath(String path) {
        synchronized (LOCK) {
            explicitLibraryPath = path;
            lib = null;
            loadError = null;
        }
    }

    private static String libraryFileName() {
        String os = System.getProperty("os.name", "").toLowerCase();
        if (os.contains("win")) return "kylinkeystore.dll";
        if (os.contains("mac") || os.contains("darwin")) return "libkylinkeystore.dylib";
        return "libkylinkeystore.so";
    }

    private static void addAncestors(File start, java.util.List<File> roots) {
        File current = start.getAbsoluteFile();
        for (int depth = 0; depth < 8 && current != null; depth++) {
            if (!roots.contains(current)) roots.add(current);
            File parent = current.getParentFile();
            if (parent == null || parent.equals(current)) break;
            current = parent;
        }
    }

    private static java.util.List<File> bundleRoots() {
        java.util.List<File> roots = new java.util.ArrayList<>();
        try {
            File codeSource = new File(KylinKeystore.class.getProtectionDomain()
                    .getCodeSource().getLocation().toURI());
            addAncestors(codeSource.isFile() ? codeSource.getParentFile() : codeSource, roots);
        } catch (URISyntaxException ignored) {
            // The working directory below is still an app-owned anchor.
        }
        addAncestors(new File(System.getProperty("user.dir", ".")), roots);
        return roots;
    }

    private static java.util.List<File> bundleCandidates(String name) {
        java.util.List<File> candidates = new java.util.ArrayList<>();
        for (File root : bundleRoots()) {
            File build = new File(root, "build");
            File[] platforms = build.isDirectory() ? build.listFiles() : null;
            if (platforms != null) {
                for (File platform : platforms) {
                    if (!platform.isDirectory()) continue;
                    File[] configs = platform.listFiles();
                    if (configs == null) continue;
                    for (File config : configs) {
                        if (!config.isDirectory()) continue;
                        candidates.add(new File(new File(config, "lib"), name));
                        candidates.add(new File(new File(config, "bin"), name));
                    }
                }
            }
            candidates.add(new File(new File(root, "lib"), name));
            candidates.add(new File(new File(root, "bin"), name));
            candidates.add(new File(new File(new File(new File(root, "stage"), "core"), "lib"), name));
        }
        return candidates;
    }

    private static String resolvePath() {
        String name = libraryFileName();
        if (explicitLibraryPath != null && !explicitLibraryPath.isEmpty()) {
            File explicit = new File(explicitLibraryPath).getAbsoluteFile();
            if (!explicit.isFile()) {
                throw new KylinKeystoreError(CODE_BACKEND_UNAVAILABLE, "load",
                        "native module kylinkeystore-core (" + name + ") not found at explicit "
                        + "path " + explicit + "; no fallback is attempted");
            }
            return explicit.getPath();
        }
        java.util.List<File> searched = bundleCandidates(name);
        for (File candidate : searched) {
            if (candidate.isFile()) return candidate.getPath();
        }
        throw new KylinKeystoreError(CODE_BACKEND_UNAVAILABLE, "load",
                "native module kylinkeystore-core (" + name + ") is missing from the app-owned "
                + "bundle. Stage it with 'python scripts/build.py build' or pass an explicit "
                + "path to setLibraryPath; no environment or global system-library fallback "
                + "is attempted. Searched: " + searched);
    }

    private static Lib require() {
        synchronized (LOCK) {
            if (lib != null) return lib;
            if (loadError == null) {
                String path = resolvePath();
                try {
                    // Only an absolute app-owned path reaches this call; no
                    // JNA search path or system-library fallback is permitted.
                    lib = Native.load(path, Lib.class);
                } catch (Throwable failure) { // UnsatisfiedLinkError et al.
                    loadError = "load " + path + ": " + failure.getMessage();
                }
            }
        }
        if (lib == null) {
            throw new KylinKeystoreError(CODE_BACKEND_UNAVAILABLE, "load",
                    loadError == null ? "" : loadError);
        }
        return lib;
    }

    private static String codeName(int code) {
        switch (code) {
            case C_ERR_NULL_ARG: return CODE_INVALID_ARG;
            case C_ERR_INVALID_UTF8: return CODE_INVALID_UTF8;
            case C_ERR_NOT_FOUND: return CODE_NOT_FOUND;
            case C_ERR_BUFFER_TOO_SMALL: return CODE_BUFFER_TOO_SMALL;
            case C_ERR_BACKEND_UNAVAILABLE: return CODE_BACKEND_UNAVAILABLE;
            case C_ERR_ACCESS_DENIED: return CODE_ACCESS_DENIED;
            case C_ERR_NOT_UTF8: return CODE_NOT_UTF8;
            case C_ERR_OTHER: return CODE_OTHER;
            default: return CODE_OTHER;
        }
    }

    // Fetch the thread-local detail text after a failed call on this thread.
    // The text never contains a secret value (core contract).
    private static String lastError(Lib lib) {
        byte[] buf = new byte[512];
        if (lib.kylinkeystore_last_error(buf, buf.length) != C_OK) {
            return "";
        }
        int end = 0;
        while (end < buf.length && buf[end] != 0) end++;
        return new String(buf, 0, end, StandardCharsets.UTF_8);
    }

    private static KylinKeystoreError error(Lib lib, String op, int code) {
        return new KylinKeystoreError(codeName(code), op, lastError(lib));
    }

    /**
     * Encode an argument the C ABI can carry.
     *
     * <p>Java's {@code String.getBytes(UTF_8)} silently replaces malformed
     * input, so unpaired surrogates are rejected explicitly (matching the
     * {@code invalid_utf8} code every other wrapper uses); an embedded NUL
     * would truncate the NUL-terminated C string and is rejected as
     * {@code invalid_arg}.
     */
    private static byte[] encode(String text, String op) {
        if (text.indexOf('\u0000') >= 0) {
            throw new KylinKeystoreError(CODE_INVALID_ARG, op, "embedded NUL byte");
        }
        CharsetEncoder encoder = StandardCharsets.UTF_8.newEncoder()
                .onMalformedInput(CodingErrorAction.REPORT)
                .onUnmappableCharacter(CodingErrorAction.REPORT);
        try {
            ByteBuffer bytes = encoder.encode(CharBuffer.wrap(text));
            // JNA passes byte[] to char* WITHOUT a NUL terminator (only String
            // arguments get one), so the C side would read past the array into
            // whatever the heap holds next. Append it explicitly.
            byte[] out = new byte[bytes.remaining() + 1];
            bytes.get(out, 0, bytes.remaining());
            return out;
        } catch (CharacterCodingException failure) {
            throw new KylinKeystoreError(CODE_INVALID_UTF8, op,
                    "input is not valid UTF-8: " + failure.getMessage());
        }
    }

    /** Store (or overwrite) {@code value} under {@code name}. */
    public static void set(String name, String value) {
        byte[] n = encode(name, "set");
        byte[] v = encode(value, "set");
        Lib l = require();
        int code = l.kylinkeystore_set(n, v);
        if (code != C_OK) throw error(l, "set", code);
    }

    /**
     * Read the secret stored under {@code name}.
     *
     * @throws KylinKeystoreError with {@code code() == not_found} when the
     *         entry does not exist
     */
    public static Secret get(String name) {
        byte[] n = encode(name, "get");
        Lib l = require();
        int cap = INITIAL_BUFFER;
        byte[] buf = new byte[cap];
        while (true) {
            LongByReference outLen = new LongByReference(0);
            int code = l.kylinkeystore_get(n, buf, cap, outLen);
            if (code == C_OK) {
                long written = outLen.getValue();
                int len = written > Integer.MAX_VALUE ? Integer.MAX_VALUE : (int) written;
                String value = new String(buf, 0, len, StandardCharsets.UTF_8);
                Arrays.fill(buf, (byte) 0);
                return new Secret(value);
            }
            if (code != C_ERR_BUFFER_TOO_SMALL || cap >= MAX_BYTES) {
                Arrays.fill(buf, (byte) 0);
                throw error(l, "get", code);
            }
            Arrays.fill(buf, (byte) 0);
            cap = cap * 2 > MAX_BYTES ? MAX_BYTES : cap * 2;
            buf = new byte[cap];
        }
    }

    /** Delete the secret stored under {@code name}. A missing entry is not an error. */
    public static void delete(String name) {
        byte[] n = encode(name, "delete");
        Lib l = require();
        int code = l.kylinkeystore_delete(n);
        if (code != C_OK) throw error(l, "delete", code);
    }

    /** Whether {@code name} is stored in the keystore. */
    public static boolean exists(String name) {
        byte[] n = encode(name, "exists");
        Lib l = require();
        int result = l.kylinkeystore_exists(n);
        if (result == 1) return true;
        if (result == 0) return false;
        // The core returns a NEGATED error code for keystore failures.
        throw error(l, "exists", -result);
    }

    /** The backend identifier, e.g. {@code "os-keystore"}. */
    public static String backendName() {
        Lib l = require();
        int cap = 64;
        byte[] buf = new byte[cap];
        while (true) {
            int code = l.kylinkeystore_backend_name(buf, cap);
            if (code == C_OK) {
                int end = 0;
                while (end < buf.length && buf[end] != 0) end++;
                String value = new String(buf, 0, end, StandardCharsets.UTF_8);
                Arrays.fill(buf, (byte) 0);
                return value;
            }
            if (code != C_ERR_BUFFER_TOO_SMALL || cap >= MAX_BYTES) {
                Arrays.fill(buf, (byte) 0);
                throw error(l, "backend_name", code);
            }
            Arrays.fill(buf, (byte) 0);
            cap *= 2;
            buf = new byte[cap];
        }
    }
}
