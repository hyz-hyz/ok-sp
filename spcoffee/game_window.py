"""查找并切换到 SilverPalace 游戏窗口。

实际启动器会启动多个 ``SilverPalaceClient*`` 进程；真正承载画面的是其中
拥有可见顶层窗口的那个。这里按进程名前缀筛选进程，再优先选择有标题、
面积较大的可见顶层窗口，避免把没有窗口的辅助进程误当成游戏。
"""

from __future__ import annotations

import ctypes
import logging
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass

log = logging.getLogger("coffee_bot.window")


class GameWindowError(RuntimeError):
    """找不到游戏窗口或切换前台失败。"""


@dataclass(frozen=True)
class GameWindowInfo:
    hwnd: int
    pid: int
    process_name: str
    title: str
    width: int
    height: int


_IS_WINDOWS = sys.platform == "win32"

if _IS_WINDOWS:
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    _ENUM_WINDOWS_PROC = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HWND, wintypes.LPARAM
    )

    _user32.EnumWindows.argtypes = [_ENUM_WINDOWS_PROC, wintypes.LPARAM]
    _user32.EnumWindows.restype = wintypes.BOOL
    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.IsWindow.restype = wintypes.BOOL
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsWindowVisible.restype = wintypes.BOOL
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.IsIconic.restype = wintypes.BOOL
    _user32.GetForegroundWindow.argtypes = []
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.SetForegroundWindow.restype = wintypes.BOOL
    _user32.BringWindowToTop.argtypes = [wintypes.HWND]
    _user32.BringWindowToTop.restype = wintypes.BOOL
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.ShowWindow.restype = wintypes.BOOL
    _user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextLengthW.restype = ctypes.c_int
    _user32.GetWindowTextW.argtypes = [
        wintypes.HWND,
        wintypes.LPWSTR,
        ctypes.c_int,
    ]
    _user32.GetWindowTextW.restype = ctypes.c_int
    _user32.GetWindowRect.argtypes = [
        wintypes.HWND,
        ctypes.POINTER(wintypes.RECT),
    ]
    _user32.GetWindowRect.restype = wintypes.BOOL
    _user32.AttachThreadInput.argtypes = [
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.BOOL,
    ]
    _user32.AttachThreadInput.restype = wintypes.BOOL
    _user32.SetFocus.argtypes = [wintypes.HWND]
    _user32.SetFocus.restype = wintypes.HWND
    _kernel32.GetCurrentThreadId.argtypes = []
    _kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    _kernel32.OpenProcess.argtypes = [
        wintypes.DWORD,
        wintypes.BOOL,
        wintypes.DWORD,
    ]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _kernel32.GetCurrentProcessId.argtypes = []
    _kernel32.GetCurrentProcessId.restype = wintypes.DWORD
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p
    _advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    _advapi32.OpenProcessToken.restype = wintypes.BOOL
    _advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _advapi32.GetTokenInformation.restype = wintypes.BOOL
    _advapi32.ConvertSidToStringSidW.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.LPWSTR),
    ]
    _advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL


class _SID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("Sid", ctypes.c_void_p),
        ("Attributes", wintypes.DWORD),
    ]


class _TOKEN_MANDATORY_LABEL(ctypes.Structure):
    _fields_ = [("Label", _SID_AND_ATTRIBUTES)]


_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_TOKEN_QUERY = 0x0008
_TOKEN_INTEGRITY_LEVEL = 25


def _require_windows() -> None:
    if not _IS_WINDOWS:
        raise GameWindowError("自动切换游戏窗口仅支持 Windows。")


def _process_integrity_rid(pid: int) -> int | None:
    """返回进程完整性级别的最后一个 SID 分量（Medium=0x2000 等）。"""

    if not _IS_WINDOWS:
        return None
    process = _kernel32.OpenProcess(
        _PROCESS_QUERY_LIMITED_INFORMATION, False, pid
    )
    if not process:
        return None
    token = wintypes.HANDLE()
    try:
        if not _advapi32.OpenProcessToken(
            process, _TOKEN_QUERY, ctypes.byref(token)
        ):
            return None
        try:
            size = wintypes.DWORD()
            _advapi32.GetTokenInformation(
                token,
                _TOKEN_INTEGRITY_LEVEL,
                None,
                0,
                ctypes.byref(size),
            )
            if not size.value:
                return None
            buffer = ctypes.create_string_buffer(size.value)
            if not _advapi32.GetTokenInformation(
                token,
                _TOKEN_INTEGRITY_LEVEL,
                buffer,
                size,
                ctypes.byref(size),
            ):
                return None
            label = ctypes.cast(
                buffer, ctypes.POINTER(_TOKEN_MANDATORY_LABEL)
            ).contents
            sid_string = wintypes.LPWSTR()
            if not _advapi32.ConvertSidToStringSidW(
                label.Label.Sid, ctypes.byref(sid_string)
            ):
                return None
            try:
                return int(sid_string.value.rsplit("-", 1)[-1])
            finally:
                _kernel32.LocalFree(
                    ctypes.cast(sid_string, ctypes.c_void_p)
                )
        finally:
            _kernel32.CloseHandle(token)
    finally:
        _kernel32.CloseHandle(process)


def _integrity_name(rid: int | None) -> str:
    return {
        0x1000: "Low",
        0x2000: "Medium",
        0x3000: "High",
        0x4000: "System",
    }.get(rid, "Unknown" if rid is None else hex(rid))


def ensure_input_permitted(window: GameWindowInfo) -> None:
    """确认当前进程的完整性级别足以向游戏发送合成键鼠输入。"""

    _require_windows()
    game_level = _process_integrity_rid(window.pid)
    self_level = _process_integrity_rid(int(_kernel32.GetCurrentProcessId()))
    if game_level is None or self_level is None:
        log.warning(
            "无法读取完整性级别，无法确认 UIPI 是否拦截合成输入："
            "game=%s self=%s",
            _integrity_name(game_level),
            _integrity_name(self_level),
        )
        return
    if game_level > self_level:
        raise GameWindowError(
            f"游戏进程权限高于当前脚本（游戏 {_integrity_name(game_level)}，"
            f"脚本 {_integrity_name(self_level)}）。Windows 会拦截合成键鼠输入；"
            "请双击 run.bat（会自动请求管理员权限），"
            "或在管理员终端中运行 main.py。"
        )


def _matching_processes(prefix: str) -> dict[int, str]:
    """按可执行文件名前缀查找进程，返回 pid → 进程名。"""

    normalized = prefix.strip().lower()
    if normalized.endswith(".exe"):
        normalized = normalized[:-4]
    if not normalized:
        raise GameWindowError("window.process_name_prefix 不能为空。")

    try:
        import psutil
    except ImportError as exc:
        raise GameWindowError(
            "缺少 psutil。请执行：pip install psutil"
        ) from exc

    matches: dict[int, str] = {}
    for process in psutil.process_iter(["pid", "name"]):
        name = str(process.info.get("name") or "")
        if name.lower().startswith(normalized):
            matches[int(process.info["pid"])] = name
    return matches


def _visible_windows(processes: dict[int, str]) -> list[GameWindowInfo]:
    if not processes:
        return []

    windows: list[GameWindowInfo] = []

    def callback(hwnd: int, _lparam: int) -> bool:
        if not _user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        process_name = processes.get(pid.value)
        if process_name is None:
            return True
        title_length = _user32.GetWindowTextLengthW(hwnd)
        title_buffer = ctypes.create_unicode_buffer(title_length + 1)
        _user32.GetWindowTextW(hwnd, title_buffer, title_length + 1)
        rect = wintypes.RECT()
        if not _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return True
        width = int(rect.right - rect.left)
        height = int(rect.bottom - rect.top)
        if width <= 0 or height <= 0:
            return True
        windows.append(
            GameWindowInfo(
                hwnd=int(hwnd),
                pid=pid.value,
                process_name=process_name,
                title=title_buffer.value,
                width=width,
                height=height,
            )
        )
        return True

    try:
        _user32.EnumWindows(_ENUM_WINDOWS_PROC(callback), 0)
    except (ctypes.ArgumentError, OSError) as exc:
        raise GameWindowError(f"枚举游戏窗口失败：{exc}") from exc
    return windows


def find_game_window(
    process_name_prefix: str,
    timeout_seconds: float = 0.0,
    poll_interval_seconds: float = 0.25,
) -> GameWindowInfo:
    """查找拥有可见顶层窗口的匹配进程。"""

    _require_windows()
    if timeout_seconds < 0:
        raise ValueError("timeout_seconds 不能为负数。")
    deadline = time.monotonic() + timeout_seconds
    last_process_names: list[str] = []

    while True:
        processes = _matching_processes(process_name_prefix)
        last_process_names = sorted(set(processes.values()))
        candidates = _visible_windows(processes)
        if candidates:
            candidates.sort(
                key=lambda window: (
                    1 if window.title.strip() else 0,
                    window.width * window.height,
                ),
                reverse=True,
            )
            if len(candidates) > 1:
                log.debug(
                    "找到多个可见窗口，选用面积最大的一个：%s",
                    [
                        f"{window.process_name} pid={window.pid} "
                        f"{window.width}x{window.height} {window.title!r}"
                        for window in candidates
                    ],
                )
            return candidates[0]

        if time.monotonic() >= deadline:
            process_summary = "、".join(last_process_names) or "无"
            raise GameWindowError(
                f"没有找到带可见窗口的进程（前缀 {process_name_prefix!r}）。"
                f"当前匹配到的进程：{process_summary}。"
                "请先启动游戏，或检查 window.process_name_prefix。"
            )
        time.sleep(max(0.05, poll_interval_seconds))


def focus_game_window(window: GameWindowInfo) -> None:
    """把指定窗口切换到前台；只应由启动流程调用一次。"""

    _require_windows()
    hwnd = window.hwnd
    if not _user32.IsWindow(hwnd):
        raise GameWindowError("游戏窗口已经关闭，无法切换前台。")

    if _user32.IsIconic(hwnd):
        _user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    else:
        _user32.ShowWindow(hwnd, 5)  # SW_SHOW

    foreground = _user32.GetForegroundWindow()
    if foreground != hwnd:
        foreground_pid = wintypes.DWORD()
        foreground_thread = (
            _user32.GetWindowThreadProcessId(foreground, ctypes.byref(foreground_pid))
            if foreground
            else 0
        )
        target_pid = wintypes.DWORD()
        target_thread = _user32.GetWindowThreadProcessId(
            hwnd, ctypes.byref(target_pid)
        )
        current_thread = _kernel32.GetCurrentThreadId()
        attached: list[int] = []
        try:
            for thread_id in {foreground_thread, target_thread}:
                if thread_id and thread_id != current_thread:
                    if _user32.AttachThreadInput(current_thread, thread_id, True):
                        attached.append(thread_id)
            _user32.BringWindowToTop(hwnd)
            _user32.SetForegroundWindow(hwnd)
            _user32.SetFocus(hwnd)
        finally:
            for thread_id in attached:
                _user32.AttachThreadInput(current_thread, thread_id, False)
        time.sleep(0.15)

    if _user32.GetForegroundWindow() != hwnd:
        raise GameWindowError(
            f"无法把 {window.process_name}（PID {window.pid}）切到前台。"
            "请尝试以管理员身份运行终端；如果游戏也以管理员运行，两者权限需要一致。"
        )
