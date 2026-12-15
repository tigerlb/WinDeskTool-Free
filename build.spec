# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 单文件打包；文件名中的版本与源码的发布日期一致。
import ast
from pathlib import Path

source = ast.parse((Path(SPECPATH) / "res_switcher.py").read_text(encoding="utf-8"))
version = next(ast.literal_eval(node.value) for node in source.body
               if isinstance(node, ast.Assign)
               and any(isinstance(t, ast.Name) and t.id == "APP_VERSION" for t in node.targets))


a = Analysis(
    ['res_switcher.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('A_colorful_pinwheel_windmill_t_2026-08-18T03-32-02.png', '.'),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Pillow 的可选 NumPy 支持未被本工具使用，避免打包整套科学计算库。
    excludes=['numpy'],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="win10方便桌面设置工具免费版",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,          # 无控制台窗口
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

