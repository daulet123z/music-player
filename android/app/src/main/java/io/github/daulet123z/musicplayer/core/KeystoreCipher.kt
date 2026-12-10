package io.github.daulet123z.musicplayer.core

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Шифр для хранилища входа (player/vault.py) — аналог DPAPI на Windows.
 *
 * Ключ AES-256 создаётся внутри Android Keystore (на S24 — в защищённом чипе)
 * и наружу не выходит: ни мы, ни другое приложение его прочитать не можем,
 * а файлы хранилища без него — просто мусор. Удалили приложение — ключ
 * удаляется вместе с ним.
 *
 * Python вызывает protect/unprotect напрямую (Chaquopy): bytes -> ByteArray.
 * Формат блока: 12 байт IV + шифротекст с тегом GCM (подделку GCM замечает).
 */
class KeystoreCipher(private val alias: String = "music-player-vault") {

    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(alias, null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(
            KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return generator.generateKey()
    }

    fun protect(data: ByteArray): ByteArray {
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.ENCRYPT_MODE, key())  // IV выбирает сам Keystore — случайный
        return cipher.iv + cipher.doFinal(data)
    }

    fun unprotect(data: ByteArray): ByteArray {
        require(data.size > IV_SIZE) { "Запись хранилища повреждена" }
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, data, 0, IV_SIZE))
        return cipher.doFinal(data, IV_SIZE, data.size - IV_SIZE)
    }

    private companion object {
        const val TRANSFORMATION = "AES/GCM/NoPadding"
        const val IV_SIZE = 12
    }
}
