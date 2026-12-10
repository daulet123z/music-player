// Версии плагинов — в одном месте. AGP 9 сам собирает Kotlin; строка с
// kotlin.android (apply false) лишь задаёт версию Kotlin, а плагин compose
// обязан быть той же версии.
plugins {
    id("com.android.application") version "9.5.3" apply false
    id("org.jetbrains.kotlin.android") version "2.5.0" apply false
    id("org.jetbrains.kotlin.plugin.compose") version "2.5.0" apply false
    id("com.chaquo.python") version "17.2.0" apply false   // Python внутри приложения
}
