plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}
// Release signing is opt-in. The CI supplies these variables from repository
// secrets; without them the release build stays unsigned exactly as before.
val releaseStoreFile = System.getenv("CHATBOX_KEYSTORE_FILE")
val releaseStorePassword = System.getenv("CHATBOX_KEYSTORE_PASSWORD")
val releaseKeyAlias = System.getenv("CHATBOX_KEY_ALIAS")
val releaseKeyPassword = System.getenv("CHATBOX_KEY_PASSWORD")
val releaseSigningReady = listOf(releaseStoreFile, releaseStorePassword, releaseKeyAlias, releaseKeyPassword)
    .all { !it.isNullOrBlank() }

android {
    namespace = "dev.polarzen.chatbox"
    compileSdk = 35
    defaultConfig {
        applicationId = "dev.polarzen.chatbox"
        testInstrumentationRunner = "dev.polarzen.chatbox.AndroidHistoryInstrumentation"
        minSdk = 26
        targetSdk = 35
        versionCode = 31
        versionName = "0.1.31"
    }
    if (releaseSigningReady) {
        signingConfigs {
            create("release") {
                storeFile = file(releaseStoreFile!!)
                storePassword = releaseStorePassword
                keyAlias = releaseKeyAlias
                keyPassword = releaseKeyPassword
            }
        }
    }
    buildTypes {
        if (releaseSigningReady) {
            getByName("release") { signingConfig = signingConfigs.getByName("release") }
        }
    }
    buildFeatures { compose = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}
kotlin { compilerOptions { jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17) } }
dependencies {
    implementation(platform("androidx.compose:compose-bom:2024.12.01"))
    implementation("androidx.activity:activity-compose:1.10.0")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material")
    implementation("com.journeyapps:zxing-android-embedded:4.3.0")
    implementation("com.google.zxing:core:3.5.3")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
}
