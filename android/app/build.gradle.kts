plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.plugin.compose")
}

android {
    namespace = "io.github.daulet123z.musicplayer"
    compileSdk {
        version = release(37) { minorApiLevel = 2 }  // 37.2: этого требуют свежие Compose
    }

    defaultConfig {
        applicationId = "io.github.daulet123z.musicplayer"
        minSdk = 26          // Android 8: ниже уже почти не встречается
        targetSdk = 37       // S24 Ultra — Android 17
        versionCode = 1
        versionName = "0.1"
    }

    buildFeatures {
        compose = true
    }
}

dependencies {
    val composeBom = platform("androidx.compose:compose-bom:2026.12.00")
    implementation(composeBom)
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.activity:activity-compose:1.13.0")
    implementation("androidx.core:core-ktx:1.19.1")
}
