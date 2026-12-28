import CryptoKit
import Foundation
import Security

/// Шифр хранилища входов (player/vault.py) — то же, что DPAPI на Windows и Keystore на Android.
///
/// Ключ AES-256 создаётся один раз и живёт в Keychain этого iPhone: в резервные копии на
/// другие устройства не уходит. Файлы входов без него — мусор.
enum VaultKey {
    private static let query: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: "music-player-vault",
        kSecAttrAccount as String: "key",
    ]

    static func protect(_ data: Data) -> Data? {
        guard let key = key(create: true) else { return nil }
        return try? AES.GCM.seal(data, using: key).combined
    }

    static func unprotect(_ data: Data) -> Data? {
        guard let key = key(create: false), let box = try? AES.GCM.SealedBox(combined: data) else { return nil }
        return try? AES.GCM.open(box, using: key)
    }

    /// Новый ключ — только если его точно ещё нет. При любой другой ошибке (телефон
    /// заблокирован и т.п.) — nil: новый поверх старого сделал бы все входы нечитаемыми.
    private static func key(create: Bool) -> SymmetricKey? {
        var found: CFTypeRef?
        let status = SecItemCopyMatching(query.merging([kSecReturnData as String: true]) { $1 } as CFDictionary, &found)
        if status == errSecSuccess, let data = found as? Data { return SymmetricKey(data: data) }
        guard status == errSecItemNotFound, create else {
            NSLog("Keychain: ключ не прочитан, код %d", status)
            return nil
        }
        let key = SymmetricKey(size: .bits256)
        let added = SecItemAdd(query.merging([
            kSecValueData as String: key.withUnsafeBytes { Data($0) },
            // Доступен и с заблокированным экраном: музыка играет и плейлисты обновляются в фоне.
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
        ]) { $1 } as CFDictionary, nil)
        if added == errSecDuplicateItem { return self.key(create: false) }  // другой поток успел раньше
        if added != errSecSuccess { NSLog("Keychain: ключ не сохранён, код %d", added) }
        return added == errSecSuccess ? key : nil
    }
}
