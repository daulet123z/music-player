#define PY_SSIZE_T_CLEAN
#import "PythonBridge.h"
#import <Python/Python.h>

static NSData *(^protectBlock)(NSData *);
static NSData *(^unprotectBlock)(NSData *);
static NSString *(^webBlock)(NSString *, NSString *);

// --- Модуль _native: что Python может попросить у приложения ---

static PyObject *throughCipher(PyObject *args, NSData *(^block)(NSData *)) {
    const char *bytes;
    Py_ssize_t size;
    if (!PyArg_ParseTuple(args, "y#", &bytes, &size)) return NULL;
    NSData *input = [NSData dataWithBytes:bytes length:(NSUInteger)size];
    NSData *output;
    Py_BEGIN_ALLOW_THREADS
    output = block ? block(input) : nil;
    Py_END_ALLOW_THREADS
    if (!output) {
        PyErr_SetString(PyExc_RuntimeError, "Не получилось обратиться к ключу в Keychain");
        return NULL;
    }
    return PyBytes_FromStringAndSize(output.bytes, (Py_ssize_t)output.length);
}

static PyObject *native_protect(PyObject *self, PyObject *args) { return throughCipher(args, protectBlock); }
static PyObject *native_unprotect(PyObject *self, PyObject *args) { return throughCipher(args, unprotectBlock); }

static PyObject *native_web(PyObject *self, PyObject *args) {
    const char *action, *json;
    if (!PyArg_ParseTuple(args, "ss", &action, &json)) return NULL;
    NSString *name = @(action), *input = @(json), *output;
    Py_BEGIN_ALLOW_THREADS   // окно живёт в главном потоке и отвечает не сразу
    output = webBlock ? webBlock(name, input) : nil;
    Py_END_ALLOW_THREADS
    if (!output) {
        PyErr_SetString(PyExc_RuntimeError, "Окно с сайтом Spotify не открылось");
        return NULL;
    }
    return PyUnicode_FromString(output.UTF8String);
}

static PyMethodDef nativeMethods[] = {
    {"protect", native_protect, METH_VARARGS, NULL},
    {"unprotect", native_unprotect, METH_VARARGS, NULL},
    {"web", native_web, METH_VARARGS, NULL},
    {NULL, NULL, 0, NULL},
};
static struct PyModuleDef nativeModule = {PyModuleDef_HEAD_INIT, "_native", NULL, -1, nativeMethods};
static PyObject *initNative(void) { return PyModule_Create(&nativeModule); }

static NSString *failure(PyConfig *config, PyStatus status, NSString *what) {
    PyConfig_Clear(config);
    return [NSString stringWithFormat:@"Python не запустился (%@): %s", what, status.err_msg ?: "?"];
}

@implementation PythonBridge

+ (NSData *(^)(NSData *))protect { return protectBlock; }
+ (void)setProtect:(NSData *(^)(NSData *))block { protectBlock = [block copy]; }
+ (NSData *(^)(NSData *))unprotect { return unprotectBlock; }
+ (void)setUnprotect:(NSData *(^)(NSData *))block { unprotectBlock = [block copy]; }

+ (NSString *(^)(NSString *, NSString *))web { return webBlock; }
+ (void)setWeb:(NSString *(^)(NSString *, NSString *))block { webBlock = [block copy]; }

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

    PyImport_AppendInittab("_native", initNative);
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
