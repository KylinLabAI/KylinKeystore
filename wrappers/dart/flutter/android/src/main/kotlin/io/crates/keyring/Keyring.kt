// Bridge to `android-native-keyring-store`'s NDK context initialiser. The Rust
// entry point (`Java_io_crates_keyring_Keyring_00024Companion_initializeNdkContext`)
// is linked into `libkylinkeystore.so`, so this class loads that library.
package io.crates.keyring

import android.content.Context

class Keyring {
    companion object {
        init {
            System.loadLibrary("kylinkeystore")
        }

        external fun initializeNdkContext(context: Context)
    }
}
