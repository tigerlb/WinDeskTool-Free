"""Small, thread-local IDesktopWallpaper wrapper. No global wallpaper setters."""
import ctypes
import ctypes.wintypes as wt
import uuid


def _guid(value):
    return (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(value).bytes_le)


class DesktopWallpaper:
    def __enter__(self):
        self.ole = ctypes.WinDLL('ole32')
        self.ole.CoInitializeEx.argtypes = [ctypes.c_void_p, wt.DWORD]
        self.ole.CoInitializeEx.restype = ctypes.c_long
        self.ole.CoUninitialize.argtypes = []
        self.ole.CoUninitialize.restype = None
        self.ole.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        self.ole.CoTaskMemFree.restype = None
        self.ole.CoCreateInstance.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.DWORD,
                                             ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        self.ole.CoCreateInstance.restype = ctypes.c_long
        self.initialized = self.ole.CoInitializeEx(None, 2)
        if self.initialized < 0 and self.initialized != -2147417850:
            self._check(self.initialized)
        self.pointer = ctypes.c_void_p()
        clsid = _guid('C2CF3110-460E-4FC1-B9D0-8A1C0C9CC4BD')
        iid = _guid('B92B56A9-8B55-4E14-9A89-0199BBB6F93B')
        result = self.ole.CoCreateInstance(ctypes.byref(clsid), None, 5,
                                           ctypes.byref(iid), ctypes.byref(self.pointer))
        if result < 0:
            if self.initialized >= 0:
                self.ole.CoUninitialize()
            self._check(result)
        self.vtable = ctypes.cast(self.pointer,
            ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        return self

    @staticmethod
    def _check(result):
        if result < 0:
            raise OSError(f'Windows 壁纸接口失败：0x{result & 0xffffffff:08X}')

    def _call(self, index, types, *args):
        method = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(self.vtable[index])
        result = method(self.pointer, *args)
        self._check(result)
        return result

    def _string(self, index, types, *args):
        result = ctypes.c_void_p()
        try:
            self._call(index, types + [ctypes.POINTER(ctypes.c_void_p)], *args, ctypes.byref(result))
            return ctypes.wstring_at(result) if result.value else ''
        finally:
            if result.value:
                self.ole.CoTaskMemFree(result)

    def wallpaper(self, monitor_id):
        if not monitor_id:
            raise ValueError('请先选择显示器')
        return self._string(4, [wt.LPCWSTR], monitor_id)

    def monitors(self):
        count = wt.UINT()
        self._call(6, [ctypes.POINTER(wt.UINT)], ctypes.byref(count))
        monitors = []
        for i in range(count.value):
            identity = self._string(5, [wt.UINT], i)
            rect = wt.RECT()
            try:
                self._call(7, [wt.LPCWSTR, ctypes.POINTER(wt.RECT)], identity, ctypes.byref(rect))
            except OSError:
                continue  # Windows also enumerates previously connected displays.
            if rect.right <= rect.left or rect.bottom <= rect.top:
                continue
            bounds = (rect.left, rect.top, rect.right, rect.bottom)
            monitors.append({'id': identity, 'rect': bounds, 'device': _device_name(rect),
                             'size': (rect.right-rect.left, rect.bottom-rect.top),
                             'primary': rect.left == 0 and rect.top == 0})
        return monitors

    def background(self):
        value = wt.DWORD()
        self._call(9, [ctypes.POINTER(wt.DWORD)], ctypes.byref(value))
        return value.value & 255, value.value >> 8 & 255, value.value >> 16 & 255

    def target(self, monitor_id):
        monitors = self.monitors()
        target = next((item for item in monitors if item['id'] == monitor_id), None)
        if target is None:
            raise OSError('所选显示器已断开，请重新选择')
        if sum(item['rect'] == target['rect'] for item in monitors) > 1:
            raise OSError('复制显示模式不能单独设置一块屏幕，请先使用扩展显示模式')
        position = ctypes.c_int()
        self._call(11, [ctypes.POINTER(ctypes.c_int)], ctypes.byref(position))
        if position.value == 5:
            raise OSError('当前为跨屏壁纸模式，请先在 Windows 背景设置中改为“填充”等非跨屏方式')
        status = wt.DWORD()
        self._call(17, [ctypes.POINTER(wt.DWORD)], ctypes.byref(status))
        if status.value & 2:
            raise OSError('当前正在播放壁纸幻灯片，请先在 Windows 背景设置中改为“图片”')
        return target

    def set(self, monitor_id, path):
        # Never pass NULL (which means every monitor) or change the global position/color.
        self.target(monitor_id)
        self._call(3, [wt.LPCWSTR, wt.LPCWSTR], monitor_id, str(path))

    def __exit__(self, *args):
        release = ctypes.WINFUNCTYPE(wt.ULONG, ctypes.c_void_p)(self.vtable[2])
        release(self.pointer)
        if self.initialized >= 0:
            self.ole.CoUninitialize()


def _device_name(rect):
    class MonitorInfo(ctypes.Structure):
        _fields_ = [('size', wt.DWORD), ('monitor', wt.RECT), ('work', wt.RECT),
                    ('flags', wt.DWORD), ('device', wt.WCHAR * 32)]
    api = ctypes.WinDLL('user32')
    api.MonitorFromRect.argtypes = [ctypes.POINTER(wt.RECT), wt.DWORD]
    api.MonitorFromRect.restype = wt.HANDLE
    api.GetMonitorInfoW.argtypes = [wt.HANDLE, ctypes.POINTER(MonitorInfo)]
    api.GetMonitorInfoW.restype = wt.BOOL
    handle = api.MonitorFromRect(ctypes.byref(rect), 0)
    info = MonitorInfo()
    info.size = ctypes.sizeof(info)
    return info.device if handle and api.GetMonitorInfoW(handle, ctypes.byref(info)) else ''
