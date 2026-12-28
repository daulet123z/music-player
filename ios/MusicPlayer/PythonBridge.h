#import <Foundation/Foundation.h>

NS_ASSUME_NONNULL_BEGIN

/// Python внутри приложения. Из Swift зовут не напрямую, а через Core.swift.
@interface PythonBridge : NSObject
/// Шифр хранилища входов; nil в ответ — не вышло. Задать до start.
@property (class, nonatomic, copy, nullable) NSData *_Nullable (^protect)(NSData *data);
@property (class, nonatomic, copy, nullable) NSData *_Nullable (^unprotect)(NSData *data);
/// Невидимое окно с сайтом Spotify: имя действия, аргументы в JSON -> ответ; nil — не вышло.
@property (class, nonatomic, copy, nullable) NSString *_Nullable (^web)(NSString *action, NSString *json);
/// Запустить Python (один раз за жизнь приложения). Ответ — текст ошибки или nil.
+ (nullable NSString *)start;
/// bridge.call(function, arguments) из ios/python/bridge.py. Из любого потока, кроме главного: ждёт сеть.
+ (NSString *)call:(NSString *)function arguments:(NSString *)json;
@end

NS_ASSUME_NONNULL_END
