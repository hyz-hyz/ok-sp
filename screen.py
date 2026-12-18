"""Capture Silver Palace with the ok-script backends installed by PyAppify."""
import ctypes as c
import threading
import time,logging
from types import SimpleNamespace

u = c.windll.user32
u.SetProcessDpiAwarenessContext(c.c_void_p(-4))
import cv2
import numpy as np
import win32gui as w
import win32process
import win32api, win32con, win32security
import psutil
from ok.device.capture_methods.windows_graphics import WindowsGraphicsCaptureMethod
from ok.device.capture_methods.windows_graphics_hdr import WindowsGraphicsCaptureHDRMethod
from ok.device.capture_methods import bitblt

class CaptureUnavailable(RuntimeError):
    """All capture methods failed on this request."""


class StaleFrame(RuntimeError):
    """No safe new frame. Keep the session open, withhold actions."""

class WindowGDI:
    """Only render the requested HWND into our bitmap. Never read desktop pixels."""
    def __init__(self,window):
        self.window=window
        self.ctx=bitblt.BitBltCaptureMethod(window)
        self.validated=False

    def frame(self):
        import win32ui
        ctx=self.ctx
        h=self.window.hwnd
        width,height=self.window.width,self.window.height
        if not ctx.window_dc:
            ctx.last_hwnd=h
            ctx.window_dc=w.GetWindowDC(h)
            ctx.dc_object=win32ui.CreateDCFromHandle(ctx.window_dc)
            ctx.compatible_dc=ctx.dc_object.CreateCompatibleDC()
            ctx.bitmap=win32ui.CreateBitmap()
            ctx.bitmap.CreateCompatibleBitmap(ctx.dc_object,width,height)
            ctx.compatible_dc.SelectObject(ctx.bitmap)
        if not u.PrintWindow(h,ctx.compatible_dc.GetSafeHdc(),3):
            return None
        return np.frombuffer(ctx.bitmap.GetBitmapBits(True),dtype=np.uint8).reshape(height,width,4)

    def get_frame_for_probe(self,timeout):
        first=self.frame()
        if first is None or self.validated:return first
        for _ in range(3):
            time.sleep(.085)
            new=self.frame()
            if new is not None and np.any(first[::16,::16,:3]!=new[::16,::16,:3]):
                self.validated=True
                return new
        return None

    def close(self):
        self.ctx.close()

def is_game(h):
    try:
        if (not w.IsWindowVisible(h) or w.IsIconic(h) or w.GetClassName(h) != "UnrealWindow"
                or w.GetWindowText(h).strip() != "SilverPalace"):
            return False
        pid = win32process.GetWindowThreadProcessId(h)[1]
        return psutil.Process(pid).name().lower() == "silverpalaceclient-win64-shipping.exe"
    except (psutil.Error, w.error):
        return False

def locate():
    hits = []
    w.EnumWindows(lambda h, _: hits.append(h) if is_game(h) else None, None)
    return hits[0] if len(hits) == 1 else 0

def elevated(pid):
    proc=win32api.OpenProcess(0x1000,False,pid)
    try:
        token=win32security.OpenProcessToken(proc,win32con.TOKEN_QUERY)
        try:
            return bool(win32security.GetTokenInformation(token,win32security.TokenElevation))
        finally:
            token.Close()
    finally:
        proc.Close()

def read_only(h):
    try:
        return bool(h and not elevated(win32api.GetCurrentProcessId()) and
                    elevated(win32process.GetWindowThreadProcessId(h)[1]))
    except Exception:
        return False

class Capture:
    preferred='WGC'
    backends=(('WGC',WindowsGraphicsCaptureMethod),('WGC HDR',WindowsGraphicsCaptureHDRMethod),
              ('窗口 RenderFull',WindowGDI))
    def __init__(self, validator=None):
        self.validator=validator
        self.cam = self.sig = None
        self.method=''
        self.prev=None
        self.changed=0
        self.retry_after=0

    def close(self):
        if self.cam:
            self.cam.close()
        self.cam = self.sig = self.prev = None
        self.method=''

    def grab(self, h):
        valid=self.validator or is_game
        if not valid(h):
            raise RuntimeError("未找到可见的白银之城窗口")
        _, _, width, height = w.GetClientRect(h)
        sig = h, width, height, win32process.GetWindowThreadProcessId(h)[1]
        preference=self.preferred if not self.validator else 'WGC'
        if (self.sig!=sig or getattr(self,'requested',None)!=preference
                or self.method!=preference and time.monotonic()>self.retry_after):
            self.close()
        self.requested=preference
        choices=sorted(self.backends,key=lambda pair:pair[0]!=preference)
        if self.cam:
            choices.sort(key=lambda pair:pair[0]!=self.method)
        for name,ctor in choices:
            try:
                if not self.cam:
                    self._open(h,width,height,sig,name,ctor)
                frame=self.cam.get_frame_for_probe(1.5)
                if frame is None or frame.shape[:2]!=(height,width):
                    raise ValueError("窗口未返回有效尺寸")
                if not valid(h) or win32process.GetWindowThreadProcessId(h)[1]!=sig[-1]:
                    self.close()
                    raise StaleFrame("窗口已改变")
                thumb=frame[::13,::13,:3]
                now=time.monotonic()
                if np.max(thumb)<3:
                    raise ValueError("黑帧")
                if self.prev is None or not np.array_equal(thumb,self.prev):
                    self.changed=now
                    self.prev=thumb.copy()
                elif now-self.changed>1.6:
                    if now-self.changed>6:
                        raise ValueError("连续静帧，重连")
                    raise StaleFrame("等待游戏画面变化")
                return np.ascontiguousarray(frame[:, :, :3])
            except StaleFrame:
                raise
            except Exception as exc:
                logging.warning("Capture %s: %s",name,exc)
                self.close()
        raise CaptureUnavailable("窗口画面不可用，等待游戏恢复")

    def _open(self,h,width,height,sig,name,ctor):
            window = SimpleNamespace(hwnd=h, width=width, height=height, exists=True,
                visible=True, capture_target_signature=sig, app_exit_event=threading.Event())
            self.cam = ctor(window)
            self.sig = sig
            self.method=name
            self.retry_after=time.monotonic()+45

if __name__ == "__main__":
    cam = Capture()
    try:
        h = locate()
        print(h)
        raw = cam.grab(h)
        print(raw.shape, raw.std())
        cv2.imwrite("runtime/probe.jpg", cv2.resize(raw, (1024,576)))
    finally:
        cam.close()
