"""End-to-end tests for the Python wrapper against the real OS keystore.

Run: python -m unittest discover -s wrappers/python
Every test uses a unique secret name and deletes it afterwards.
"""

from __future__ import annotations

import os
import time
import unittest

import kylinkeystore as ks


def unique_name(label: str) -> str:
    return (
        f"kylinkeystore.wrapper-python.test.{label}."
        f"{os.getpid()}.{time.time_ns()}"
    )


class SecretNameMixin(unittest.TestCase):
    def setUp(self) -> None:
        self._names: list[str] = []

    def name(self, label: str) -> str:
        name = unique_name(label)
        self._names.append(name)
        return name

    def tearDown(self) -> None:
        for name in self._names:
            try:
                ks.delete(name)
            except ks.KylinKeystoreError:
                pass


class TestRoundTrip(SecretNameMixin, unittest.TestCase):
    def test_set_get_exists_delete(self) -> None:
        name = self.name("round-trip")
        value = "correct horse battery staple"

        self.assertFalse(ks.exists(name))
        ks.set(name, value)
        self.assertTrue(ks.exists(name))

        secret = ks.get(name)
        self.assertEqual(secret.expose(), value)

        ks.delete(name)
        self.assertFalse(ks.exists(name))
        with self.assertRaises(ks.KylinKeystoreError) as ctx:
            ks.get(name)
        self.assertEqual(ctx.exception.code, ks.NOT_FOUND)

    def test_overwrite_replaces_the_previous_value(self) -> None:
        name = self.name("overwrite")
        ks.set(name, "first")
        ks.set(name, "second")
        self.assertEqual(ks.get(name).expose(), "second")

    def test_missing_secret_raises_not_found(self) -> None:
        name = self.name("missing")
        with self.assertRaises(ks.KylinKeystoreError) as ctx:
            ks.get(name)
        self.assertEqual(ctx.exception.code, ks.NOT_FOUND)
        self.assertFalse(ks.exists(name))

    def test_deleting_a_missing_secret_is_not_an_error(self) -> None:
        name = self.name("delete-missing")
        ks.delete(name)
        ks.delete(name)

    def test_empty_value_round_trips(self) -> None:
        name = self.name("empty")
        ks.set(name, "")
        secret = ks.get(name)
        self.assertEqual(secret.expose(), "")
        self.assertTrue(secret.is_empty())

    def test_unicode_value_round_trips(self) -> None:
        name = self.name("unicode")
        value = "密钥-🔑-café-ß-日本語"
        ks.set(name, value)
        self.assertEqual(ks.get(name).expose(), value)

    def test_long_value_round_trips(self) -> None:
        name = self.name("long")
        # Windows Credential Manager rejects secrets around 1400+ bytes, so the
        # cross-language fixture (and this test) stay at 1200. This size also
        # forces the get() buffer to double past its 1024-byte start.
        value = "k" * 1200
        ks.set(name, value)
        self.assertEqual(ks.get(name).expose(), value)


class TestGuards(unittest.TestCase):
    def test_embedded_nul_is_rejected(self) -> None:
        for op in (
            lambda: ks.set("kylinkeystore.test.nul", "a\x00b"),
            lambda: ks.get("a\x00b"),
            lambda: ks.delete("a\x00b"),
            lambda: ks.exists("a\x00b"),
        ):
            with self.assertRaises(ks.KylinKeystoreError) as ctx:
                op()
            self.assertEqual(ctx.exception.code, ks.INVALID_ARG)

    def test_error_message_masks_the_value(self) -> None:
        with self.assertRaises(ks.KylinKeystoreError) as ctx:
            ks.set("kylinkeystore.test.nul", "s3cr3t-value\x00")
        self.assertNotIn("s3cr3t-value", str(ctx.exception))

    def test_lone_surrogate_is_rejected(self) -> None:
        # Python str can hold a lone surrogate; utf-8 encoding would raise,
        # and the wrapper must surface that as invalid_utf8 (not crash and
        # not silently store U+FFFD).
        with self.assertRaises(ks.KylinKeystoreError) as ctx:
            ks.set("kylinkeystore.test.surrogate", "bad\ud800tail")
        self.assertEqual(ctx.exception.code, ks.INVALID_UTF8)
        with self.assertRaises(ks.KylinKeystoreError) as ctx:
            ks.get("bad\ud800")
        self.assertEqual(ctx.exception.code, ks.INVALID_UTF8)


class TestRedaction(SecretNameMixin, unittest.TestCase):
    def test_secret_never_renders_the_value(self) -> None:
        name = self.name("redaction")
        value = "hunter2-do-not-print"
        ks.set(name, value)
        secret = ks.get(name)
        for rendered in (str(secret), repr(secret), f"{secret!r}"):
            self.assertNotIn(value, rendered)
        self.assertEqual(str(secret), "****")
        self.assertEqual(repr(secret), "Secret(****)")


class TestBackendName(unittest.TestCase):
    def test_backend_name_is_stable(self) -> None:
        self.assertEqual(ks.backend_name(), "os-keystore")


if __name__ == "__main__":
    unittest.main()
