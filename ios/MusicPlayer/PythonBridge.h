#import <Foundation/Foundation.h>

NS_ASSUME_NONNULL_BEGIN

/// Python внутри приложения. Из Swift зовут не напрямую, а через Core.swift.
@interface PythonBridge : NSObject
/// Запустить Python (один раз за жизнь приложения). Ответ — текст ошибки или nil.
+ (nullable NSString *)start;
/// bridge.call(function, arguments) из ios/python/bridge.py. Из любого потока, кроме главного: ждёт сеть.
+ (NSString *)call:(NSString *)function arguments:(NSString *)json;
@end

NS_ASSUME_NONNULL_END
