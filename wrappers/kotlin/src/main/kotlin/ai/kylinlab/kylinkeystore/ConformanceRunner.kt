package ai.kylinlab.kylinkeystore

import com.google.gson.Gson
import com.google.gson.JsonObject
import com.google.gson.JsonParser

/**
 * JSON-lines conformance runner for the Kotlin wrapper.
 *
 * `test/runners/conformance.py` starts this process once and sends one JSON
 * request per line; each request is answered with exactly one JSON response
 * line (same protocol as every other language runner):
 *
 *     {"op":"set","name":"...","value":"..."} -> {"ok":true}
 *     {"op":"get","name":"..."}               -> {"ok":true,"value":"..."}
 *     {"op":"delete","name":"..."}            -> {"ok":true}
 *     {"op":"exists","name":"..."}            -> {"ok":true,"exists":true}
 *     {"op":"backend"}                        -> {"ok":true,"backend":"os-keystore"}
 *     failure                                 -> {"ok":false,"error":"<code>","message":"..."}
 *
 * Values travel only over this pipe; the orchestrator compares them by bytes
 * and never prints them.
 */
fun main() {
    val gson = Gson()
    // UTF-8 stdin/stdout: the RPC is UTF-8 by contract, never the platform
    // default charset (GBK/Cp1252 would mangle non-ASCII values).
    val input = System.`in`.bufferedReader(Charsets.UTF_8)
    val output = System.out
    for (line in input.lineSequence()) {
        if (line.isBlank()) continue
        val response: Map<String, Any?> = try {
            val request = JsonParser.parseString(line).asJsonObject
            handle(request)
        } catch (failure: RuntimeException) {
            fail("invalid_arg", "invalid request: ${failure.message}")
        }
        output.write(gson.toJson(response).toByteArray(Charsets.UTF_8))
        output.write('\n'.code)
        output.flush()
    }
}

private fun fail(code: String, message: String): Map<String, Any?> =
    linkedMapOf("ok" to false, "error" to code, "message" to message)

private fun ok(vararg pairs: Pair<String, Any?>): Map<String, Any?> =
    linkedMapOf("ok" to true, *pairs)

private fun handle(request: JsonObject): Map<String, Any?> {
    val op = request.get("op")?.takeUnless { it.isJsonNull }?.asString ?: ""
    val name = request.get("name")?.takeUnless { it.isJsonNull }?.asString ?: ""
    try {
        return when (op) {
            "set" -> {
                val value = request.get("value")?.takeUnless { it.isJsonNull }?.asString ?: ""
                set(name, value)
                ok()
            }
            "get" -> ok("value" to get(name).expose())
            "delete" -> {
                delete(name)
                ok()
            }
            "exists" -> ok("exists" to exists(name))
            "backend" -> ok("backend" to backendName())
            else -> fail("invalid_arg", "unknown op: $op")
        }
    } catch (error: KylinKeystoreException) {
        return fail(error.code, error.message.orEmpty())
    } catch (error: RuntimeException) {
        return fail("other", "${error.javaClass.simpleName}: ${error.message}")
    }
}
