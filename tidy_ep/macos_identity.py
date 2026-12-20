"""macOS app identity: show "tidy-ep" in the menu bar and the vinyl icon in the Dock.

Why this is needed: tidy-ep.app (and "tidy-ep --gui") ends up running Homebrew's / python.org's
Python, which lives inside its own Python.app bundle. macOS takes the bold application menu name
next to the Apple logo and the Dock icon from the bundle of the running executable, so the user
sees "Python" and the Python rocket instead of tidy-ep.

Fix, using only the Python standard library (ctypes + the Objective-C runtime):
  1. before tk.Tk() is created, write CFBundleName / CFBundleDisplayName = "tidy-ep" into
     NSBundle.mainBundle's info dictionary (AppKit reads it while building the menu bar),
  2. after tk.Tk() exists, retitle the application menu and set the Dock icon from the PNG,
  3. the Tk window itself gets the class / base name "tidy-ep".

Apple Silicon safety: on arm64 a single untyped objc_msgSend called with the wrong number or kind
of arguments crashes (EXC_BAD_ACCESS). Every message here goes through its own ctypes.CFUNCTYPE
with the exact argument and return types of that selector.

Everything is wrapped in try/except and does nothing outside macOS, so it can never stop the
window from opening.
"""
from __future__ import annotations

import ctypes
import sys

APP_NAME = "tidy-ep"

_FOUNDATION = "/System/Library/Frameworks/Foundation.framework/Foundation"
_APPKIT = "/System/Library/Frameworks/AppKit.framework/AppKit"
_LIBOBJC = "/usr/lib/libobjc.dylib"

# keep loaded libraries / images alive
_refs = []


def is_macos() -> bool:
    return sys.platform == "darwin"


class _ObjC:
    """Tiny typed wrapper around the Objective-C runtime."""

    def __init__(self):
        self.foundation = ctypes.cdll.LoadLibrary(_FOUNDATION)
        self.appkit = ctypes.cdll.LoadLibrary(_APPKIT)
        self.objc = ctypes.cdll.LoadLibrary(_LIBOBJC)
        _refs.extend((self.foundation, self.appkit, self.objc))
        self.objc.objc_getClass.restype = ctypes.c_void_p
        self.objc.objc_getClass.argtypes = [ctypes.c_char_p]
        self.objc.sel_registerName.restype = ctypes.c_void_p
        self.objc.sel_registerName.argtypes = [ctypes.c_char_p]
        vp, cp, sz, lg = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_long
        send = ("objc_msgSend", self.objc)
        # one prototype per exact signature: (return, self, _cmd, args...)
        self.msg0 = ctypes.CFUNCTYPE(vp, vp, vp)(*send)                       # - (id)foo
        self.msg1 = ctypes.CFUNCTYPE(vp, vp, vp, vp)(*send)                   # - (id)foo:(id)a
        self.msg1_charp = ctypes.CFUNCTYPE(vp, vp, vp, cp)(*send)             # + (id)stringWithUTF8String:(const char *)
        self.msg1_long = ctypes.CFUNCTYPE(vp, vp, vp, lg)(*send)              # - (id)itemAtIndex:(NSInteger)
        self.msg2 = ctypes.CFUNCTYPE(vp, vp, vp, vp, vp)(*send)               # - (void)setObject:(id)a forKey:(id)b
        self.msg2_bytes = ctypes.CFUNCTYPE(vp, vp, vp, vp, sz)(*send)         # + (id)dataWithBytes:(const void *) length:(NSUInteger)
        self.msg1_bool_ret = ctypes.CFUNCTYPE(ctypes.c_bool, vp, vp, vp)(*send)  # - (BOOL)isKindOfClass:(Class)

    def cls(self, name: bytes):
        return self.objc.objc_getClass(name)

    def sel(self, name: bytes):
        return self.objc.sel_registerName(name)

    def nsstring(self, text: str):
        return self.msg1_charp(self.cls(b"NSString"), self.sel(b"stringWithUTF8String:"), text.encode("utf-8"))


def set_bundle_name(name: str = APP_NAME) -> bool:
    """Before Tk starts: make NSBundle.mainBundle report the given name as its bundle name."""
    if not is_macos():
        return False
    try:
        rt = _ObjC()
        bundle = rt.msg0(rt.cls(b"NSBundle"), rt.sel(b"mainBundle"))
        if not bundle:
            return False
        value = rt.nsstring(name)
        done = False
        mutable = rt.cls(b"NSMutableDictionary")
        for getter in (b"infoDictionary", b"localizedInfoDictionary"):
            info = rt.msg0(bundle, rt.sel(getter))
            if not info:
                continue
            # only mutate a dictionary that really is mutable (never risk an ObjC exception)
            if mutable and not rt.msg1_bool_ret(info, rt.sel(b"isKindOfClass:"), mutable):
                continue
            for key in ("CFBundleName", "CFBundleDisplayName"):
                rt.msg2(info, rt.sel(b"setObject:forKey:"), value, rt.nsstring(key))
            done = True
        return done
    except Exception:
        return False


def _icon_png() -> bytes:
    try:
        from .macapp import icon_png
        return icon_png(256)
    except Exception:
        return b""


def apply_after_tk(root=None, name: str = APP_NAME, png=None) -> dict:
    """After Tk starts: retitle the bold application menu and put the vinyl icon in the Dock.

    Also gives the Tk window the icon. Returns what succeeded."""
    result = {"menu": False, "dock_icon": False, "tk_icon": False}
    if png is None:
        png = _icon_png()
    if root is not None and png:
        try:
            import base64
            import tkinter as tk
            img = tk.PhotoImage(master=root, data=base64.b64encode(png))
            root.iconphoto(True, img)
            _refs.append(img)          # Tk drops images that get garbage collected
            result["tk_icon"] = True
        except Exception:
            pass
    if not is_macos():
        return result
    try:
        rt = _ObjC()
    except Exception:
        return result
    try:
        app = rt.msg0(rt.cls(b"NSApplication"), rt.sel(b"sharedApplication"))
        menu = rt.msg0(app, rt.sel(b"mainMenu")) if app else None
        if menu:
            item = rt.msg1_long(menu, rt.sel(b"itemAtIndex:"), 0)
            submenu = rt.msg0(item, rt.sel(b"submenu")) if item else None
            if submenu:
                rt.msg1(submenu, rt.sel(b"setTitle:"), rt.nsstring(name))
                result["menu"] = True
    except Exception:
        pass
    try:
        if png:
            app = rt.msg0(rt.cls(b"NSApplication"), rt.sel(b"sharedApplication"))
            buf = ctypes.create_string_buffer(png, len(png))
            data = rt.msg2_bytes(rt.cls(b"NSData"), rt.sel(b"dataWithBytes:length:"), ctypes.cast(buf, ctypes.c_void_p), len(png))
            alloc = rt.msg0(rt.cls(b"NSImage"), rt.sel(b"alloc"))
            image = rt.msg1(alloc, rt.sel(b"initWithData:"), data) if alloc and data else None
            if app and image:
                rt.msg1(app, rt.sel(b"setApplicationIconImage:"), image)
                _refs.extend((buf, data, image))
                result["dock_icon"] = True
    except Exception:
        pass
    return result
