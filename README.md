# Win10-Desktop-Tool-Free

**win10方便桌面设置工具免费版** — 一个把显示器分辨率、桌面壁纸、桌面图标与深浅色模式集中在一处的 Windows 10 桌面工具。

当前版本：**2026.11.27**（程序内「帮助 | 更新」页可查看）。

## 功能

- **分辨率**：保留 1K、4K 两个预设，另有两个自定义宽高入口；只应用显示器支持的模式，自定义值在当前运行期间保留。
- **颜色模式**：深色／浅色按钮同时修改当前用户系统与应用偏好，每两秒自动重新读取实际状态。
- **多显示器**：自动检测连接的显示器，可在下拉菜单中选择目标屏幕；预设切换只作用于选中的显示器。
- **桌面壁纸**：从资源管理器拖入图片或点击「选择图片」；按目标屏幕分辨率等比缩小、不放大、居中不裁剪；通过 Windows `IDesktopWallpaper` 单屏接口设置。动画图取首帧，自动纠正照片方向。
- **主色与留白**：读取当前壁纸并提取最多八种主色，点击主色或「自定义背景色…」设置所选屏幕的壁纸留白色；颜色合成进该屏壁纸，不改动 Windows 全局背景色。
- **壁纸备份**：替换前备份当前壁纸到 Windows「图片」目录下的「壁纸备份」文件夹，保留原格式与原文件名；同名不同内容自动加序号，不覆盖。导入时保留原始图片及文件名到 `Originals` 缓存，来源文件失效后仍可备份。
- **桌面图标布局**：保存/恢复/重命名/删除整套桌面图标方案，支持大/中/小图标、按名称/类型/时间排序、自动排列开关。方案存于 `%LOCALAPPDATA%/Win10InterfaceSettings/IconLayouts.json`，原子写入。
- **快捷方式与扩展名**：显示/隐藏快捷方式小箭头（写入前备份原值，必要时弹管理员确认），以及显示/隐藏已知文件类型的扩展名。
- **帮助与更新**：作者图文、使用说明视频与主页入口。

## 下载与运行

- **免安装版（推荐）**：直接双击 `dist/win10方便桌面设置工具免费版.exe`（单文件，约 20 MiB，无需安装 Python，可复制到任意 Windows 10 电脑）。
- **源码运行**：
  ```bat
  pip install -r requirements.txt
  python res_switcher.py
  ```
  需要 Python 3.8+，安装时勾选 *Add Python to PATH*。

> 单文件程序运行时会把运行库解压到临时目录，需要一定的临时磁盘空间。

## 重新打包

修改源码后可用 PyInstaller 重建单文件 EXE（无控制台窗口、自动包含图标资源）：

```bat
pip install pyinstaller pillow
pyinstaller --clean --noconfirm build.spec
```

产物位于 `dist/`；EXE 名称取自 `res_switcher.py` 中的 `APP_VERSION`。发布时请更新日期版本号，不要使用运行当天日期作为版本号。

## 实现原理

- 分辨率：ctypes 调用 Win32 `EnumDisplayDevicesW` / `EnumDisplaySettingsW` / `ChangeDisplaySettingsExW`；切换前用 `CDS_TEST` 预检，不支持的模式不会真正下发；切换后写入注册表（`CDS_UPDATEREGISTRY | CDS_GLOBAL`），重启后保持。
- 深浅色：读写当前用户 Personalize 注册表的 `SystemUsesLightTheme` / `AppsUseLightTheme`，并广播 `WM_SETTINGCHANGE`；无需管理员权限。
- 壁纸：`IDesktopWallpaper` 单屏接口；适配副本保存在 `%LOCALAPPDATA%/Win10InterfaceSettings/Wallpapers`。
- 图标：Shell `IFolderView2` 接口；扩展名使用 `SHGetSetSettings`，图标刷新使用 `SHChangeNotify`。

## 项目文件

| 文件 | 用途 |
| --- | --- |
| `res_switcher.py` | 主程序与界面 |
| `wallpaper_tools.py` | 壁纸适配、主色提取与备份 |
| `desktop_icons.py` | 桌面图标布局与查看/排序 |
| `shell_visibility.py` | 角标与扩展名开关 |
| `desktop_wallpaper.py` | 壁纸相关辅助 |
| `build.spec` | PyInstaller 单文件打包配置 |
| `requirements.txt` | 运行依赖（Pillow） |
| `dist/win10方便桌面设置工具免费版.exe` | 免安装可执行程序 |
| `A_colorful_pinwheel_windmill_t_2026-08-18T03-32-02.png` | 图标资源 |

## 使用限制

- 本工具没有定时自动回退功能；请仅选择显示器支持的模式。
- 壁纸与留白颜色按单屏设置；Windows 跨屏、复制显示及幻灯片模式无法保证单屏隔离，工具会提示先退出相应模式。
- 屏幕断开后需重新选择目标显示器，不会把操作自动切换到另一屏。
- 从资源管理器拖放时请正常启动本工具；管理员权限运行可能阻止普通资源管理器拖放。
- 隐藏快捷方式角标后可能需重新登录 Windows 才生效；本工具不会强制结束 Explorer 或清理图标缓存。
- 壁纸备份文件不会自动清理。

## 版本记录

### 2026.11.27

新增「帮助 | 更新」分页，包含作者图文、使用说明视频与 B 站主页入口；移除顶部「刷新」「关于」按钮；每两秒检查显示器连接、分辨率与深浅色状态，变化时更新并保留当前选中的显示器；壁纸主色扩展为八种，分两排显示。

## 作者与帮助

- B 站主页：https://space.bilibili.com/12882636
- 使用说明视频：https://www.bilibili.com/video/BV1HJW36aEcp/

## 许可证

[MIT](LICENSE) © 2026 tigerlb
