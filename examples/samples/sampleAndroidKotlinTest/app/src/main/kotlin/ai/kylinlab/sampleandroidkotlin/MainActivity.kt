package ai.kylinlab.sampleandroidkotlin

import android.app.Activity
import android.os.Bundle
import android.text.InputType
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import ai.kylinlab.kylinkeystore.KylinKeystoreException
import ai.kylinlab.kylinkeystore.backendName
import ai.kylinlab.kylinkeystore.delete
import ai.kylinlab.kylinkeystore.exists
import ai.kylinlab.kylinkeystore.get
import ai.kylinlab.kylinkeystore.initialize
import ai.kylinlab.kylinkeystore.set
import java.util.UUID

/**
 * Android GUI sample: the five operations plus the in-app self-test (E2E-23).
 *
 * The screen never renders a secret value — only its name, whether it exists,
 * and its length. The self-test exercises round trip, overwrite, missing
 * lookup, delete, delete-when-missing, and the backend identifier against the
 * real Android Keystore.
 */
class MainActivity : Activity() {
    private val prefix = "sample-android-kotlin"
    private lateinit var nameInput: EditText
    private lateinit var valueInput: EditText
    private lateinit var output: TextView

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)

        val column = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(48, 48, 48, 48)
        }
        val status = TextView(this).apply {
            text = "initialising Android Keystore…"
            textSize = 14f
        }
        column.addView(status)

        nameInput = EditText(this).apply {
            hint = "entry name"
            setText("$prefix/entry")
        }
        column.addView(nameInput)

        valueInput = EditText(this).apply {
            hint = "value (sent to the keystore, never displayed)"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        column.addView(valueInput)

        val actions = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        actions.addView(button("Backend") { show("backend: ${backendName()}") })
        actions.addView(button("Set") {
            val value = valueInput.text.toString()
            set(nameInput.text.toString(), value)
            valueInput.setText("")
            show("stored ${nameInput.text} (${value.length} chars)")
        })
        actions.addView(button("Get") {
            val secret = get(nameInput.text.toString())
            show("get ${nameInput.text}: ${secret} (${secret.expose().length} chars)")
        })
        actions.addView(button("Delete") {
            delete(nameInput.text.toString())
            show("deleted ${nameInput.text}")
        })
        actions.addView(button("Exists") {
            show("exists ${nameInput.text}: ${exists(nameInput.text.toString())}")
        })
        column.addView(actions)

        column.addView(button("Run self-test (E2E-23)") { output.text = selfTest() })

        output = TextView(this).apply {
            textSize = 13f
            setPadding(0, 24, 0, 0)
        }
        column.addView(output)

        setContentView(ScrollView(this).apply { addView(column) })

        try {
            initialize(applicationContext)
            status.text = "Android Keystore ready — backend ${backendName()}"
        } catch (failure: Throwable) {
            status.text = "keystore unavailable: ${failure.message}"
        }
    }

    private fun button(label: String, action: () -> Unit): Button =
        Button(this).apply {
            text = label
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            )
            setOnClickListener {
                try {
                    action()
                } catch (failure: Throwable) {
                    show("error: ${failure.message}")
                }
            }
        }

    private fun show(line: String) {
        output.text = line
    }

    private fun selfTest(): String {
        val lines = mutableListOf<String>()
        val name = "$prefix/self-test/${UUID.randomUUID()}"
        val value = "value-${UUID.randomUUID()}"
        var passed = 0
        var total = 0

        fun check(label: String, block: () -> Unit) {
            total += 1
            try {
                block()
                passed += 1
                lines += "PASS $label"
            } catch (failure: Throwable) {
                lines += "FAIL $label: ${failure.message}"
            }
        }

        check("set/get round trip") {
            set(name, value)
            check(get(name).expose() == value) { "value mismatch" }
            check(get(name).toString() == "****") { "Secret.toString leaked" }
        }
        check("overwrite") {
            set(name, "second")
            check(get(name).expose() == "second") { "overwrite failed" }
        }
        check("exists") { check(exists(name)) { "exists false after set" } }
        check("missing get is not_found") {
            try {
                get("$name-missing")
                throw IllegalStateException("missing lookup succeeded")
            } catch (failure: KylinKeystoreException) {
                check(failure.code == "not_found") { "code was ${failure.code}" }
            }
        }
        check("delete") {
            delete(name)
            check(!exists(name)) { "entry survived delete" }
        }
        check("delete missing is ok") { delete(name) }
        check("backend") { check(backendName() == "os-keystore") { "backend ${backendName()}" } }

        lines += if (passed == total) {
            "E2E-23 PASS $passed/$total"
        } else {
            "E2E-23 FAIL ${total - passed}/$total"
        }
        return lines.joinToString("\n")
    }
}
