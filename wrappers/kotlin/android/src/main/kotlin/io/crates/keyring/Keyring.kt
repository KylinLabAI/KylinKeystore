// Bridge to `android-native-keyring-store`'s NDK context initialiser.
//
// Its Rust entry point is `Java_io_crates_keyring_Keyring_00024Companion_initializeNdkContext`
// and is linked into the same `libkylinkeystore.so`, so this class loads that
// library rather than a second one.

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
