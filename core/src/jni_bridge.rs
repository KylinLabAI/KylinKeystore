//! JNI surface for the Android wrapper.
//!
//! Android has no C FFI-free way to reach Rust, and the Kotlin desktop wrapper
//! (JNA) cannot ship on Android. This module exports the four operations for
//! `ai.kylinlab.kylinkeystore.NativeBridge`; the thin Kotlin facade in
//! `wrappers/kotlin/android` is the only caller. Errors cross the boundary as
//! `KylinKeystoreException(code, op, detail)` carrying the same stable codes the
//! C ABI uses (`core/include/kylinkeystore.h`). A null argument is code 1
//! (`invalid_arg`, the wrapper name for the C ABI's null-arg); a panic inside a
//! platform store is caught in `mobile.rs` and surfaces as code 5
//! (`backend_unavailable`), never as an unwind across `extern "system"`.
//!
//! The store also needs the Android application context; that is supplied by
//! the app through `android-native-keyring-store`'s
//! `Java_io_crates_keyring_Keyring_00024Companion_initializeNdkContext`
//! entry, which is linked into this same `libkylinkeystore.so`.

use jni::objects::{JClass, JString};
use jni::objects::{JThrowable, JValue};
use jni::sys::{jboolean, jint, jstring, JNI_FALSE, JNI_TRUE};
use jni::JNIEnv;

use crate::SecretError;

const EXCEPTION_CLASS: &str = "ai/kylinlab/kylinkeystore/KylinKeystoreException";

/// Map an SDK error to the stable ABI code documented in
/// `core/include/kylinkeystore.h`.
fn code_of(error: &SecretError) -> jint {
    match error {
        SecretError::BackendUnavailable { .. } => 5,
        SecretError::AccessDenied { .. } => 6,
        SecretError::NotUtf8 { .. } => 7,
        SecretError::Other { .. } => 8,
    }
}

fn raise(env: &mut JNIEnv<'_>, op: &str, code: jint, detail: &str) {
    if env.exception_check().unwrap_or(false) {
        return;
    }
    // `op` and the detail never carry a secret value.
    let raised = (|| -> jni::errors::Result<()> {
        let class = env.find_class(EXCEPTION_CLASS)?;
        let operation = env.new_string(op)?;
        let text = env.new_string(detail)?;
        let object = env.new_object(
            class,
            "(ILjava/lang/String;Ljava/lang/String;)V",
            &[
                JValue::Int(code),
                JValue::Object(&operation),
                JValue::Object(&text),
            ],
        )?;
        env.throw(JThrowable::from(object))?;
        Ok(())
    })();
    if raised.is_err() {
        let _ = env.throw_new(
            "java/lang/RuntimeException",
            "kylinkeystore: cannot raise detail",
        );
    }
}

fn throw_error(env: &mut JNIEnv<'_>, op: &str, error: &SecretError) {
    let detail = error.to_string();
    raise(env, op, code_of(error), &detail);
}

/// Reject a null argument as `invalid_arg` (code 1, the wrapper name for the
/// C ABI's null-arg). The Kotlin facade declares non-null parameters, so this
/// only fires when the JNI surface is called directly.
fn throw_null_arg(env: &mut JNIEnv<'_>, op: &str) {
    raise(env, op, 1, "name and value must be non-null strings");
}

fn read_string(env: &mut JNIEnv<'_>, value: &JString<'_>) -> Option<String> {
    env.get_string(value).ok().map(String::from)
}

/// Report the stable backend identifier (`os-keystore`).
#[no_mangle]
pub extern "system" fn Java_ai_kylinlab_kylinkeystore_NativeBridge_backendName<'local>(
    env: JNIEnv<'local>,
    _class: JClass<'local>,
) -> jstring {
    env.new_string(crate::BACKEND_NAME)
        .map(|text| text.into_raw())
        .unwrap_or(std::ptr::null_mut())
}

/// Store (or overwrite) a value. The value arrives as a JNI string and is
/// never echoed back.
#[no_mangle]
pub extern "system" fn Java_ai_kylinlab_kylinkeystore_NativeBridge_set<'local>(
    mut env: JNIEnv<'local>,
    _class: JClass<'local>,
    name: JString<'local>,
    value: JString<'local>,
) {
    let (Some(name), Some(value)) = (read_string(&mut env, &name), read_string(&mut env, &value))
    else {
        throw_null_arg(&mut env, "set");
        return;
    };
    if let Err(error) = crate::set(&name, &value) {
        throw_error(&mut env, "set", &error);
    }
}

/// Read a value. A missing entry returns `null`; failures throw.
#[no_mangle]
pub extern "system" fn Java_ai_kylinlab_kylinkeystore_NativeBridge_get<'local>(
    mut env: JNIEnv<'local>,
    _class: JClass<'local>,
    name: JString<'local>,
) -> jstring {
    let Some(name) = read_string(&mut env, &name) else {
        throw_null_arg(&mut env, "get");
        return std::ptr::null_mut();
    };
    match crate::get(&name) {
        Ok(Some(secret)) => match env.new_string(secret.expose()) {
            Ok(text) => text.into_raw(),
            Err(_) => std::ptr::null_mut(),
        },
        Ok(None) => std::ptr::null_mut(),
        Err(error) => {
            throw_error(&mut env, "get", &error);
            std::ptr::null_mut()
        }
    }
}

/// Delete a value. A missing entry is not an error.
#[no_mangle]
pub extern "system" fn Java_ai_kylinlab_kylinkeystore_NativeBridge_delete<'local>(
    mut env: JNIEnv<'local>,
    _class: JClass<'local>,
    name: JString<'local>,
) {
    let Some(name) = read_string(&mut env, &name) else {
        throw_null_arg(&mut env, "delete");
        return;
    };
    if let Err(error) = crate::delete(&name) {
        throw_error(&mut env, "delete", &error);
    }
}

/// Whether an entry exists.
#[no_mangle]
pub extern "system" fn Java_ai_kylinlab_kylinkeystore_NativeBridge_exists<'local>(
    mut env: JNIEnv<'local>,
    _class: JClass<'local>,
    name: JString<'local>,
) -> jboolean {
    let Some(name) = read_string(&mut env, &name) else {
        throw_null_arg(&mut env, "exists");
        return JNI_FALSE;
    };
    match crate::exists(&name) {
        Ok(true) => JNI_TRUE,
        Ok(false) => JNI_FALSE,
        Err(error) => {
            throw_error(&mut env, "exists", &error);
            JNI_FALSE
        }
    }
}
