"""Explorer file-extension preference and reversible shortcut overlay settings."""
import base64
import ctypes
import ctypes.wintypes as wt
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import uuid
import winreg
from PIL import Image

ARROW_KEY = r'SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\Shell Icons'
REG_VIEW = winreg.KEY_WOW64_64KEY


class ShellState(ctypes.Structure):
    _fields_ = [('flags', wt.DWORD), ('unused1', wt.DWORD), ('unused2', wt.UINT),
                ('sort', wt.LONG), ('direction', ctypes.c_int), ('version', wt.UINT),
                ('unused3', wt.UINT), ('flags2', wt.DWORD)]


def extension_setting(show=None):
    api = ctypes.WinDLL('shell32')
    api.SHGetSetSettings.argtypes = [ctypes.POINTER(ShellState), wt.DWORD, wt.BOOL]
    api.SHGetSetSettings.restype = None
    state = ShellState()
    if show is not None:
        state.flags = 2 if show else 0
        api.SHGetSetSettings(ctypes.byref(state), 2, True)
    api.SHGetSetSettings(ctypes.byref(state), 2, False)
    result = bool(state.flags & 2)
    if show is not None and result != show:
        raise OSError('Windows 未应用文件扩展名设置')
    return result


def notify_shell():
    shell = ctypes.WinDLL('shell32')
    shell.SHChangeNotify.argtypes = [ctypes.c_long, wt.UINT, ctypes.c_void_p, ctypes.c_void_p]
    shell.SHChangeNotify.restype = None
    shell.SHChangeNotify(0x08000000, 0x3000, None, None)
    user = ctypes.WinDLL('user32')
    user.SendMessageTimeoutW.argtypes = [wt.HWND, wt.UINT, ctypes.c_size_t, wt.LPCWSTR,
                                       wt.UINT, wt.UINT, ctypes.POINTER(ctypes.c_size_t)]
    user.SendMessageTimeoutW.restype = ctypes.c_ssize_t
    result = ctypes.c_size_t()
    user.SendMessageTimeoutW(0xffff, 0x001A, 0, 'ShellState', 2, 2000, ctypes.byref(result))


def read_override(root):
    try:
        with winreg.OpenKey(root, ARROW_KEY, 0, winreg.KEY_READ | REG_VIEW) as key:
            return winreg.QueryValueEx(key, '29')
    except FileNotFoundError:
        return None


def write_override(root, value):
    if value is None:
        try:
            with winreg.OpenKey(root, ARROW_KEY, 0, winreg.KEY_SET_VALUE | REG_VIEW) as key:
                winreg.DeleteValue(key, '29')
        except FileNotFoundError:
            pass
    else:
        with winreg.CreateKeyEx(root, ARROW_KEY, 0, winreg.KEY_SET_VALUE | REG_VIEW) as key:
            winreg.SetValueEx(key, '29', 0, value[1], value[0])


def arrow_setting():
    value = read_override(winreg.HKEY_CURRENT_USER)
    if value is None:
        value = read_override(winreg.HKEY_LOCAL_MACHINE)
    if value is None:
        return True
    if value[1] not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
        return None
    location = os.path.expandvars(value[0]).strip()
    path, separator, index = location.rpartition(',')
    if separator and index.strip().lstrip('-').isdigit():
        location = path
    location = location.strip().strip('"')
    try:
        with Image.open(location) as icon:
            # Inspect every embedded size rather than trusting an arbitrary filename.
            if icon.format != 'ICO':
                return None
            hidden = all(icon.ico.getimage(size).convert('RGBA').getchannel('A').getextrema()[1] <= 8
                         for size in icon.ico.sizes())
            return not hidden
    except (OSError, ValueError):
        # External DLL overrides cannot reliably be classified by filename.
        return None


def read_visibility():
    return {'extensions': extension_setting(), 'arrows': arrow_setting()}


def transparent_icon():
    """Monochrome XOR=0 / AND=1 is transparent without relying on alpha blending."""
    sizes = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
    offset = 6 + 16 * len(sizes)
    directory, images = [], []
    for size in sizes:
        stride = ((size + 31) // 32) * 4
        plane = stride * size
        dib = struct.pack('<IiiHHIIiiII', 40, size, size * 2, 1, 1, 0, plane * 2, 0, 0, 2, 0)
        dib += b'\0\0\0\0\xff\xff\xff\0' + b'\0' * plane + b'\xff' * plane
        directory.append(struct.pack('<BBBBHHII', size % 256, size % 256, 2, 0, 1, 1, len(dib), offset))
        images.append(dib)
        offset += len(dib)
    return struct.pack('<HHH', 0, 1, len(sizes)) + b''.join(directory) + b''.join(images)


def system_folder():
    api = ctypes.WinDLL('kernel32')
    api.GetWindowsDirectoryW.argtypes = [wt.LPWSTR, wt.UINT]
    api.GetWindowsDirectoryW.restype = wt.UINT
    buffer = ctypes.create_unicode_buffer(32768)
    if not api.GetWindowsDirectoryW(buffer, len(buffer)):
        raise OSError('无法定位 Windows 目录')
    return Path(buffer.value) / 'Win10DesktopSettings'


def backup_value(folder, scope, value):
    folder.mkdir(parents=True, exist_ok=True)
    data = None if value is None else {'type': value[1], 'data': value[0]}
    if data and isinstance(data['data'], bytes):
        data['data'] = base64.b64encode(data['data']).decode('ascii')
        data['encoding'] = 'base64'
    target = folder / ('arrow-before-' + scope + '-' + uuid.uuid4().hex + '.json')
    target.write_text(json.dumps({'key': ARROW_KEY, 'value': '29', 'previous': data},
                                 ensure_ascii=False, indent=2), encoding='utf-8')


def install_blank(folder):
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / 'shortcut-transparent.ico'
    content = transparent_icon()
    if not target.exists() or target.read_bytes() != content:
        temporary = folder / ('icon-' + uuid.uuid4().hex + '.tmp')
        try:
            temporary.write_bytes(content)
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
    api = ctypes.WinDLL('user32')
    api.LoadImageW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT, ctypes.c_int, ctypes.c_int, wt.UINT]
    api.LoadImageW.restype = wt.HANDLE
    api.DestroyIcon.argtypes = [wt.HANDLE]
    handle = api.LoadImageW(None, str(target), 1, 32, 32, 0x10)
    if not handle:
        raise OSError('透明角标文件验证失败，未修改角标设置')
    api.DestroyIcon(handle)
    return target


def set_machine_arrows(show):
    if type(show) is not bool:
        raise ValueError('无效角标设置')
    folder = system_folder()
    previous = read_override(winreg.HKEY_LOCAL_MACHINE)
    backup_value(folder, 'machine', previous)
    desired = None if show else (str(install_blank(folder)) + ',0', winreg.REG_SZ)
    try:
        write_override(winreg.HKEY_LOCAL_MACHINE, desired)
        if read_override(winreg.HKEY_LOCAL_MACHINE) != desired:
            raise OSError('角标设置未写入')
    except OSError:
        write_override(winreg.HKEY_LOCAL_MACHINE, previous)
        raise


class ShellExecuteInfo(ctypes.Structure):
    _fields_ = [('cbSize', wt.DWORD), ('fMask', wt.ULONG), ('hwnd', wt.HWND),
                ('lpVerb', wt.LPCWSTR), ('lpFile', wt.LPCWSTR), ('lpParameters', wt.LPCWSTR),
                ('lpDirectory', wt.LPCWSTR), ('nShow', ctypes.c_int), ('hInstApp', wt.HINSTANCE),
                ('lpIDList', ctypes.c_void_p), ('lpClass', wt.LPCWSTR), ('hkeyClass', wt.HKEY),
                ('dwHotKey', wt.DWORD), ('hIcon', wt.HANDLE), ('hProcess', wt.HANDLE)]


def elevated_arrow_change(show):
    shell = ctypes.WinDLL('shell32', use_last_error=True)
    if shell.IsUserAnAdmin():
        set_machine_arrows(show)
        return
    args = ['--set-shortcut-arrow', 'show' if show else 'hide']
    if not getattr(sys, 'frozen', False):
        args.insert(0, str(Path(__file__).with_name('res_switcher.py')))
    info = ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x40 | 0x100  # NOCLOSEPROCESS | NOASYNC
    info.lpVerb, info.lpFile = 'runas', sys.executable
    info.lpParameters = subprocess.list2cmdline(args)
    info.nShow = 0
    shell.ShellExecuteExW.argtypes = [ctypes.POINTER(ShellExecuteInfo)]
    shell.ShellExecuteExW.restype = wt.BOOL
    if not shell.ShellExecuteExW(ctypes.byref(info)):
        if ctypes.get_last_error() == 1223:
            raise OSError('已取消管理员确认，角标设置未更改')
        raise ctypes.WinError(ctypes.get_last_error())
    kernel = ctypes.WinDLL('kernel32')
    kernel.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
    kernel.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
    kernel.CloseHandle.argtypes = [wt.HANDLE]
    try:
        kernel.WaitForSingleObject(info.hProcess, 0xffffffff)
        code = wt.DWORD()
        if not kernel.GetExitCodeProcess(info.hProcess, ctypes.byref(code)) or code.value:
            raise OSError('角标设置未完成，请查看 Windows 提示后重试')
    finally:
        kernel.CloseHandle(info.hProcess)


def toggle_arrows():
    # Unknown third-party overrides are reset to the standard visible arrow first.
    show = arrow_setting() is not True
    previous_user = read_override(winreg.HKEY_CURRENT_USER)
    if previous_user is not None:
        backup_value(Path(os.environ['LOCALAPPDATA']) / 'Win10InterfaceSettings', 'user', previous_user)
    # Do this in the originating account, even if UAC used another administrator.
    write_override(winreg.HKEY_CURRENT_USER, None)
    try:
        elevated_arrow_change(show)
    except OSError:
        write_override(winreg.HKEY_CURRENT_USER, previous_user)
        raise
    notify_shell()
    state = arrow_setting()
    if state != show:
        raise OSError('无法确认角标设置，请重新打开本页检查')
    return state


def toggle_extensions():
    state = extension_setting(not extension_setting())
    notify_shell()
    return state


def helper_main(args):
    if args not in (['--set-shortcut-arrow', 'show'], ['--set-shortcut-arrow', 'hide']):
        return None
    try:
        set_machine_arrows(args[1] == 'show')
        return 0
    except Exception as exc:
        ctypes.windll.user32.MessageBoxW(None, str(exc), '快捷方式角标设置失败', 0x10)
        return 1
