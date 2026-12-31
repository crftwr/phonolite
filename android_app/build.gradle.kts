// Build with build.sh, which stages what this file reads from build/ first:
//   build/stage/jniLibs/<abi>/libphono.so   the audio engine
//   build/stage/python/                     phonolite, puikit and the sample songs
plugins {
    id("com.android.application") version "8.13.2"
    id("org.jetbrains.kotlin.android") version "2.4.21"
    id("com.chaquo.python") version "17.2.0"
}

// The version is pyproject.toml's: X.Y.Z -> versionCode XXYYZZ.
val appVersion: String = Regex("""^version\s*=\s*"(\d+\.\d+\.\d+)"""", RegexOption.MULTILINE)
    .find(file("../pyproject.toml").readText())?.groupValues?.get(1)
    ?: error("no X.Y.Z version in pyproject.toml")

android {
    namespace = "io.github.crftwr.phonolite"
    compileSdk = 36
    defaultConfig {
        applicationId = "io.github.crftwr.phonolite"
        minSdk = 29  // Typeface.CustomFallbackBuilder, SurfaceHolder.lockHardwareCanvas
        targetSdk = 36
        versionCode = appVersion.split(".").fold(0) { n, part -> n * 100 + part.toInt() }
        versionName = appVersion
        ndk { abiFilters += listOf("arm64-v8a", "x86_64") }
    }
    buildTypes {
        // Its own app, so it installs beside a release build.
        getByName("debug") { applicationIdSuffix = ".debug" }
    }
    sourceSets {
        getByName("main") { jniLibs.srcDir(layout.buildDirectory.dir("stage/jniLibs")) }
    }
    packaging {
        // Extracted to nativeLibraryDir: ctypes opens libphono.so by path.
        jniLibs { useLegacyPackaging = true }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

kotlin { jvmToolchain(17) }

chaquopy {
    defaultConfig {
        version = "3.13"
        buildPython(System.getenv("PHONO_BUILD_PYTHON") ?: "python3.13")
        // Opened by path: PuiKit's fonts, the songs and the shaders.
        extractPackages("puikit", "phonolite", "phonolite_songs")
    }
    sourceSets {
        getByName("main") { srcDir(layout.buildDirectory.dir("stage/python")) }
    }
}
