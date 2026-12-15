"""Windows wallpaper, dominant colors and native file drops (no extra dependency)."""
import ctypes
import ctypes.wintypes as wt
import hashlib
import json
import os
import shutil
import uuid
from pathlib import Path
import winreg
from PIL import Image, ImageOps
from desktop_wallpaper import DesktopWallpaper

api = ctypes.WinDLL('user32', use_last_error=True)
api.SystemParametersInfoW.argtypes = [wt.UINT, wt.UINT, ctypes.c_void_p, wt.UINT]
api.SystemParametersInfoW.restype = wt.BOOL
api.GetSysColor.argtypes = [ctypes.c_int]
api.GetSysColor.restype = wt.DWORD
api.SetSysColors.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(wt.DWORD)]
api.SetSysColors.restype = wt.BOOL


def list_wallpaper_monitors():
    with DesktopWallpaper() as desktop:
        return desktop.monitors()


def current_wallpaper(monitor_id):
    with DesktopWallpaper() as desktop:
        return desktop.wallpaper(monitor_id)


def desktop_rgb():
    value = api.GetSysColor(1)
    return value & 255, value >> 8 & 255, value >> 16 & 255


def load_image(path, background=None):
    with Image.open(path) as original:
        original.seek(0)
        image = ImageOps.exif_transpose(original).convert('RGBA')
    # Transparent input is composited against the current desktop color.
    canvas = Image.new('RGBA', image.size, (background or desktop_rgb()) + (255,))
    return Image.alpha_composite(canvas, image).convert('RGB')


def fit_image(image, screen):
    if min(screen) <= 0:
        raise ValueError('无法获取主显示器分辨率')
    result = image.copy()
    result.thumbnail(screen, Image.Resampling.LANCZOS)
    return result


def dominant_colors(image):
    sample = image.convert('RGB')
    sample.thumbnail((256, 256), Image.Resampling.LANCZOS)
    indexed = sample.quantize(colors=8, method=Image.Quantize.MEDIANCUT,
                              dither=Image.Dither.NONE)
    palette = indexed.getpalette()
    colors = [tuple(palette[index * 3:index * 3 + 3])
              for count, index in sorted(indexed.getcolors(), reverse=True)]
    # Monochrome images have fewer than eight real colors: never invent new ones.
    return colors


def read_wallpaper(monitor_id):
    with DesktopWallpaper() as desktop:
        path = desktop.wallpaper(monitor_id)
        record = _wallpaper_record(path)
        background = tuple(record.get('background', desktop.background()))
    if not path:
        return '', [], None, background
    original = _original_for_wallpaper(path)
    image = load_image(original, background)
    colors = dominant_colors(image)
    preview = load_image(path, background)
    preview.thumbnail((460, 230), Image.Resampling.LANCZOS)
    return path, colors, preview, background


def _old_value(key, name):
    try:
        return winreg.QueryValueEx(key, name)
    except FileNotFoundError:
        return None


def _restore(key, name, old):
    if old is None:
        try:
            winreg.DeleteValue(key, name)
        except FileNotFoundError:
            pass
    else:
        winreg.SetValueEx(key, name, 0, old[1], old[0])


BACKUP_FOLDER_NOTE = """壁纸备份目录说明

此目录由“win10方便桌面设置工具”创建，位于 Windows 当前用户的“图片”目录下。
每次更换壁纸或调整壁纸留白色前，工具会先复制所选显示器的当前壁纸到此目录。
备份优先保留原始图片格式和原文件名，不重新压缩图片。
同名且内容相同的备份直接复用；同名但内容不同则增加序号，不覆盖已有备份。
通过新版工具导入的图片会保留原始副本，后续备份优先使用该副本。
若只有旧版或 Windows 缓存且无法找回原文件，则保留缓存现有格式与名称；无扩展名时按实际格式补全。
所选显示器没有图片壁纸时，没有可备份的图片；备份失败时不会替换壁纸。
需要恢复时，可把备份图片拖入工具，或通过 Windows 设置将其设为壁纸。
程序不会自动删除此目录中的备份，可自行整理不再需要的文件。
若删除此目录，下次备份或点击“打开备份目录”时会重建目录及本说明文件。

帮助视频_更新_哔哩哔哩_bilibili
https://www.bilibili.com/video/BV1HJW36aEcp/
"""


def pictures_directory():
    """Resolve redirected/OneDrive Pictures through Windows, never guess its path."""
    shell = ctypes.WinDLL('shell32')
    ole = ctypes.WinDLL('ole32')
    ole.CoInitializeEx.argtypes = [ctypes.c_void_p, wt.DWORD]
    ole.CoInitializeEx.restype = ctypes.c_long
    ole.CoUninitialize.argtypes = []
    ole.CoUninitialize.restype = None
    ole.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    ole.CoTaskMemFree.restype = None
    shell.SHGetKnownFolderPath.argtypes = [ctypes.c_void_p, wt.DWORD, wt.HANDLE,
                                          ctypes.POINTER(ctypes.c_void_p)]
    shell.SHGetKnownFolderPath.restype = ctypes.c_long
    initialized = ole.CoInitializeEx(None, 2)
    if initialized < 0 and initialized != -2147417850:  # RPC_E_CHANGED_MODE
        raise OSError(f'无法初始化图片目录查询：0x{initialized & 0xffffffff:08X}')
    pointer = ctypes.c_void_p()
    folder_id = (ctypes.c_ubyte * 16).from_buffer_copy(
        uuid.UUID('33E28130-4E1E-4676-835A-98395C3BC3BB').bytes_le)
    try:
        result = shell.SHGetKnownFolderPath(ctypes.byref(folder_id), 0, None,
                                            ctypes.byref(pointer))
        if result < 0 or not pointer.value:
            raise OSError(f'无法读取 Windows 图片目录：0x{result & 0xffffffff:08X}')
        return Path(ctypes.wstring_at(pointer))
    finally:
        if pointer.value:
            ole.CoTaskMemFree(pointer)
        if initialized >= 0:
            ole.CoUninitialize()


def ensure_backup_directory():
    directory = pictures_directory() / '壁纸备份'
    directory.mkdir(parents=True, exist_ok=True)
    note = directory / '文件夹说明.txt'
    try:
        stream = note.open('x', encoding='utf-8-sig', newline='\r\n')
    except FileExistsError:
        new_lines = ('备份优先保留原始图片格式和原文件名，不重新压缩图片。\n'
                     '同名且内容相同的备份直接复用；同名但内容不同则增加序号，不覆盖已有备份。\n'
                     '通过新版工具导入的图片会保留原始副本，后续备份优先使用该副本。\n'
                     '若只有旧版或 Windows 缓存且无法找回原文件，则保留缓存现有格式与名称；无扩展名时按实际格式补全。')
        previous_original_note = BACKUP_FOLDER_NOTE.replace(
            '每次更换壁纸或调整壁纸留白色前，工具会先复制所选显示器的当前壁纸到此目录。',
            '每次通过拖入图片或“选择图片”更换壁纸前，工具会先复制当前壁纸到此目录。').replace(
            '所选显示器没有图片壁纸时，没有可备份的图片；备份失败时不会替换壁纸。',
            '当前没有图片壁纸（纯色桌面）时，没有可备份的图片；备份失败时不会替换壁纸。')
        previous_note = previous_original_note.replace(new_lines,
            '备份保留图片文件原内容，以备份时间和独立编号命名，不覆盖已有备份。')
        if note.read_text(encoding='utf-8-sig', errors='replace') in (previous_note, previous_original_note):
            note.write_text(BACKUP_FOLDER_NOTE, encoding='utf-8-sig', newline='\r\n')
    else:
        try:
            with stream:
                stream.write(BACKUP_FOLDER_NOTE)
        except OSError:
            note.unlink(missing_ok=True)
            raise
    return directory


def _file_hash(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def _cache_directory():
    return Path(os.environ['LOCALAPPDATA']) / 'Win10InterfaceSettings' / 'Wallpapers'


def _copy_original(source, directory):
    """Keep original bytes and filename outside PyInstaller's temporary directory."""
    source = Path(source)
    digest = _file_hash(source)
    folder = directory / 'Originals' / digest
    folder.mkdir(parents=True, exist_ok=True)
    destination = folder / source.name
    try:
        output = destination.open('xb')
    except FileExistsError:
        if _file_hash(destination) != digest:
            raise OSError('已保存的原始图片损坏，未更换壁纸')
    else:
        try:
            with output, source.open('rb') as original:
                shutil.copyfileobj(original, output)
            if _file_hash(destination) != digest:
                raise OSError('导入过程中原始图片发生变化，请重试')
        except OSError:
            destination.unlink(missing_ok=True)
            raise
    return destination, digest


def _original_for_wallpaper(source):
    source = Path(source)
    directory = _cache_directory().resolve()
    if source.parent.resolve() == directory:
        try:
            record = json.loads(source.with_suffix('.source.json').read_text(encoding='utf-8'))
            original = (directory / record['original']).resolve()
            originals = directory / 'Originals'
            if originals not in original.parents:
                return source
            if original.is_file() and _file_hash(original) == record['sha256']:
                return original
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return source


def backup_current_wallpaper(monitor_id):
    directory = ensure_backup_directory()
    source = current_wallpaper(monitor_id)
    if not source:
        return None
    source = _original_for_wallpaper(source)
    # Windows' cached wallpaper may have no suffix: infer it without recompression.
    with Image.open(source) as image:
        suffix = {'JPEG': '.jpg', 'PNG': '.png', 'BMP': '.bmp', 'GIF': '.gif',
                  'TIFF': '.tif', 'WEBP': '.webp'}.get(image.format, '.img')
    filename = source.name if source.suffix else source.name + suffix
    source_hash = _file_hash(source)
    number = 1
    while True:
        name = Path(filename)
        candidate = filename if number == 1 else f'{name.stem} ({number}){name.suffix}'
        destination = directory / candidate
        try:
            output = destination.open('xb')
            break
        except FileExistsError:
            if destination.is_file() and _file_hash(destination) == source_hash:
                return str(destination)
            number += 1
    try:
        with output:
            with source.open('rb') as original:
                shutil.copyfileobj(original, output)
            output.flush()
            os.fsync(output.fileno())
        if _file_hash(destination) != source_hash:
            raise OSError('备份时原壁纸发生变化，请重试')
    except OSError:
        destination.unlink(missing_ok=True)
        raise
    return str(destination)


def _wallpaper_record(path):
    if not path:
        return {}
    source = Path(path)
    if source.parent.resolve() != _cache_directory().resolve():
        return {}
    try:
        record = json.loads(source.with_suffix('.source.json').read_text(encoding='utf-8'))
        return record if isinstance(record, dict) else {}
    except (OSError, ValueError):
        return {}


def set_wallpaper(path, monitor_id, background=None):
    # Each operation owns its COM object on its own worker thread.
    with DesktopWallpaper() as desktop:
        target = desktop.target(monitor_id)
        screen = target['size']
        existing = desktop.wallpaper(monitor_id)
        if background is None:
            background = tuple(_wallpaper_record(existing).get('background', desktop.background()))
        if len(background) != 3 or any(type(v) is not int or not 0 <= v <= 255 for v in background):
            raise ValueError('RGB 必须为三个 0–255 的整数')
        directory = _cache_directory()
        directory.mkdir(parents=True, exist_ok=True)
        record = {'background': background}
        if path:
            # Validate first, then preserve bytes and render that same preserved file.
            with Image.open(path) as check:
                check.verify()
            original, original_hash = _copy_original(path, directory)
            image = load_image(original, background)
            original_size = image.size
            fitted = fit_image(image, screen)
            colors = dominant_colors(image)
            size = fitted.size
            record.update(original=str(original.relative_to(directory)), sha256=original_hash)
        else:
            # A color-only desktop is also scoped to one screen by using a full-size image.
            fitted = None
            original_size = size = (0, 0)
            colors = [background]
        canvas = Image.new('RGB', screen, background)
        if fitted is not None:
            canvas.paste(fitted, ((screen[0]-size[0])//2, (screen[1]-size[1])//2))
        digest = hashlib.sha256(json.dumps(record, sort_keys=True).encode('utf-8')
                                + canvas.tobytes()).hexdigest()[:24]
        output = directory / (digest + '.bmp')
        if not output.exists():
            canvas.save(output, format='BMP')
        temporary = output.with_suffix('.' + uuid.uuid4().hex + '.tmp')
        try:
            temporary.write_text(json.dumps(record, ensure_ascii=False), encoding='utf-8')
            os.replace(temporary, output.with_suffix('.source.json'))
        finally:
            temporary.unlink(missing_ok=True)
        try:
            backup = backup_current_wallpaper(monitor_id)
        except OSError as exc:
            raise OSError(f'原壁纸备份失败，未更换壁纸：{exc}') from exc
        # Recheck connection/mode immediately before setting, never fall back to all monitors.
        latest = desktop.target(monitor_id)
        if latest['size'] != screen:
            raise OSError('显示器分辨率已变化，请重试')
        desktop.set(monitor_id, output)
        canvas.thumbnail((460, 230), Image.Resampling.LANCZOS)
        return str(output), colors, canvas, original_size, size, screen, backup, background


def set_desktop_color(rgb, monitor_id):
    with DesktopWallpaper() as desktop:
        path = desktop.wallpaper(monitor_id)
    source = _original_for_wallpaper(path) if path else None
    if path and _wallpaper_record(path).get('original') is None and _wallpaper_record(path):
        source = None  # Our existing color-only desktop.
    return set_wallpaper(source, monitor_id, rgb)



class FileDrop:
    """Keep the callback alive and restore Tk's window procedure before destruction."""
    def __init__(self, widget, events):
        widget.update_idletasks()
        self.hwnd = widget.winfo_id()
        self.events = events
        self.shell = ctypes.WinDLL('shell32', use_last_error=True)
        self.shell.DragAcceptFiles.argtypes = [wt.HWND, wt.BOOL]
        self.shell.DragAcceptFiles.restype = None
        self.shell.DragQueryFileW.argtypes = [wt.HANDLE, wt.UINT, wt.LPWSTR, wt.UINT]
        self.shell.DragQueryFileW.restype = wt.UINT
        self.shell.DragFinish.argtypes = [wt.HANDLE]
        self.shell.DragFinish.restype = None
        self.replace = getattr(api, 'SetWindowLongPtrW' if ctypes.sizeof(ctypes.c_void_p) == 8
                               else 'SetWindowLongW')
        self.replace.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_void_p]
        self.replace.restype = ctypes.c_void_p
        api.CallWindowProcW.argtypes = [ctypes.c_void_p, wt.HWND, wt.UINT,
                                       ctypes.c_size_t, ctypes.c_ssize_t]
        api.CallWindowProcW.restype = ctypes.c_ssize_t
        callback_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, wt.UINT,
                                          ctypes.c_size_t, ctypes.c_ssize_t)
        self.callback = callback_type(self._receive)
        ctypes.set_last_error(0)
        self.previous = self.replace(self.hwnd, -4, ctypes.cast(self.callback, ctypes.c_void_p))
        if not self.previous:
            raise ctypes.WinError(ctypes.get_last_error())
        self.shell.DragAcceptFiles(self.hwnd, True)

    def _receive(self, hwnd, message, wparam, lparam):
        if message == 0x233:
            try:
                count = self.shell.DragQueryFileW(wparam, 0xffffffff, None, 0)
                if count != 1:
                    self.events.put(('drop_error', '请每次只拖入一张图片'))
                else:
                    length = self.shell.DragQueryFileW(wparam, 0, None, 0)
                    buf = ctypes.create_unicode_buffer(length + 1)
                    self.shell.DragQueryFileW(wparam, 0, buf, len(buf))
                    self.events.put(('drop', buf.value))
            except Exception as exc:
                self.events.put(('drop_error', str(exc)))
            finally:
                self.shell.DragFinish(wparam)
            return 0
        return api.CallWindowProcW(self.previous, hwnd, message, wparam, lparam)

    def close(self):
        if self.previous:
            self.shell.DragAcceptFiles(self.hwnd, False)
            self.replace(self.hwnd, -4, self.previous)
            self.previous = None
