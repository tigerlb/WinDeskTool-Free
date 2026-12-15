"""Desktop icon snapshots through Explorer's public Shell COM interfaces."""
import copy
import ctypes
import ctypes.wintypes as wt
from datetime import datetime
import json
import os
from pathlib import Path
import uuid


ICON_SIZES = {'large': 96, 'medium': 48, 'small': 32}
SORT_PROPERTIES = {'name': ('System.ItemNameDisplay', 1),
                   'type': ('System.ItemTypeText', 1),
                   'time': ('System.DateModified', -1)}


class PropertyKey(ctypes.Structure):
    _fields_ = [('fmtid', ctypes.c_ubyte * 16), ('pid', wt.DWORD)]


class SortColumn(ctypes.Structure):
    _fields_ = [('key', PropertyKey), ('direction', ctypes.c_int)]


def property_key(name):
    api = ctypes.WinDLL('propsys')
    api.PSGetPropertyKeyFromName.argtypes = [wt.LPCWSTR, ctypes.POINTER(PropertyKey)]
    api.PSGetPropertyKeyFromName.restype = ctypes.c_long
    key = PropertyKey()
    if api.PSGetPropertyKeyFromName(name, ctypes.byref(key)) < 0:
        raise OSError('无法读取 Windows 排序属性')
    return key


def guid(text):
    return (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


def call(pointer, slot, types, *args):
    table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    method = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(table[slot])
    result = method(pointer, *args)
    if result < 0:
        raise OSError(f'桌面图标接口失败：0x{result & 0xffffffff:08X}')
    return result


class Variant(ctypes.Structure):
    _fields_ = [('vt', wt.WORD), ('r1', wt.WORD), ('r2', wt.WORD), ('r3', wt.WORD),
                ('data', ctypes.c_uint64 * (2 if ctypes.sizeof(ctypes.c_void_p) == 8 else 1))]


class StrRetValue(ctypes.Union):
    _fields_ = [('wide', ctypes.c_void_p), ('offset', wt.UINT), ('ansi', ctypes.c_char * 260)]


class StrRet(ctypes.Structure):
    _fields_ = [('kind', wt.UINT), ('value', StrRetValue)]


def display_geometry():
    api = ctypes.WinDLL('user32')
    class Info(ctypes.Structure):
        _fields_ = [('size', wt.DWORD), ('monitor', wt.RECT), ('work', wt.RECT),
                    ('flags', wt.DWORD), ('name', wt.WCHAR * 32)]
    api.GetMonitorInfoW.argtypes = [wt.HANDLE, ctypes.POINTER(Info)]
    api.GetMonitorInfoW.restype = wt.BOOL
    callback_type = ctypes.WINFUNCTYPE(wt.BOOL, wt.HANDLE, wt.HDC,
                                      ctypes.POINTER(wt.RECT), ctypes.c_ssize_t)
    monitors = []
    def visit(handle, _dc, rect, _data):
        info = Info()
        info.size = ctypes.sizeof(info)
        if api.GetMonitorInfoW(handle, ctypes.byref(info)):
            r = info.monitor
            work = info.work
            monitors.append([info.name, r.left, r.top, r.right, r.bottom,
                             work.left, work.top, work.right, work.bottom])
        return True
    callback = callback_type(visit)
    api.EnumDisplayMonitors.argtypes = [wt.HDC, ctypes.POINTER(wt.RECT), callback_type,
                                       ctypes.c_ssize_t]
    api.EnumDisplayMonitors.restype = wt.BOOL
    if not api.EnumDisplayMonitors(None, None, callback, 0) or not monitors:
        raise OSError('无法读取当前显示器布局')
    return sorted(monitors)


class IconView:
    def __enter__(self):
        self.refs = []
        self.pidls = []
        self.records = []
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
            raise OSError('无法初始化桌面接口')
        try:
            clsid = guid('9BA05972-F6A8-11CF-A442-00A0C90A8F39')
            iid = guid('85CB6900-4D95-11CF-960C-0080C7F4EE85')
            shell = ctypes.c_void_p()
            result = self.ole.CoCreateInstance(ctypes.byref(clsid), None, 5,
                                                ctypes.byref(iid), ctypes.byref(shell))
            if result < 0 or not shell.value:
                raise OSError('无法连接 Windows 桌面，请确认资源管理器正在运行')
            self.refs.append(shell)
            empty = Variant()
            hwnd = ctypes.c_long()
            dispatch = self._output(shell, 15,
                [ctypes.POINTER(Variant), ctypes.POINTER(Variant), ctypes.c_int,
                 ctypes.POINTER(ctypes.c_long), ctypes.c_int],
                ctypes.byref(empty), ctypes.byref(empty), 8, ctypes.byref(hwnd), 1)
            self.hwnd = hwnd.value
            provider = self._query(dispatch, '6D5140C1-7436-11CE-8034-00AA006009FA')
            service = guid('4C96BE40-915C-11CF-99D3-00AA004AE837')
            browser_iid = guid('000214E2-0000-0000-C000-000000000046')
            browser = self._output(provider, 3, [ctypes.c_void_p, ctypes.c_void_p],
                                   ctypes.byref(service), ctypes.byref(browser_iid))
            shell_view = self._output(browser, 15, [])
            self.view = self._query(shell_view, 'cde725b0-ccc9-4519-917e-325d72fab4ce')
            folder_iid = guid('000214E6-0000-0000-C000-000000000046')
            self.folder = self._output(self.view, 5, [ctypes.c_void_p], ctypes.byref(folder_iid))
            return self
        except Exception:
            self.__exit__()
            raise

    def _output(self, pointer, slot, types, *args):
        out = ctypes.c_void_p()
        call(pointer, slot, types + [ctypes.POINTER(ctypes.c_void_p)], *args, ctypes.byref(out))
        if not out.value:
            raise OSError('桌面尚未就绪，请稍后重试')
        self.refs.append(out)
        return out

    def _query(self, pointer, iid):
        identity = guid(iid)
        return self._output(pointer, 0, [ctypes.c_void_p], ctypes.byref(identity))

    def _name(self, pidl, flags):
        result = StrRet()
        call(self.folder, 11, [ctypes.c_void_p, wt.UINT, ctypes.POINTER(StrRet)],
             pidl, flags, ctypes.byref(result))
        if result.kind == 0:
            try:
                return ctypes.wstring_at(result.value.wide) if result.value.wide else ''
            finally:
                self.ole.CoTaskMemFree(result.value.wide)
        if result.kind == 1:
            return ctypes.string_at(pidl.value + result.value.offset).decode('mbcs')
        return bytes(result.value.ansi).split(b'\0', 1)[0].decode('mbcs')

    def advanced_view(self):
        if not hasattr(self, 'view2'):
            self.view2 = self._query(self.view, '1af3a467-214f-4298-908e-06b03e0b39f9')
        return self.view2

    def options(self):
        view = self.advanced_view()
        mode, size, flags, count = ctypes.c_int(), ctypes.c_int(), wt.DWORD(), ctypes.c_int()
        call(view, 36, [ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)],
             ctypes.byref(mode), ctypes.byref(size))
        call(view, 25, [ctypes.POINTER(wt.DWORD)], ctypes.byref(flags))
        call(view, 26, [ctypes.POINTER(ctypes.c_int)], ctypes.byref(count))
        if not 0 <= count.value <= 64:
            raise OSError('桌面排序设置异常')
        columns = (SortColumn * count.value)()
        if count.value:
            call(view, 28, [ctypes.POINTER(SortColumn), ctypes.c_int], columns, count.value)
        return {'mode': mode.value, 'size': size.value, 'auto_arrange': bool(flags.value & 1),
                'sort_columns': [(bytes(c.key), c.direction) for c in columns]}

    def set_size(self, size, mode=1):
        # FVM_ICON keeps desktop labels below icons for all three sizes.
        call(self.advanced_view(), 35, [ctypes.c_int, ctypes.c_int], mode, size)

    def set_auto_arrange(self, enabled):
        # Limit the mask to FWF_AUTOARRANGE; preserve grid alignment and other flags.
        call(self.advanced_view(), 24, [wt.DWORD, wt.DWORD], 1, 1 if enabled else 0)

    def set_sort_columns(self, columns):
        values = (SortColumn * len(columns))(
            *(SortColumn(PropertyKey.from_buffer_copy(key), direction) for key, direction in columns))
        call(self.advanced_view(), 27, [ctypes.POINTER(SortColumn), ctypes.c_int], values, len(values))

    def snapshot(self):
        if self.records:
            raise RuntimeError('每次桌面会话只能读取一次布局')
        count = ctypes.c_int()
        call(self.view, 7, [wt.UINT, ctypes.POINTER(ctypes.c_int)], 2, ctypes.byref(count))
        if not 0 <= count.value <= 10000:
            raise OSError('桌面图标数量异常')
        seen = set()
        for i in range(count.value):
            pidl = ctypes.c_void_p()
            call(self.view, 6, [ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)], i, ctypes.byref(pidl))
            if not pidl.value:
                raise OSError('读取图标失败，请稍后重试')
            self.pidls.append(pidl)
            point = wt.POINT()
            call(self.view, 11, [ctypes.c_void_p, ctypes.POINTER(wt.POINT)], pidl, ctypes.byref(point))
            key = self._name(pidl, 0x8000).casefold()
            if not key or key in seen:
                raise OSError('无法唯一识别桌面图标，未保存布局')
            seen.add(key)
            self.records.append({'key': key, 'label': self._name(pidl, 0),
                                 'x': point.x, 'y': point.y})
        spacing = wt.POINT()
        call(self.view, 12, [ctypes.POINTER(wt.POINT)], ctypes.byref(spacing))
        auto = call(self.view, 14, []) == 0
        api = ctypes.WinDLL('user32')
        api.GetDpiForWindow.argtypes = [wt.HWND]
        api.GetDpiForWindow.restype = wt.UINT
        return {'items': copy.deepcopy(self.records), 'geometry': display_geometry(),
                'spacing': [spacing.x, spacing.y], 'dpi': api.GetDpiForWindow(self.hwnd),
                'auto_arrange': auto}

    def position(self, moves):
        indices = {item['key']: i for i, item in enumerate(self.records)}
        ids = (ctypes.c_void_p * len(moves))(*(self.pidls[indices[item['key']]].value for item in moves))
        points = (wt.POINT * len(moves))(*(wt.POINT(item['x'], item['y']) for item in moves))
        call(self.view, 16, [wt.UINT, ctypes.POINTER(ctypes.c_void_p),
                            ctypes.POINTER(wt.POINT), wt.UINT], len(moves), ids, points, 0x80)

    def __exit__(self, *args):
        for pidl in self.pidls:
            self.ole.CoTaskMemFree(pidl)
        for pointer in reversed(self.refs):
            table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
            ctypes.WINFUNCTYPE(wt.ULONG, ctypes.c_void_p)(table[2])(pointer)
        if self.initialized >= 0:
            self.ole.CoUninitialize()


def capture_layout():
    with IconView() as view:
        snapshot = view.snapshot()
    if not snapshot['items']:
        raise OSError('当前没有可保存的桌面图标；若图标已隐藏，请先显示桌面图标')
    return snapshot


def read_options():
    with IconView() as view:
        return view.options()


def change_options(action, value=None):
    """Apply one explicit choice, returning the state read back from Explorer."""
    if action == 'size' and value not in ICON_SIZES:
        raise ValueError('未知图标大小')
    if action == 'sort' and value not in SORT_PROPERTIES:
        raise ValueError('未知排序方式')
    if action not in ('size', 'sort', 'toggle_auto'):
        raise ValueError('未知桌面操作')
    with IconView() as view:
        if action == 'size':
            view.set_size(ICON_SIZES[value])
        elif action == 'sort':
            name, direction = SORT_PROPERTIES[value]
            desired = [(bytes(property_key(name)), direction)]
            view.set_sort_columns(desired)
        else:
            # Read immediately before toggling; external desktop menu changes are respected.
            desired = not view.options()['auto_arrange']
            view.set_auto_arrange(desired)
        state = view.options()
        if ((action == 'size' and state['size'] != ICON_SIZES[value])
            or (action == 'sort' and state['sort_columns'] != desired)
            or (action == 'toggle_auto' and state['auto_arrange'] != desired)):
            raise OSError('Windows 未应用所选设置，请稍后重试')
        return state


def restore_layout(layout):
    with IconView() as view:
        current = view.snapshot()
        if any(current[key] != layout[key] for key in ('geometry', 'spacing', 'dpi')):
            return {'moved': 0, 'missing': 0, 'paused': '显示器、分辨率或图标大小与方案不符'}
        if current['auto_arrange']:
            return {'moved': 0, 'missing': 0, 'paused': '请关闭桌面的“自动排列图标”'}
        wanted = {item['key']: item for item in layout['items']}
        present = {item['key']: item for item in current['items']}
        moves = [wanted[key] for key, item in present.items() if key in wanted
                 and (item['x'], item['y']) != (wanted[key]['x'], wanted[key]['y'])]
        if moves:
            view.position(moves)
        return {'moved': len(moves), 'missing': len(wanted.keys() - present.keys()), 'paused': ''}


class LayoutStore:
    def __init__(self, path=None):
        self.path = Path(path) if path else Path(os.environ['LOCALAPPDATA']) / 'Win10InterfaceSettings' / 'IconLayouts.json'
        self.layouts = []
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding='utf-8'))
                if data.get('version') != 1 or not isinstance(data.get('layouts'), list):
                    raise ValueError('未知方案文件格式')
                self.layouts = data['layouts']
                identities = set()
                for layout in self.layouts:
                    if layout['id'] in identities or not isinstance(layout['name'], str) or not layout['name'].strip():
                        raise ValueError('无效方案')
                    identities.add(layout['id'])
                    if not isinstance(layout['geometry'], list) or len(layout['spacing']) != 2 or type(layout['dpi']) is not int:
                        raise ValueError('无效显示配置')
                    if not isinstance(layout['created'], str) or not 1 <= len(layout['items']) <= 10000:
                        raise ValueError('无效图标数据')
                    keys = set()
                    for item in layout['items']:
                        if (not isinstance(item['key'], str) or not item['key'] or item['key'] in keys
                            or not isinstance(item['label'], str)
                            or any(type(item[k]) is not int or not -(2**31) <= item[k] < 2**31 for k in ('x', 'y'))):
                            raise ValueError('无效图标坐标')
                        keys.add(item['key'])
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                raise OSError('图标方案文件损坏，已保留原文件，请先备份修复后重启工具') from exc

    def _save(self, layouts):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + '.' + uuid.uuid4().hex + '.tmp')
        try:
            with temporary.open('w', encoding='utf-8') as stream:
                json.dump({'version': 1, 'layouts': layouts}, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            self.layouts = layouts
        finally:
            temporary.unlink(missing_ok=True)

    def add(self, snapshot):
        stamp = datetime.now()
        width = max(row[3] for row in snapshot['geometry']) - min(row[1] for row in snapshot['geometry'])
        height = max(row[4] for row in snapshot['geometry']) - min(row[2] for row in snapshot['geometry'])
        base = f'图标布局 {width}×{height} · {stamp:%m-%d %H:%M:%S}'
        name = base
        number = 2
        while any(item['name'] == name for item in self.layouts):
            name = f'{base} ({number})'
            number += 1
        layout = dict(copy.deepcopy(snapshot), id=uuid.uuid4().hex, name=name,
                      created=stamp.strftime('%Y-%m-%d %H:%M:%S'))
        self._save(self.layouts + [layout])
        return layout

    def get(self, identity):
        return next(item for item in self.layouts if item['id'] == identity)

    def rename(self, identity, name):
        name = name.strip()
        if not name or len(name) > 80:
            raise ValueError('名称须为 1–80 个字符')
        if any(item['id'] != identity and item['name'].casefold() == name.casefold() for item in self.layouts):
            raise ValueError('已有同名方案，请使用其他名称')
        updated = copy.deepcopy(self.layouts)
        next(item for item in updated if item['id'] == identity)['name'] = name
        self._save(updated)

    def delete(self, identity):
        self._save([item for item in self.layouts if item['id'] != identity])

