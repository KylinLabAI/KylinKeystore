package ai.kylinlab.kylinkeystore;

import com.google.gson.Gson;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * JSON-lines conformance runner for the Java wrapper.
 *
 * <p>{@code test/runners/conformance.py} starts this process once and sends
 * one JSON request per line; each request is answered with exactly one JSON
 * response line (same protocol as every other language runner):
 *
 * <pre>
 *   {"op":"set","name":"...","value":"..."} -> {"ok":true}
 *   {"op":"get","name":"..."}               -> {"ok":true,"value":"..."}
 *   {"op":"delete","name":"..."}            -> {"ok":true}
 *   {"op":"exists","name":"..."}            -> {"ok":true,"exists":true}
 *   {"op":"backend"}                        -> {"ok":true,"backend":"os-keystore"}
 *   failure                                 -> {"ok":false,"error":"&lt;code&gt;","message":"..."}
 * </pre>
 *
 * <p>Values travel only over this pipe; the orchestrator compares them by
 * bytes and never prints them.
 */
public final class ConformanceRunner {

    private static final Gson GSON = new Gson();

    private static Map<String, Object> fail(String code, String message) {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("ok", false);
        out.put("error", code);
        out.put("message", message);
        return out;
    }

    private static Map<String, Object> handle(JsonObject request) {
        String op = request.has("op") && !request.get("op").isJsonNull()
                ? request.get("op").getAsString() : "";
        String name = request.has("name") && !request.get("name").isJsonNull()
                ? request.get("name").getAsString() : "";
        try {
            switch (op) {
                case "set": {
                    String value = request.has("value") && !request.get("value").isJsonNull()
                            ? request.get("value").getAsString() : "";
                    KylinKeystore.set(name, value);
                    Map<String, Object> out = new LinkedHashMap<>();
                    out.put("ok", true);
                    return out;
                }
                case "get": {
                    KylinKeystore.Secret secret = KylinKeystore.get(name);
                    Map<String, Object> out = new LinkedHashMap<>();
                    out.put("ok", true);
                    out.put("value", secret.expose());
                    return out;
                }
                case "delete": {
                    KylinKeystore.delete(name);
                    Map<String, Object> out = new LinkedHashMap<>();
                    out.put("ok", true);
                    return out;
                }
                case "exists": {
                    Map<String, Object> out = new LinkedHashMap<>();
                    out.put("ok", true);
                    out.put("exists", KylinKeystore.exists(name));
                    return out;
                }
                case "backend": {
                    Map<String, Object> out = new LinkedHashMap<>();
                    out.put("ok", true);
                    out.put("backend", KylinKeystore.backendName());
                    return out;
                }
                default:
                    return fail("invalid_arg", "unknown op: " + op);
            }
        } catch (KylinKeystore.KylinKeystoreError error) {
            return fail(error.code(), error.getMessage());
        } catch (RuntimeException error) {
            return fail("other", error.getClass().getSimpleName() + ": "
                    + error.getMessage());
        }
    }

    public static void main(String[] args) throws Exception {
        // UTF-8 stdin/stdout: the RPC is UTF-8 by contract, never the platform
        // default charset (GBK/Cp1252 would mangle non-ASCII values).
        BufferedReader in = new BufferedReader(
                new InputStreamReader(System.in, StandardCharsets.UTF_8));
        StringBuilder out = new StringBuilder();
        String line;
        while ((line = in.readLine()) != null) {
            if (line.trim().isEmpty()) continue;
            Map<String, Object> response;
            try {
                JsonObject request = JsonParser.parseString(line).getAsJsonObject();
                response = handle(request);
            } catch (RuntimeException failure) {
                response = fail("invalid_arg", "invalid request: " + failure.getMessage());
            }
            out.setLength(0);
            out.append(GSON.toJson(response)).append('\n');
            System.out.write(out.toString().getBytes(StandardCharsets.UTF_8));
            System.out.flush();
        }
    }
}
