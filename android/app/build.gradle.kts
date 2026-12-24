plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.plugin.compose")
    id("com.chaquo.python")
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
        // Номер сборки растёт с каждым коммитом — телефон видит, что это обновление.
        versionCode = commitCount()
        // Проверить окно «Вышла новая версия»: -Pmusicplayer.versionName=0.12.1
        versionName = providers.gradleProperty("musicplayer.versionName").getOrElse("0.12.${commitCount()}")
        // Только 64-битный ARM: это все современные телефоны, в том числе S24.
        // Каждая лишняя архитектура — ещё десятки МБ Python в APK.
        // Для проверки в эмуляторе на ПК: -Pmusicplayer.abi=x86_64
        ndk { abiFilters += providers.gradleProperty("musicplayer.abi").getOrElse("arm64-v8a") }
    }

    // Свой ключ подписи — копия ключа, которым приложение подписано с самого
    // начала, вынесенная из папки Android Studio в ~/.musicplayer (не в репозиторий).
    // Пока ключ тот же, новая версия ставится поверх старой без потери данных:
    // входов, библиотеки и скачанного. Пароли — стандартные для отладочного ключа.
    val appKey = file(providers.gradleProperty("musicplayer.keystore")
        .orElse(System.getProperty("user.home") + "/.musicplayer/signing.keystore").get())
    signingConfigs {
        create("app") {
            storeFile = appKey
            storePassword = "android"
            keyAlias = "androiddebugkey"
            keyPassword = "android"
        }
    }
    buildTypes {
        debug { if (appKey.isFile) signingConfig = signingConfigs.getByName("app") }
        // Эту сборку и раздаём: тот же ключ (ставится поверх debug без потери данных),
        // но без отладки — через adb к данным приложения не подобраться.
        release { if (appKey.isFile) signingConfig = signingConfigs.getByName("app") }
    }

    buildFeatures {
        compose = true
    }
}

fun commitCount(): Int = runCatching {
    providers.exec { commandLine("git", "rev-list", "--count", "HEAD") }.standardOutput.asText.get().trim().toInt()
}.getOrDefault(1)

dependencies {
    val composeBom = platform("androidx.compose:compose-bom:2026.12.00")
    implementation(composeBom)
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.activity:activity-compose:1.13.0")
    implementation("androidx.core:core-ktx:1.19.1")
    implementation("androidx.compose.foundation:foundation")
    // Обложки по сети: Coil (загрузка, кэш в памяти и на диске)
    implementation("io.coil-kt.coil3:coil-compose:3.7.0")
    implementation("io.coil-kt.coil3:coil-network-okhttp:3.7.0")
    // Воспроизведение: ExoPlayer (+ HLS для SoundCloud) и сессия — шторка,
    // экран блокировки, наушники, часы
    implementation("androidx.media3:media3-exoplayer:1.11.1")
    implementation("androidx.media3:media3-exoplayer-hls:1.11.1")
    implementation("androidx.media3:media3-session:1.11.1")
    // Сканер QR от Google: своё окно камеры, разрешение на камеру приложению не нужно
    implementation("com.google.android.gms:play-services-code-scanner:16.1.0")
    // Сканер тянет старый Fragment, с которым запросы разрешений работают с ошибками.
    constraints { implementation("androidx.fragment:fragment:1.8.9") }
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-play-services:1.11.0")
    // Невидимое окно с сайтом Spotify: скрипт до загрузки страницы и свои cookie
    implementation("androidx.webkit:webkit:1.18.0")
    // Синхронизация плейлистов раз в 3 часа, даже когда приложение закрыто
    implementation("androidx.work:work-runtime-ktx:2.12.0")
}

// --- Python (Chaquopy) ------------------------------------------------------
// Общий код с ПК-версией — папка player/ в корне репозитория — копируется в
// сборку как есть, кроме того, что нужно только на ПК: окно (ui/, Qt) и
// движок (engine.py, libmpv).
val sharedPython = layout.buildDirectory.dir("shared-python")
val syncSharedPython = tasks.register<Sync>("syncSharedPython") {
    from(rootDir.resolve("../player")) {
        into("player")
        exclude("**/__pycache__/**", "ui/**", "engine.py")
    }
    into(sharedPython)
}
tasks.matching { it.name.startsWith("merge") && it.name.endsWith("PythonSources") }
    .configureEach { dependsOn(syncSharedPython) }

chaquopy {
    defaultConfig {
        version = "3.15"   // как на ПК: одинаковый Python — одинаковое поведение
        pip {
            install("requests")
            install("ytmusicapi")
            install("yt-dlp")
        }
    }
    sourceSets {
        getByName("main") {
            srcDir(sharedPython)
        }
    }
}
