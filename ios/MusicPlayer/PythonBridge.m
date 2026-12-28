#import "PythonBridge.h"
#import <Python/Python.h>

static NSString *failure(PyConfig *config, PyStatus status, NSString *what) {
    PyConfig_Clear(config);
    return [NSString stringWithFormat:@"Python не запустился (%@): %s", what, status.err_msg ?: "?"];
}

@implementation PythonBridge

+ (nullable NSString *)start {
    static dispatch_once_t once;
    static NSString *error;
    dispatch_once(&once, ^{ error = [self launch]; });
    return error;
}

+ (nullable NSString *)launch {
    NSString *resources = NSBundle.mainBundle.resourcePath;
    NSString *home = [resources stringByAppendingPathComponent:@"python"];
    NSString *lib = [home stringByAppendingFormat:@"/lib/python%d.%d", PY_MAJOR_VERSION, PY_MINOR_VERSION];
    NSString *caches = NSSearchPathForDirectoriesInDomains(NSCachesDirectory, NSUserDomainMask, YES).firstObject;

    PyPreConfig pre;
    PyPreConfig_InitIsolatedConfig(&pre);
    pre.utf8_mode = 1;
    PyConfig config;
    PyConfig_InitIsolatedConfig(&config);
    PyStatus status = Py_PreInitialize(&pre);
    if (PyStatus_Exception(status)) return failure(&config, status, @"подготовка");

    config.buffered_stdio = 0;
    config.install_signal_handlers = 0;
    config.module_search_paths_set = 1;
    // Внутрь приложения писать нельзя, а без сохранённого байт-кода yt-dlp каждый раз
    // загружался бы заново по нескольку секунд. Складываем его в папку кэша.
    config.write_bytecode = 1;
    status = PyConfig_SetBytesString(&config, &config.pycache_prefix,
                                     [caches stringByAppendingPathComponent:@"pycache"].UTF8String);
    if (PyStatus_Exception(status)) return failure(&config, status, @"папка кэша");
    status = PyConfig_SetBytesString(&config, &config.home, home.UTF8String);
    if (PyStatus_Exception(status)) return failure(&config, status, @"папка Python");
    for (NSString *path in @[lib, [lib stringByAppendingPathComponent:@"lib-dynload"],
                             [resources stringByAppendingPathComponent:@"app"],
                             [resources stringByAppendingPathComponent:@"app_packages"]]) {
        wchar_t *wide = Py_DecodeLocale(path.UTF8String, NULL);
        status = PyWideStringList_Append(&config.module_search_paths, wide);
        PyMem_RawFree(wide);
        if (PyStatus_Exception(status)) return failure(&config, status, @"пути");
    }
    status = Py_InitializeFromConfig(&config);
    if (PyStatus_Exception(status)) return failure(&config, status, @"запуск");
    PyConfig_Clear(&config);
    PyEval_SaveThread();  // отпустить Python: дальше его зовут из разных потоков
    return nil;
}

+ (NSString *)call:(NSString *)function arguments:(NSString *)json {
    NSString *answer = nil;
    PyGILState_STATE state = PyGILState_Ensure();
    PyObject *module = PyImport_ImportModule("bridge");
    PyObject *result = module ? PyObject_CallMethod(module, "call", "ss", function.UTF8String, json.UTF8String) : NULL;
    const char *text = result ? PyUnicode_AsUTF8(result) : NULL;
    if (text) answer = [NSString stringWithUTF8String:text];
    else PyErr_Print();  // сюда попадаем, только если сломан сам bridge.py
    Py_XDECREF(result);
    Py_XDECREF(module);
    PyGILState_Release(state);
    return answer ?: @"{\"error\": \"Python не ответил\"}";
}

@end
