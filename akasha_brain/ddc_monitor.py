"""Accès Windows à un seul moniteur physique DDC/CI explicitement sélectionné."""

from contextlib import contextmanager
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import os


class MonitorInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT), ("work", wintypes.RECT),
                ("flags", wintypes.DWORD), ("device", wintypes.WCHAR * 32)]


class DisplayDevice(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("name", wintypes.WCHAR * 32), ("label", wintypes.WCHAR * 128),
                ("flags", wintypes.DWORD), ("identity", wintypes.WCHAR * 128), ("key", wintypes.WCHAR * 128)]


class PhysicalMonitor(ctypes.Structure):
    _fields_ = [("handle", wintypes.HANDLE), ("description", wintypes.WCHAR * 128)]


@dataclass(frozen=True)
class Reading:
    display: str
    identity: str
    description: str
    current: int
    lowest: int
    highest: int


def api():
    if os.name != "nt":
        raise OSError("La luminosité DDC/CI exige Windows.")
    return (ctypes.WinDLL("user32", use_last_error=True, winmode=0x00000800),
            ctypes.WinDLL("dxva2", use_last_error=True, winmode=0x00000800))


def boolean(library, name, *arguments):
    function = getattr(library, name)
    function.argtypes = arguments
    function.restype = wintypes.BOOL
    return function


def logical_monitors(user):
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                  ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    monitors = []

    @callback
    def collect(handle, _dc, _rect, _context):
        monitors.append(handle)
        return len(monitors) <= 16

    enumerate_monitors = boolean(user, "EnumDisplayMonitors", wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                                 callback, wintypes.LPARAM)
    if not enumerate_monitors(None, None, collect, 0):
        raise OSError("La liste des moniteurs Windows est indisponible.")
    info = boolean(user, "GetMonitorInfoW", wintypes.HMONITOR, ctypes.POINTER(MonitorInfo))
    for handle in monitors:
        details = MonitorInfo(size=ctypes.sizeof(MonitorInfo))
        if info(handle, ctypes.byref(details)) and details.device.startswith("\\\\.\\DISPLAY"):
            yield details.device, handle


@contextmanager
def physical(user, dxva, device, monitor):
    enumeration = boolean(user, "EnumDisplayDevicesW", wintypes.LPCWSTR, wintypes.DWORD,
                          ctypes.POINTER(DisplayDevice), wintypes.DWORD)
    display = DisplayDevice(size=ctypes.sizeof(DisplayDevice))
    if not enumeration(device, 0, ctypes.byref(display), 1) or not display.identity.startswith("\\\\?\\DISPLAY#"):
        raise OSError("L’identité de l’écran DDC/CI n’a pas pu être confirmée.")
    count = wintypes.DWORD()
    get_count = boolean(dxva, "GetNumberOfPhysicalMonitorsFromHMONITOR", wintypes.HMONITOR,
                        ctypes.POINTER(wintypes.DWORD))
    if not get_count(monitor, ctypes.byref(count)) or count.value != 1:
        raise OSError("La sortie doit désigner exactement un moniteur physique.")
    item = PhysicalMonitor()
    get_monitor = boolean(dxva, "GetPhysicalMonitorsFromHMONITOR", wintypes.HMONITOR, wintypes.DWORD,
                          ctypes.POINTER(PhysicalMonitor))
    if not get_monitor(monitor, 1, ctypes.byref(item)):
        raise OSError("Le moniteur physique DDC/CI est indisponible.")
    try:
        get_brightness = boolean(dxva, "GetMonitorBrightness", wintypes.HANDLE,
                                 *([ctypes.POINTER(wintypes.DWORD)] * 3))
        lowest, current, highest = (wintypes.DWORD() for _ in range(3))
        if (not get_brightness(item.handle, ctypes.byref(lowest), ctypes.byref(current), ctypes.byref(highest))
                or not 0 <= lowest.value <= current.value <= highest.value == 100):
            raise OSError("La plage de luminosité DDC/CI en pourcentage est indisponible.")
        yield Reading(device.removeprefix("\\\\.\\"), "ddc:" + display.identity.casefold(), item.description,
                      current.value, lowest.value, highest.value), item.handle
    finally:
        destroy = boolean(dxva, "DestroyPhysicalMonitors", wintypes.DWORD, ctypes.POINTER(PhysicalMonitor))
        destroy(1, ctypes.byref(item))


def list_monitors():
    user, dxva = api()
    readings = []
    for device, handle in logical_monitors(user):
        try:
            with physical(user, dxva, device, handle) as (state, _):
                readings.append(state)
        except OSError:
            continue
    return readings


@contextmanager
def selected(display):
    user, dxva = api()
    device = "\\\\.\\" + display.upper()
    matches = [handle for name, handle in logical_monitors(user) if name == device]
    if len(matches) != 1:
        raise OSError("Sélectionnez un écran retourné par la commande list.")
    with physical(user, dxva, device, matches[0]) as (state, handle):
        yield dxva, state, handle


def read(display):
    with selected(display) as (_, state, _):
        return state


def change(display, identity, level):
    with selected(display) as (dxva, state, handle):
        if state.identity != identity or type(level) is not int or not state.lowest <= level <= state.highest:
            raise ValueError("L’écran DDC/CI ou sa plage de luminosité a changé.")
        set_brightness = boolean(dxva, "SetMonitorBrightness", wintypes.HANDLE, wintypes.DWORD)
        if not set_brightness(handle, level):
            raise OSError("Le moniteur DDC/CI a refusé la commande.")
