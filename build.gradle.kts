plugins { id("com.android.application") version "9.0.0" }

// Release signing: SIGNING_KEYSTORE (path to the PKCS12 keystore, alias "nightsabre") and SIGNING_PASSWORD.
// tools/build.sh loads them from ~/.android/nightsabre-release.env, the release workflow from repo secrets.
// Without them the debug key is used (such an APK does not install over a release-signed one).
val releaseKeystore: String? = System.getenv("SIGNING_KEYSTORE")?.takeIf { it.isNotBlank() }

android {
    namespace = "dev.nightsabre.watchface"
    compileSdk = 34
    defaultConfig {
        applicationId = "dev.nightsabre.watchface"
        minSdk = 34          // Wear OS 5+ (WFF v2, needed for weather)
        targetSdk = 34
        versionCode = System.getenv("VERSION_CODE")?.toIntOrNull() ?: 1
        versionName = System.getenv("VERSION_NAME") ?: "dev"
    }
    signingConfigs {
        if (releaseKeystore != null) {
            create("release") {
                storeFile = file(releaseKeystore)
                storeType = "PKCS12"
                storePassword = System.getenv("SIGNING_PASSWORD")
                keyAlias = "nightsabre"
                keyPassword = System.getenv("SIGNING_PASSWORD")
            }
        }
    }
    buildTypes {
        getByName("release") {
            isMinifyEnabled = true   // strips the generated R class, WFF APKs must not contain code
            isShrinkResources = false // watchface.xml is not referenced from code, keep it
            signingConfig = signingConfigs.findByName("release") ?: signingConfigs.getByName("debug")
        }
    }
}
