group = "ai.kylinlab.kylinkeystore_flutter"
version = "1.0-SNAPSHOT"

buildscript {
    val kotlinVersion = "2.4.0"
    repositories {
        google()
        mavenCentral()
    }

    dependencies {
        classpath("com.android.tools.build:gradle:9.1.0")
        classpath("org.jetbrains.kotlin:kotlin-gradle-plugin:$kotlinVersion")
    }
}

allprojects {
    repositories {
        google()
        mavenCentral()
    }
}

plugins {
    id("com.android.library")
}

android {
    namespace = "ai.kylinlab.kylinkeystore_flutter"

    compileSdk = 36

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    sourceSets {
        getByName("main") {
            java.srcDirs("src/main/kotlin")
            // `scripts/build.py build --platform android-arm64` produces
            // `libkylinkeystore.so`; the stageCore task copies it into the AAR
            // for the arm64 ABI (KYLINKEYSTORE_ANDROID_LIB points at the
            // slice's lib directory).
            jniLibs.srcDir("build/jniLibs")
        }
    }

    defaultConfig {
        minSdk = 24
    }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

val coreLibDir = System.getenv("KYLINKEYSTORE_ANDROID_LIB")
// `build.py` ships the arm64 slice; an x86_64 emulator host can point at a
// locally built x86_64 slice instead for the E2E-23 run.
val coreAbi = System.getenv("KYLINKEYSTORE_ANDROID_ABI") ?: "arm64-v8a"
if (!coreLibDir.isNullOrBlank()) {
    tasks.register<Copy>("stageCore") {
        from(coreLibDir)
        include("libkylinkeystore.so")
        into("build/jniLibs/$coreAbi")
    }
    tasks.named("preBuild") { dependsOn("stageCore") }
}
