#!/usr/bin/env python3
# ============================================================================
# CZEDATA 内容
# ============================================================================
CZEDATA_CONTENT = None
# ============================================================================


def _get_app_dir():
    """获取程序运行目录（exe 所在目录，未打包时为脚本所在目录）"""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


# ============================================================================
"""
runCZE.py - 运行xxdz_Itoc CzeData文件的弹窗解释播放器
"""

import json
import time
import os
import sys
import threading
import random
import subprocess
import math
import platform
import re
import webbrowser
import ctypes
from ctypes import wintypes

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, QPushButton,
    QVBoxLayout, QHBoxLayout, QFrame, QMessageBox, QSystemTrayIcon,
    QMenu, QAction, QStyle, QSizePolicy, QLineEdit, QRadioButton,
    QCheckBox, QProgressBar, QGroupBox, QTabWidget
)
from PyQt5.QtCore import (
    Qt, QTimer, QThread, pyqtSignal, QPoint, QRect, QPropertyAnimation,
    QEasingCurve, QParallelAnimationGroup, QSequentialAnimationGroup, QAbstractAnimation, QMetaObject,
    Q_ARG
)
from PyQt5.QtGui import (
    QPixmap, QImage, QIcon, QPainter, QColor, QFont,
    QMovie, QPainterPath, QRegion, QPen, QBrush, QRadialGradient,
    QPolygon
)
from PyQt5.QtSvg import QSvgRenderer

# ==================== 亚克力/云母背景 Win32 支持 ====================
class ACCENTPOLICY(ctypes.Structure):
    _fields_ = [
        ("AccentState", ctypes.c_int),
        ("AccentFlags", ctypes.c_int),
        ("GradientColor", ctypes.c_uint),
        ("AnimationId", ctypes.c_int),
    ]

class WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
    _fields_ = [
        ("Attribute", ctypes.c_int),
        ("Data", ctypes.c_void_p),
        ("SizeOfData", ctypes.c_size_t),
    ]

ACCENT_ENABLE_BLURBEHIND        = 3
ACCENT_ENABLE_ACRYLICBLURBEHIND = 4
WCA_ACCENT_POLICY               = 19

def enable_acrylic(hwnd, color=0x33FFFFFF):
    if sys.platform != 'win32':
        return
    try:
        # ===== 关键修复：强行指定标题栏背景色为白色（防止标题栏变透明） =====
        dwmapi = ctypes.windll.dwmapi
        # Win11 的 DWMWA_CAPTION_COLOR = 35
        DWMWA_CAPTION_COLOR = 35
        white_color = ctypes.c_uint(0x00FFFFFF) # COLORREF 格式 0x00BBGGRR，白色
        dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd),
            DWMWA_CAPTION_COLOR,
            ctypes.byref(white_color),
            ctypes.sizeof(white_color)
        )

        # Win11 的 DWMWA_TEXT_COLOR = 36
        DWMWA_TEXT_COLOR = 36
        black_text = ctypes.c_uint(0x00000000)
        dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd),
            DWMWA_TEXT_COLOR,
            ctypes.byref(black_text),
            ctypes.sizeof(black_text)
        )

        # 原有的亚克力毛玻璃设置
        accent = ACCENTPOLICY()
        accent.AccentState = ACCENT_ENABLE_ACRYLICBLURBEHIND
        accent.AccentFlags = 0
        accent.GradientColor = color
        accent.AnimationId = 0

        data = WINDOWCOMPOSITIONATTRIBDATA()
        data.Attribute = WCA_ACCENT_POLICY
        data.Data = ctypes.cast(ctypes.pointer(accent), ctypes.c_void_p)
        data.SizeOfData = ctypes.sizeof(accent)

        func = ctypes.windll.user32.SetWindowCompositionAttribute
        if func:
            func.argtypes = [wintypes.HWND, ctypes.POINTER(WINDOWCOMPOSITIONATTRIBDATA)]
            func.restype = ctypes.c_int
            func(int(hwnd), ctypes.byref(data))
    except Exception as e:
        print("enable_acrylic failed:", e)


# ============================================================
# 色度抠图辅助函数（基于 QImage.bits() 直接操作内存，比逐像素 pixelColor 快几十倍）
# ============================================================
# ============================================================
# GPU 加速引擎（色度抠图 + 噪点图），cupy → numpy → 纯 CPU 三级降级
# 说明：整块随 _chroma_key_qimage 的替换一次性插入到模块级。
# 总开关：想彻底关 GPU，把 _GPU_ACCEL_ENABLED 改成 False（自动走 numpy 向量化，仍比原 CPU 快 20~50 倍）
# ============================================================
_GPU_ACCEL_ENABLED = True
_GPU_INIT_DONE = False
_GPU_AVAILABLE = False
_NP_AVAILABLE = False
_CP = None
_NP = None


def _gpu_init_once():
    """懒初始化：探测 cupy 和 numpy（只跑一次）"""
    global _GPU_INIT_DONE, _GPU_AVAILABLE, _NP_AVAILABLE, _CP, _NP
    if _GPU_INIT_DONE:
        return
    _GPU_INIT_DONE = True
    try:
        import numpy as _n
        _NP = _n
        _NP_AVAILABLE = True
    except Exception as _e:
        print(f"[GPU] numpy 不可用: {_e}")
        _NP = None
        _NP_AVAILABLE = False
    if _GPU_ACCEL_ENABLED and _NP_AVAILABLE:
        try:
            import cupy as _c
            _ = _c.asnumpy(_c.zeros(1))
            _CP = _c
            _GPU_AVAILABLE = True
            try:
                _v = _c.cuda.runtime.runtimeGetVersion()
                print(f"[GPU] cupy 就绪 (CUDA {_v // 1000}.{(_v % 1000) // 10})")
            except Exception:
                print("[GPU] cupy 就绪")
        except Exception as _e:
            _CP = None
            _GPU_AVAILABLE = False
            print(f"[GPU] cupy 不可用，将用 numpy 降级: {_e}")
    elif not _GPU_ACCEL_ENABLED:
        print("[GPU] 已被 _GPU_ACCEL_ENABLED=False 关闭")


def _gpu_chroma_key_impl(image, target_r, target_g, target_b):
    """色度抠图：cupy(GPU) → numpy → 纯 CPU 三级降级"""
    _gpu_init_once()
    if _GPU_AVAILABLE:
        try:
            from PyQt5.QtGui import QImage as _Q
            cp = _CP
            np = _NP
            image = image.convertToFormat(_Q.Format_ARGB32)
            w, h = image.width(), image.height()
            if w <= 0 or h <= 0:
                return image
            bpl = image.bytesPerLine()
            ptr = image.bits()
            ptr.setsize(bpl * h)
            raw = np.frombuffer(ptr, dtype=np.uint8).copy()
            arr = raw.reshape(h, bpl)
            pix = arr[:, :w * 4].reshape(h, w, 4).copy()
            g = cp.asarray(pix)
            tr, tg, tb = int(target_r), int(target_g), int(target_b)
            mask = (g[..., 0] == tb) & (g[..., 1] == tg) & (g[..., 2] == tr)
            g[..., 3] = cp.where(mask, cp.uint8(0), g[..., 3])
            np_out = cp.asnumpy(g)
            arr[:, :w * 4] = np_out.reshape(h, w * 4)
            out = _Q(arr.tobytes(), w, h, bpl, _Q.Format_ARGB32)
            return out.copy()
        except Exception as _e:
            print(f"[GPU] 色度抠图(GPU)失败，降级 numpy: {_e}")
    if _NP_AVAILABLE:
        try:
            from PyQt5.QtGui import QImage as _Q
            np = _NP
            image = image.convertToFormat(_Q.Format_ARGB32)
            w, h = image.width(), image.height()
            if w <= 0 or h <= 0:
                return image
            bpl = image.bytesPerLine()
            ptr = image.bits()
            ptr.setsize(bpl * h)
            raw = np.frombuffer(ptr, dtype=np.uint8).copy()
            arr = raw.reshape(h, bpl)
            pix = arr[:, :w * 4].reshape(h, w, 4)
            tr, tg, tb = int(target_r), int(target_g), int(target_b)
            mask = (pix[..., 0] == tb) & (pix[..., 1] == tg) & (pix[..., 2] == tr)
            pix[..., 3] = np.where(mask, np.uint8(0), pix[..., 3])
            out = _Q(arr.tobytes(), w, h, bpl, _Q.Format_ARGB32)
            return out.copy()
        except Exception as _e:
            print(f"[GPU] 色度抠图(numpy)失败，降级 CPU: {_e}")
    try:
        from PyQt5.QtGui import QImage as _Q
        image = image.convertToFormat(_Q.Format_ARGB32)
        w, h = image.width(), image.height()
        if w <= 0 or h <= 0:
            return image
        bpl = image.bytesPerLine()
        ptr = image.bits()
        if ptr is None:
            return image
        ptr.setsize(bpl * h)
        mv = memoryview(ptr)
        tr, tg, tb = int(target_r), int(target_g), int(target_b)
        rb = w * 4
        for y in range(h):
            rs = y * bpl
            for i in range(rs, rs + rb, 4):
                if mv[i] == tb and mv[i + 1] == tg and mv[i + 2] == tr:
                    mv[i + 3] = 0
        return image
    except Exception as _e:
        print(f"[GPU] 色度抠图(CPU)失败: {_e}")
        return image


def _gpu_make_noise_image(w, h, intensity):
    """生成噪点 QImage：成功返回 QImage，全部失败返回 None（调用方走 CPU 兜底）"""
    _gpu_init_once()
    if w <= 0 or h <= 0:
        return None
    intensity = max(1, int(intensity))
    num = int(w * h / 2000 * intensity * 0.3)
    num = max(50, min(5000, num))
    hit_prob = min(0.5, num / max(1, w * h))

    if _GPU_AVAILABLE:
        try:
            from PyQt5.QtGui import QImage as _Q
            cp = _CP
            mask = cp.random.rand(h, w) < hit_prob
            r = cp.random.randint(0, 256, (h, w), dtype=cp.uint8)
            g = cp.random.randint(0, 256, (h, w), dtype=cp.uint8)
            b = cp.random.randint(0, 256, (h, w), dtype=cp.uint8)
            a = cp.random.randint(30, 101, (h, w), dtype=cp.uint8)
            img = cp.zeros((h, w, 4), dtype=cp.uint8)
            img[..., 0] = cp.where(mask, b, cp.uint8(0))
            img[..., 1] = cp.where(mask, g, cp.uint8(0))
            img[..., 2] = cp.where(mask, r, cp.uint8(0))
            img[..., 3] = cp.where(mask, a, cp.uint8(0))
            np_img = cp.asnumpy(img)
            out = _Q(np_img.tobytes(), w, h, w * 4, _Q.Format_ARGB32)
            return out.copy()
        except Exception as _e:
            print(f"[GPU] 噪点图(GPU)失败，降级 numpy: {_e}")

    if _NP_AVAILABLE:
        try:
            from PyQt5.QtGui import QImage as _Q
            np = _NP
            mask = np.random.rand(h, w) < hit_prob
            r = np.random.randint(0, 256, (h, w), dtype=np.uint8)
            g = np.random.randint(0, 256, (h, w), dtype=np.uint8)
            b = np.random.randint(0, 256, (h, w), dtype=np.uint8)
            a = np.random.randint(30, 101, (h, w), dtype=np.uint8)
            img = np.zeros((h, w, 4), dtype=np.uint8)
            img[..., 0] = np.where(mask, b, 0)
            img[..., 1] = np.where(mask, g, 0)
            img[..., 2] = np.where(mask, r, 0)
            img[..., 3] = np.where(mask, a, 0)
            out = _Q(img.tobytes(), w, h, w * 4, _Q.Format_ARGB32)
            return out.copy()
        except Exception as _e:
            print(f"[GPU] 噪点图(numpy)失败: {_e}")
    return None


def _chroma_key_qimage(image, target_r, target_g, target_b):
    """对 QImage 执行色度抠图 - 委托给 _gpu_chroma_key_impl（三级降级）"""
    return _gpu_chroma_key_impl(image, target_r, target_g, target_b)


# ===== PyInstaller 隐藏导入提示 =====
# 下面这段 if False 永远不会执行，只是给 PyInstaller 的静态分析看的
# 保证打包时这些子模块不会被漏掉
# noinspection PyUnreachableCode
if False:
    import PyQt5.QtSvg          # runCZE 用了 QSvgRenderer
    import PyQt5.QtCore
    import PyQt5.QtGui
    import PyQt5.QtWidgets
    import win32api             # pywin32
    import win32con
    import win32com
    import win32com.client
    import win32event
    import win32gui
    import win32process
    import winerror
    import pythoncom
    import pystray
    import pystray._win32       # pystray 的 Windows 后端
    import plyer
    import plyer.platforms.win.notification  # plyer 的 Windows 后端

# 尝试导入Windows相关库
try:
    if sys.platform == 'win32':
        import winsound
        import ctypes
        import win32api
        import win32con
        import win32com.client
        import pythoncom
        import win32event
        import winerror
except ImportError:
    pass

# 导入托盘图标库
try:
    import pystray

    TRAY_AVAILABLE = True
except ImportError:
    TRAY_AVAILABLE = False

# 导入Windows系统通知
try:
    from plyer import notification

    NOTIFICATION_AVAILABLE = True
except ImportError:
    NOTIFICATION_AVAILABLE = False

# 导入模类窗口相关
try:
    from PyQt5.QtWidgets import QMainWindow
    from PyQt5.QtCore import QTimer, Qt, QPoint, QEvent
    from PyQt5.QtGui import QIcon, QPixmap, QColor, QFont
    import importlib.util
    import hashlib

    TEMPLATE_CLASS_AVAILABLE = True
except ImportError:
    TEMPLATE_CLASS_AVAILABLE = False
    print("警告: 模类窗口模块导入失败")

# ============================================================
# EffectLayer - 滤镜效果层（整合自 特效.py）
# ============================================================
class EffectLayer(QWidget):
    """滤镜效果层，支持局部特效"""
    def __init__(self, parent=None):
        super().__init__(parent)
        # 默认不设置 WindowTransparentForInput，由 set_intercept_enabled 控制
        flags = Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        print(f"[鼠标拦截调试] EffectLayer.__init__: 设置窗口标志 flags={flags}")
        self.setWindowFlags(flags)
        print(f"[鼠标拦截调试] EffectLayer.__init__: 设置后 windowFlags={self.windowFlags()}")
        self.setAttribute(Qt.WA_TranslucentBackground)
        # 默认不透明鼠标事件，由 set_intercept_enabled 控制
        self.setAttribute(Qt.WA_TransparentForMouseEvents, False)
        self.setMouseTracking(True)  # 改为 True，确保能追踪鼠标
        self.setStyleSheet("background: transparent;")
        # 强制窗口接收鼠标事件（即使背景透明）
        self.setAttribute(Qt.WA_AcceptTouchEvents, True)
        # 确保窗口不被优化掉
        self.setAttribute(Qt.WA_NoSystemBackground, False)

        # 效果参数
        self.effect_mode = "故障"
        self.glitch_strength = 10
        self.pixel_size = 8
        self.intensity = 5

        # 故障颜色
        self.glitch_color = QColor(0, 255, 0)
        self.glitch_offset_color = QColor(255, 0, 255)
        self.glitch_block_color = QColor(0, 255, 255)

        # 扫描线滚动偏移
        self.scroll_offset = 0

        # 屏幕
        self.screen = QApplication.primaryScreen()

        # ===== 局部特效相关 =====
        self.use_local_effect = True
        self.border_enabled = True  # 是否显示边框线
        self.intercept_enabled = False  # 是否拦截鼠标事件
        self.screen_width = self.screen.geometry().width() if self.screen else 1920
        self.screen_height = self.screen.geometry().height() if self.screen else 1080

        # 特效区域（使用相对坐标，初始为屏幕30%区域，随机位置）
        # 使用 set_effect_rect_percent 设置百分比
        self.set_effect_rect_percent(30, 30, 30, 30)  # 初始默认值，后续由调整图层覆盖
        # 随机移动一次位置
        self.randomize_position()

        # 更新定时器
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_animation)
        self.timer.start(50)

        if self.screen:
            self.setGeometry(self.screen.geometry())
        else:
            self.setGeometry(0, 0, 1920, 1080)
        # ===== 关键修复：不在 __init__ 里 show()，
        #       由 _activate_effect_layer 完成首帧预应用后再 show() =====

    def get_random_rect(self, width, height):
        """生成一个随机位置的矩形"""
        x = random.randint(0, max(0, self.screen_width - width))
        y = random.randint(0, max(0, self.screen_height - height))
        return QRect(x, y, width, height)

    def update_animation(self):
        if self.effect_mode == "扫描线":
            self.scroll_offset = (self.scroll_offset + 2) % 100
        if self.effect_mode in ["故障", "像素化", "噪点"]:
            self.effect_cache = None
        self.update()

    def paintEvent(self, event):
        # 必须绘制一个完全透明的背景层，否则窗口不接收鼠标事件
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        # 绘制完全透明的背景，确保窗口有"内容"来接收鼠标事件
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 0))
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)

        # 绘制特效
        self.draw_effect(painter)

        # 绘制局部特效边框（仅当 border_enabled 为 True 时）
        if self.border_enabled and self.use_local_effect and self.effect_mode != "无":
            self.draw_effect_border(painter)

    def draw_effect_border(self, painter):
        """绘制特效区域边框"""
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        painter.setOpacity(0.6)

        pen = QPen(QColor(255, 255, 255, 180), 2, Qt.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(self.effect_rect)

        corner_size = 10
        pen2 = QPen(QColor(255, 255, 255, 200), 2)
        painter.setPen(pen2)
        rect = self.effect_rect
        painter.drawLine(rect.left(), rect.top() + corner_size, rect.left(), rect.top())
        painter.drawLine(rect.left(), rect.top(), rect.left() + corner_size, rect.top())
        painter.drawLine(rect.right() - corner_size, rect.top(), rect.right(), rect.top())
        painter.drawLine(rect.right(), rect.top(), rect.right(), rect.top() + corner_size)
        painter.drawLine(rect.left(), rect.bottom() - corner_size, rect.left(), rect.bottom())
        painter.drawLine(rect.left(), rect.bottom(), rect.left() + corner_size, rect.bottom())
        painter.drawLine(rect.right() - corner_size, rect.bottom(), rect.right(), rect.bottom())
        painter.drawLine(rect.right(), rect.bottom(), rect.right(), rect.bottom() - corner_size)

        painter.setOpacity(1.0)

    def draw_effect(self, painter):
        """绘制特效"""
        if self.use_local_effect and self.effect_mode != "无":
            painter.setClipRect(self.effect_rect)

        if self.effect_mode == "故障":
            self.draw_glitch(painter)
        elif self.effect_mode == "像素化":
            self.draw_pixelate(painter)
        elif self.effect_mode == "扫描线":
            self.draw_scanlines(painter)
        elif self.effect_mode == "噪点":
            self.draw_noise(painter)
        elif self.effect_mode == "复古":
            self.draw_vintage(painter)
        elif self.effect_mode == "颜色覆盖":
            self.draw_color_overlay(painter)

        if self.use_local_effect and self.effect_mode != "无":
            painter.setClipRect(QRect(0, 0, self.width(), self.height()))

    def draw_glitch(self, painter):
        w, h = self.width(), self.height()
        strength = self.glitch_strength

        main_color = self.glitch_color
        offset_color = self.glitch_offset_color
        block_color = self.glitch_block_color

        offset = int(strength * 1.2)
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)

        r, g, b = offset_color.red(), offset_color.green(), offset_color.blue()
        painter.setOpacity(0.25)
        painter.fillRect(offset, 0, w, h, QColor(r, g, b, 60))
        painter.fillRect(-offset, 0, w, h, QColor(r, g, b, 60))

        r2, g2, b2 = main_color.red(), main_color.green(), main_color.blue()
        painter.fillRect(0, offset, w, h, QColor(r2, g2, b2, 40))
        painter.setOpacity(1.0)

        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        num_blocks = int(6 + strength * 0.5)
        for _ in range(num_blocks):
            x = random.randint(0, w)
            y = random.randint(0, h)
            bw = random.randint(15, 70)
            bh = random.randint(2, 12)
            r3 = max(0, min(255, block_color.red() + random.randint(-50, 50)))
            g3 = max(0, min(255, block_color.green() + random.randint(-50, 50)))
            b3 = max(0, min(255, block_color.blue() + random.randint(-50, 50)))
            color = QColor(r3, g3, b3, random.randint(30, 90))
            painter.fillRect(x, y, bw, bh, color)

        num_bars = int(2 + strength * 0.25)
        for _ in range(num_bars):
            y = random.randint(0, h)
            height = random.randint(3, 18)
            shift = random.randint(-35, 35)
            painter.setOpacity(0.2)
            r4, g4, b4 = main_color.red(), main_color.green(), main_color.blue()
            painter.fillRect(shift, y, w, height, QColor(r4, g4, b4, 50))
            r5, g5, b5 = offset_color.red(), offset_color.green(), offset_color.blue()
            painter.fillRect(-shift, y, w, height, QColor(r5, g5, b5, 40))
            painter.setOpacity(1.0)

    def draw_pixelate(self, painter):
        size = max(4, self.pixel_size)
        w, h = self.width(), self.height()

        painter.setPen(QPen(QColor(0, 0, 0, 60), 1))
        for x in range(0, w, size):
            painter.drawLine(x, 0, x, h)
        for y in range(0, h, size):
            painter.drawLine(0, y, w, y)

        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        for x in range(0, w, size * 2):
            for y in range(0, h, size * 2):
                if random.random() < 0.15:
                    color = QColor(random.randint(0, 255), random.randint(0, 255),
                                   random.randint(0, 255), 35)
                    painter.fillRect(x, y, size, size, color)

    def draw_scanlines(self, painter):
        intensity = max(1, self.intensity)
        w, h = self.width(), self.height()
        spacing = max(2, int(20 / intensity * 2))
        spacing = max(2, min(40, spacing))

        offset = self.scroll_offset % spacing
        painter.setPen(QPen(QColor(0, 0, 0, 80), 1))
        for y in range(-spacing + offset, h, spacing):
            painter.drawLine(0, y, w, y)
        painter.setPen(QPen(QColor(255, 255, 255, 20), 1))
        for y in range(-spacing + offset + spacing // 2, h, spacing):
            painter.drawLine(0, y, w, y)

    def draw_noise(self, painter):
        intensity = max(1, self.intensity)

        # 决定用哪个矩形：局部特效时只处理特效区域，全屏时用整窗口
        if self.use_local_effect and self.effect_mode != "无":
            rect = self.effect_rect
        else:
            rect = self.rect()
        w, h = rect.width(), rect.height()
        if w <= 0 or h <= 0:
            return

        # ===== 优先 GPU：一次性生成噪点图，drawImage 一把画完 =====
        noise_img = _gpu_make_noise_image(w, h, intensity)
        if noise_img is not None:
            painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
            painter.drawImage(rect.x(), rect.y(), noise_img)
            return

        # ===== CPU 兜底（原逻辑，只画在 rect 范围内） =====
        num = int(w * h / 2000 * intensity * 0.3)
        num = max(50, min(5000, num))
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        for _ in range(num):
            x = random.randint(0, w)
            y = random.randint(0, h)
            size = random.randint(1, 2)
            if random.random() < 0.5:
                color = QColor(random.randint(0, 255), random.randint(0, 255),
                               random.randint(0, 255), random.randint(30, 100))
            else:
                gray = random.randint(0, 255)
                color = QColor(gray, gray, gray, random.randint(30, 100))
            painter.fillRect(rect.x() + x, rect.y() + y, size, size, color)

    def draw_vintage(self, painter):
        intensity = max(1, self.intensity)
        w, h = self.width(), self.height()
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        painter.setOpacity(0.05 * intensity)
        painter.fillRect(0, 0, w, h, QColor(200, 120, 50, 100))
        painter.setOpacity(0.03 * intensity)
        grad = QRadialGradient(w / 2, h / 2, max(w, h) / 2)
        grad.setColorAt(0, QColor(0, 0, 0, 0))
        grad.setColorAt(0.7, QColor(0, 0, 0, 0))
        grad.setColorAt(1, QColor(0, 0, 0, 150))
        painter.setBrush(QBrush(grad))
        painter.setPen(Qt.NoPen)
        painter.drawRect(0, 0, w, h)
        painter.setOpacity(1.0)

    def draw_color_overlay(self, painter):
        """颜色覆盖特效：在屏幕上绘制一个纯色覆盖层，支持透明度"""
        intensity = max(1, self.intensity)
        w, h = self.width(), self.height()
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        # 使用故障主色作为覆盖颜色
        color = self.glitch_color
        # 透明度由 intensity 控制（intensity 1-15 映射到透明度 7-100）
        alpha = min(255, int(intensity * 7))
        painter.setOpacity(alpha / 255.0)
        painter.fillRect(0, 0, w, h, color)
        painter.setOpacity(1.0)

    # ------------------- 控制接口 -------------------

    # ------------------- 控制接口 -------------------
    def set_effect(self, mode):
        self.effect_mode = mode
        self.effect_cache = None
        self.update()

    def set_glitch_strength(self, val):
        self.glitch_strength = val
        self.effect_cache = None
        self.update()

    def set_pixel_size(self, val):
        self.pixel_size = val
        self.effect_cache = None
        self.update()

    def set_intensity(self, val):
        self.intensity = val
        self.effect_cache = None
        self.update()

    def set_glitch_colors(self, main, offset, block):
        self.glitch_color = main
        self.glitch_offset_color = offset
        self.glitch_block_color = block
        self.effect_cache = None
        self.update()

    def set_local_effect(self, enabled):
        self.use_local_effect = enabled
        self.update()

    def set_border_enabled(self, enabled):
        """设置是否显示边框线"""
        self.border_enabled = enabled
        self.update()

    def set_intercept_enabled(self, enabled):
        """设置是否拦截鼠标事件"""
        self.intercept_enabled = enabled
        print(f"[鼠标拦截调试] set_intercept_enabled 被调用, enabled={enabled}")
        print(f"[鼠标拦截调试] 当前 windowFlags: {self.windowFlags()}")
        print(
            f"[鼠标拦截调试] 当前 WA_TransparentForMouseEvents: {self.testAttribute(Qt.WA_TransparentForMouseEvents)}")

        if enabled:
            # 启用拦截：移除 WindowTransparentForInput 标志
            flags = self.windowFlags()
            if flags & Qt.WindowTransparentForInput:
                flags &= ~Qt.WindowTransparentForInput
                self.setWindowFlags(flags)
                print(f"[鼠标拦截调试] 已移除 WindowTransparentForInput 标志")
            # 确保 WA_TransparentForMouseEvents 为 False（不透明鼠标）
            self.setAttribute(Qt.WA_TransparentForMouseEvents, False)
            self.setMouseTracking(True)
            self.setFocusPolicy(Qt.StrongFocus)  # 确保窗口能接收焦点和鼠标事件
            print(f"[鼠标拦截调试] 已设置 WA_TransparentForMouseEvents = False, FocusPolicy=StrongFocus")
        else:
            # 禁用拦截：添加 WindowTransparentForInput 标志
            flags = self.windowFlags()
            if not (flags & Qt.WindowTransparentForInput):
                flags |= Qt.WindowTransparentForInput
                self.setWindowFlags(flags)
                print(f"[鼠标拦截调试] 已添加 WindowTransparentForInput 标志")
            # 确保 WA_TransparentForMouseEvents 为 True（鼠标穿透）
            self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            self.setMouseTracking(False)
            self.setFocusPolicy(Qt.NoFocus)
            print(f"[鼠标拦截调试] 已设置 WA_TransparentForMouseEvents = True, FocusPolicy=NoFocus")

        # 强制刷新窗口属性：先隐藏再显示，确保标志生效
        self.hide()
        self.show()
        # 提升到最前，激活窗口
        self.raise_()
        self.activateWindow()
        print(f"[鼠标拦截调试] 已调用 hide/show/raise/activateWindow 刷新窗口")
        print(f"[鼠标拦截调试] 完成后 windowFlags: {self.windowFlags()}")
        print(
            f"[鼠标拦截调试] 完成后 WA_TransparentForMouseEvents: {self.testAttribute(Qt.WA_TransparentForMouseEvents)}")
        print(f"[鼠标拦截调试] ========================================")
        self.update()
    def mousePressEvent(self, event):
        """拦截鼠标点击事件（当 intercept_enabled 为 True 时）"""
        print(f"[鼠标拦截] mousePressEvent 被调用, intercept_enabled={self.intercept_enabled}, button={event.button()}, pos=({event.x()}, {event.y()})")
        if self.intercept_enabled:
            print(f"[鼠标拦截] 【对了】 鼠标事件被拦截！")
            event.accept()
        else:
            print(f"[鼠标拦截] 【错了】 鼠标事件穿透 (intercept_enabled=False)")
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        """拦截鼠标释放事件"""
        print(f"[鼠标拦截调试] mouseReleaseEvent 被调用, intercept_enabled={self.intercept_enabled}")
        if self.intercept_enabled:
            print(f"[鼠标拦截调试] 【对了】 鼠标释放事件被拦截！")
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event):
        """拦截鼠标移动事件"""
        if self.intercept_enabled:
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def set_effect_rect(self, rect):
        """使用像素坐标设置特效区域（保留用于兼容）"""
        x = max(0, min(rect.x(), self.screen_width - rect.width()))
        y = max(0, min(rect.y(), self.screen_height - rect.height()))
        w = min(rect.width(), self.screen_width - x)
        h = min(rect.height(), self.screen_height - y)
        self.effect_rect = QRect(x, y, w, h)
        self.update()

    def set_effect_rect_percent(self, x_pct, y_pct, w_pct, h_pct):
        """
        使用百分比（相对坐标）设置特效区域
        Args:
            x_pct: X坐标百分比 (0-100)
            y_pct: Y坐标百分比 (0-100)
            w_pct: 宽度百分比 (0-100)
            h_pct: 高度百分比 (0-100)
        """
        # 重新获取屏幕尺寸（确保使用当前屏幕）
        screen = QApplication.primaryScreen()
        if screen:
            self.screen_width = screen.geometry().width()
            self.screen_height = screen.geometry().height()
        else:
            self.screen_width = 1920
            self.screen_height = 1080

        print(f"[调试] set_effect_rect_percent: 屏幕尺寸 {self.screen_width}x{self.screen_height}, "
              f"百分比: x={x_pct}, y={y_pct}, w={w_pct}, h={h_pct}")

        # 将百分比转换为像素
        w = int(self.screen_width * w_pct / 100)
        h = int(self.screen_height * h_pct / 100)
        x = int(self.screen_width * x_pct / 100)
        y = int(self.screen_height * y_pct / 100)

        # 确保区域在屏幕范围内
        x = max(0, min(x, self.screen_width - w))
        y = max(0, min(y, self.screen_height - h))

        print(f"[调试] set_effect_rect_percent: 转换后像素: ({x}, {y}) {w}x{h}")

        self.effect_rect = QRect(x, y, w, h)
        self.update()

    def get_effect_rect(self):
        return self.effect_rect

    def randomize_position(self):
        width = self.effect_rect.width()
        height = self.effect_rect.height()
        self.effect_rect = self.get_random_rect(width, height)
        self.update()


def get_windows_version():
    """检测当前Windows操作系统版本"""
    if sys.platform != 'win32':
        return "11"

    try:
        version_info = platform.win32_ver()
        version_str = version_info[0]
        major_version = int(platform.version().split('.')[0])

        if major_version == 10 and int(platform.version().split('.')[2]) >= 22000:
            return "11"
        elif version_str == '11' or '11' in platform.release():
            return "11"
        elif version_str == '10' or major_version == 10:
            return "10"
        elif version_str in ['8.1', '8', '7'] or major_version in [6, 7, 8]:
            return "LogonVista78"
        elif version_str == 'XP' or major_version == 5:
            return "XP"
        elif major_version < 5:
            return "0~XP"
        else:
            return "11"
    except Exception:
        return "11"


class WindowAnimationExecutor:
    """窗口位移动画执行器 (PyQt5版本)"""

    def __init__(self, command_executor):
        self.command_executor = command_executor

    def execute_window_animation(self, params):
        """执行窗口位移动画"""
        print(f"执行窗口位移动画: {params}")

        try:
            animations_match = re.search(r'animations=(.+)', params)
            if not animations_match:
                print("错误: 未找到动画参数")
                return

            animations_str = animations_match.group(1)

            try:
                animations = json.loads(animations_str)
                print(f"解析到 {len(animations)} 个动画")

                total_duration = 0
                for anim in animations:
                    total_duration += anim.get('duration', 1000)
                animation_start_time = time.time()
                animation_end_time = animation_start_time + (total_duration / 1000.0)
                print(f"动画总时长: {total_duration}ms")

                target_tasks = []
                if animations and 'target_type' in animations[0]:
                    print("检测到新格式动画数据")
                    target_animations = {}
                    for anim in animations:
                        target_type = anim.get('target_type', '窗口编组')
                        target_name = anim.get('target_name', '')
                        target_code = anim.get('target_code', 'group' if target_type == '窗口编组' else 'class')

                        if not target_name:
                            continue

                        target_key = f"{target_code}:{target_name}"
                        if target_key not in target_animations:
                            target_animations[target_key] = {
                                'target_code': target_code,
                                'target_name': target_name,
                                'animations': []
                            }
                        target_animations[target_key]['animations'].append(anim)

                    for target_key, target_data in target_animations.items():
                        # ===== 检查是否有入场动画标记 =====
                        if animations and animations[0].get('play_enter_animation', False):
                            target_data['animations'][0]['play_enter_animation'] = True
                            target_data['animations'][0]['enter_animation_config'] = target_data['animations'][0].get(
                                'enter_animation_config')

                        # ===== 第三方窗口：走专用分支 =====
                        if target_data['target_code'] == 'external':
                            _first_anim = target_data['animations'][0] if target_data['animations'] else {}
                            _ext_class = _first_anim.get('external_class', '')
                            _ext_handle = _first_anim.get('external_handle', '')
                            _ext_title = _first_anim.get('external_title', '')
                            self.execute_animations_for_external_window(
                                _ext_class, _ext_handle, _ext_title,
                                target_data['animations']
                            )
                            # external 目标不属于自家窗口系统，不加入 pending_animations
                            continue

                        # ===== PR 剪辑思维：先创建轨道（独立于窗口存在） =====
                        _track_runtime = getattr(self.command_executor.player, 'animation_track_runtime', None)
                        if _track_runtime is not None:
                            try:
                                _track = _track_runtime.create_track(
                                    target_data['target_code'],
                                    target_data['target_name'],
                                    target_data['animations']
                                )
                                if _track is not None:
                                    for _w in _track_runtime._find_visible_windows(
                                            target_data['target_code'], target_data['target_name']):
                                        try:
                                            _track.add_subscriber(_w, _w.x(), _w.y(), _w.width(), _w.height())
                                        except Exception:
                                            pass
                            except Exception as _e:
                                print(f"  [动画轨道] 创建轨道失败: {_e}")

                        self.execute_animations_for_target(
                            target_data['target_code'],
                            target_data['target_name'],
                            target_data['animations']
                        )
                        target_tasks.append({
                            'target_code': target_data['target_code'],
                            'target_name': target_data['target_name'],
                            'animations': target_data['animations']
                        })
                else:
                    print("检测到旧格式动画数据")
                    target_match = re.search(r'target=([^:]+):([^:]+)', params)
                    if target_match:
                        target_type = target_match.group(1)
                        target_name = target_match.group(2)
                        target_code = target_type

                        # ===== PR 剪辑思维：先创建轨道（独立于窗口存在） =====
                        _track_runtime = getattr(self.command_executor.player, 'animation_track_runtime', None)
                        if _track_runtime is not None:
                            try:
                                _track = _track_runtime.create_track(target_code, target_name, animations)
                                if _track is not None:
                                    for _w in _track_runtime._find_visible_windows(target_code, target_name):
                                        try:
                                            _track.add_subscriber(_w, _w.x(), _w.y(), _w.width(), _w.height())
                                        except Exception:
                                            pass
                            except Exception as _e:
                                print(f"  [动画轨道] 创建轨道失败: {_e}")

                        self.execute_old_format_animations(params, animations)
                        target_tasks.append({
                            'target_code': target_code,
                            'target_name': target_name,
                            'animations': animations
                        })

                if target_tasks:
                    with self.command_executor.animation_lock:
                        self.command_executor.pending_animations.extend(target_tasks)
                    print(f"已记录 {len(target_tasks)} 个动画任务")

            except Exception as e:
                print(f"JSON解析失败: {e}")

        except Exception as e:
            print(f"执行窗口动画失败: {e}")

    def execute_old_format_animations(self, params, animations):
        """执行旧格式动画"""
        # ===== PR 剪辑思维：如果已有轨道在跑，跳过旧的即时执行 =====
        try:
            _player = self.command_executor.player
            _track_runtime = getattr(_player, 'animation_track_runtime', None)
            if _track_runtime is not None:
                _tm = re.search(r'target=([^:]+):([^:]+)', params)
                if _tm:
                    _existing = _track_runtime.find_track(_tm.group(1), _tm.group(2))
                    if _existing is not None:
                        print(f"  [动画轨道] 已有轨道 {_existing.track_id}，跳过旧的即时执行")
                        return
        except Exception:
            pass
        target_match = re.search(r'target=([^:]+):([^:]+)', params)
        if not target_match:
            return

        target_type = target_match.group(1)
        target_name = target_match.group(2)

        windows = []
        if target_type == 'group':
            if target_name in self.command_executor.window_groups:
                windows = self.command_executor.window_groups[target_name]
        elif target_type == 'class':
            if target_name in self.command_executor.window_classes:
                windows = self.command_executor.window_classes[target_name]

        for window in windows:
            if window and window.isVisible():
                self.execute_animations_for_window(window, animations)

    def execute_animations_for_target(self, target_code, target_name, animations):
        """为指定目标执行动画序列 - 整体移动编组/类，保持相对位置"""
        # ===== PR 剪辑思维：如果已有轨道在跑，跳过旧的即时执行 =====
        try:
            _player = self.command_executor.player
            _track_runtime = getattr(_player, 'animation_track_runtime', None)
            if _track_runtime is not None:
                _existing = _track_runtime.find_track(target_code, target_name)
                if _existing is not None:
                    print(f"  [动画轨道] 已有轨道 {_existing.track_id}，跳过旧的即时执行 "
                          f"(target={target_code}:{target_name})")
                    return
        except Exception:
            pass
        windows = []
        if target_code == 'group':
            if target_name in self.command_executor.window_groups:
                windows = self.command_executor.window_groups[target_name]
                print(f"  找到编组 '{target_name}' 中的 {len(windows)} 个窗口")
            else:
                print(f"  警告: 编组 '{target_name}' 不存在或没有窗口")
        elif target_code == 'class':
            if target_name in self.command_executor.window_classes:
                windows = self.command_executor.window_classes[target_name]
                print(f"  找到类 '{target_name}' 中的 {len(windows)} 个窗口")
            else:
                print(f"  警告: 类 '{target_name}' 不存在或没有窗口")
                # ===== 新增：检查缓存中是否有该类名的几何信息（脱壳模式） =====
                player = self.command_executor.player
                if player and target_name in player._class_geometry_cache:
                    cache = player._class_geometry_cache[target_name]
                    print(
                        f"  [脱壳] 类 '{target_name}' 已销毁，使用缓存几何信息: ({cache['x']}, {cache['y']}) {cache['width']}x{cache['height']}")
                    # 创建一个虚拟窗口对象用于计算
                    from PyQt5.QtWidgets import QWidget
                    dummy_window = QWidget()
                    dummy_window.setGeometry(cache['x'], cache['y'], cache['width'], cache['height'])
                    dummy_window._class_name = target_name
                    dummy_window._is_video_window = False
                    windows = [dummy_window]
                    print(f"  [脱壳] 为类 '{target_name}' 创建虚拟窗口用于动画")

        if not windows:
            print(f"  警告: 没有找到目标窗口 (target={target_code}:{target_name})")
            return

        # 过滤掉不可见的窗口
        visible_windows = []
        for w in windows:
            if w is None:
                continue
            if hasattr(w, '_is_video_window') and w._is_video_window:
                visible_windows.append(w)
            else:
                if hasattr(w, 'isVisible') and w.isVisible():
                    visible_windows.append(w)
        if not visible_windows:
            print(f"  警告: 没有可见的窗口")
            return

        # ===== 检查是否有入场动画需要播放 =====
        if animations and animations[0].get('play_enter_animation', False):
            anim_config = animations[0].get('enter_animation_config')
            if anim_config:
                for w in visible_windows:
                    if not hasattr(w, '_is_video_window'):
                        anim_manager = getattr(self.command_executor.player, 'transition_manager', None)
                        if anim_manager:
                            target_rect = None
                            anchor = None
                            if isinstance(anim_config, dict):
                                anim_type = anim_config.get("type", "")
                                if anim_type.startswith("expand_"):
                                    anchor = anim_type.split("_")[1]
                                    target_rect = w.geometry()
                            anim_manager.play_enter_animation(w, anim_config, target_rect, anchor)

        print(f"  可见窗口数量: {len(visible_windows)}")

        # 分离Qt窗口和视频窗口
        qt_windows = [w for w in visible_windows if not hasattr(w, '_is_video_window')]
        video_placeholders = [w for w in visible_windows if hasattr(w, '_is_video_window')]

        # ===== 计算编组的整体中心点 =====
        center_x = 0
        center_y = 0
        total_count = 0

        for w in qt_windows:
            center_x += w.x() + w.width() // 2
            center_y += w.y() + w.height() // 2
            total_count += 1

        player = self.command_executor.player
        video_classes = getattr(player, '_video_window_classes', {})
        for placeholder in video_placeholders:
            class_name = placeholder._class_name if hasattr(placeholder, '_class_name') else None
            if class_name and class_name in video_classes:
                hwnd = video_classes[class_name].get('hwnd')
                if hwnd:
                    try:
                        import ctypes
                        from ctypes import wintypes
                        user32 = ctypes.windll.user32
                        rect = wintypes.RECT()
                        if user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
                            vx = rect.left
                            vy = rect.top
                            vw = rect.right - rect.left
                            vh = rect.bottom - rect.top
                            center_x += vx + vw // 2
                            center_y += vy + vh // 2
                            total_count += 1
                            print(f"  视频窗口 '{class_name}' 位置: ({vx}, {vy}) 尺寸: {vw}x{vh}")
                    except Exception as e:
                        print(f"  获取视频窗口位置失败: {e}")

        if total_count > 0:
            center_x //= total_count
            center_y //= total_count
            print(f"  编组中心点: ({center_x}, {center_y}) (基于 {total_count} 个窗口)")
        else:
            center_x = 0
            center_y = 0
            print(f"  没有窗口，使用默认中心 (0,0)")

        # ======================================================================
        # ===== 获取目标位置配置（含新增的 origin 模式） =====
        # ======================================================================
        if not animations:
            return
        first_anim = animations[0]
        position = first_anim.get('position', '0,0')
        position_type = first_anim.get('position_type', '绝对位置')
        move_mode = first_anim.get('move_mode', '相对静止')
        boundary_restrict = first_anim.get('boundary_restrict', False)

        # ===== 新增：读取原点模式相关字段 =====
        origin = first_anim.get('origin', 'screen')  # 'screen' | 'self' | 'target'
        anim_target_class = first_anim.get('target_class', '')
        anim_target_handle = first_anim.get('target_handle', '')
        anim_target_title = first_anim.get('target_title', '')

        print(f"  [调试] origin={origin}, target_class='{anim_target_class}', "
              f"target_handle='{anim_target_handle}', target_title='{anim_target_title}'")

        # 解析 X / Y（统一按 float 解析，稍后按模式转 int 或保留 float）
        target_center_x = None
        target_center_y = None
        pos_parts = position.split(',')
        if len(pos_parts) >= 1 and pos_parts[0].strip():
            try:
                target_center_x = float(pos_parts[0].strip())
            except ValueError:
                pass
        if len(pos_parts) >= 2 and pos_parts[1].strip():
            try:
                target_center_y = float(pos_parts[1].strip())
            except ValueError:
                pass

        # ===== target 模式：先找基准窗口的左上角坐标 =====
        target_base_x = 0
        target_base_y = 0
        if origin == "target":
            resolved = self._resolve_target_base_pos(
                anim_target_class, anim_target_handle, anim_target_title
            )
            if resolved is None:
                print(f"  【错了】 target 模式：找不到目标窗口 "
                      f"(class='{anim_target_class}', handle='{anim_target_handle}', title='{anim_target_title}')")
                return
            target_base_x, target_base_y = resolved
            print(f"  【对了】 target 模式：基准坐标=({target_base_x}, {target_base_y})")

        # ===== 计算偏移量（根据 origin 模式） =====
        target_pixel_x = None
        target_pixel_y = None

        if origin in ("self", "target"):
            # ---- self / target 模式：X/Y 就是像素偏移（可为负） ----
            offset_x = int(target_center_x) if target_center_x is not None else 0
            offset_y = int(target_center_y) if target_center_y is not None else 0
            print(f"  {origin} 模式: 偏移量=({offset_x}, {offset_y})")
        else:
            # ---- screen 模式：原有逻辑 ----
            if move_mode == '集中目标':
                if target_center_x is None and target_center_y is None:
                    print(f"  警告: 集中目标模式未配置任何坐标，跳过")
                    return
            else:
                if target_center_x is None or target_center_y is None:
                    print(f"  错误: 相对静止模式必须同时配置X和Y坐标")
                    return

            print(f"  目标位置: ({target_center_x}, {target_center_y}), "
                  f"类型: {position_type}, 移动方式: {move_mode}, 边界限制: {boundary_restrict}")

            if position_type == '相对位置':
                screen_width = self.command_executor.player.screen_width
                screen_height = self.command_executor.player.screen_height
                if target_center_x is not None:
                    target_pixel_x = int((target_center_x / 100.0) * screen_width)
                else:
                    target_pixel_x = None
                if target_center_y is not None:
                    target_pixel_y = int((target_center_y / 100.0) * screen_height)
                else:
                    target_pixel_y = None
                print(f"  相对百分比 -> 像素: ({target_pixel_x}, {target_pixel_y})")
            else:
                target_pixel_x = int(target_center_x) if target_center_x is not None else None
                target_pixel_y = int(target_center_y) if target_center_y is not None else None
                print(f"  绝对位置: ({target_pixel_x}, {target_pixel_y})")

            if move_mode == '相对静止':
                offset_x = target_pixel_x - center_x
                offset_y = target_pixel_y - center_y
                print(f"  偏移量: ({offset_x}, {offset_y})")
            else:
                offset_x = 0
                offset_y = 0
                print(f"  集中目标模式: 每个窗口独立移动到目标位置")

        # ======================================================================
        # ===== 处理Qt窗口 =====
        # ======================================================================
        for w in qt_windows:
            final_x, final_y = self._calc_anim_final_position(
                cur_x=w.x(), cur_y=w.y(),
                win_w=w.width(), win_h=w.height(),
                origin=origin,
                target_base_x=target_base_x, target_base_y=target_base_y,
                offset_x=offset_x, offset_y=offset_y,
                target_pixel_x=target_pixel_x, target_pixel_y=target_pixel_y,
                move_mode=move_mode, boundary_restrict=boundary_restrict,
            )

            window_anim = first_anim.copy()
            window_anim['position_x'] = final_x
            window_anim['position_y'] = final_y
            window_anim['position'] = f"{final_x},{final_y}"
            window_anim['position_type'] = '绝对位置'
            window_anim['boundary_restrict'] = boundary_restrict

            print(f"  Qt窗口 '{w.windowTitle() if hasattr(w, 'windowTitle') else '未知'}' "
                  f"从 ({w.x()}, {w.y()}) 移动到 ({final_x}, {final_y})")
            QTimer.singleShot(0, lambda w=w, anim=window_anim: self.execute_single_animation_direct(w, anim))

        # ======================================================================
        # ===== 视频窗口处理：直接通过 class 名称从 _video_window_classes 获取句柄移动 =====
        # ======================================================================
        if video_placeholders:
            player = self.command_executor.player
            video_classes = getattr(player, '_video_window_classes', {})

            for placeholder in video_placeholders:
                class_name = placeholder._class_name if hasattr(placeholder, '_class_name') else None
                if not class_name or class_name not in video_classes:
                    print(f"  警告: 视频占位符 '{class_name}' 没有对应的窗口信息")
                    continue

                # 等待句柄就绪（最多等待3秒）
                hwnd = None
                for wait_retry in range(30):
                    info = video_classes.get(class_name, {})
                    hwnd = info.get('hwnd')
                    if hwnd:
                        break
                    time.sleep(0.1)

                if not hwnd:
                    print(f"  警告: 视频窗口 {class_name} 句柄获取超时，跳过移动")
                    continue

                try:
                    import ctypes
                    from ctypes import wintypes
                    user32 = ctypes.windll.user32
                    rect = wintypes.RECT()
                    if user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
                        _target_pos = getattr(player, '_video_target_pos', None)
                        if _target_pos:
                            start_x = int(_target_pos[0])
                            start_y = int(_target_pos[1])
                            print(f"  [视频动画] 使用目标起点: ({start_x}, {start_y})")
                        else:
                            start_x = rect.left
                            start_y = rect.top
                            print(f"  [视频动画] 使用实时起点: ({start_x}, {start_y})")
                        width = rect.right - rect.left
                        height = rect.bottom - rect.top

                        # ===== 根据 origin 模式计算目标位置 =====
                        final_x, final_y = self._calc_anim_final_position(
                            cur_x=start_x, cur_y=start_y,
                            win_w=width, win_h=height,
                            origin=origin,
                            target_base_x=target_base_x, target_base_y=target_base_y,
                            offset_x=offset_x, offset_y=offset_y,
                            target_pixel_x=target_pixel_x, target_pixel_y=target_pixel_y,
                            move_mode=move_mode, boundary_restrict=boundary_restrict,
                        )

                        print(f"  视频窗口 '{class_name}' 从 ({start_x}, {start_y}) 移动到 ({final_x}, {final_y}) (hwnd={hwnd})")

                        pipe_name = getattr(player, '_video_mpv_ipc_pipe', None)

                        if pipe_name:
                            duration_ms = int(first_anim.get('duration', 1000))
                            easing = first_anim.get('easing', 'linear')

                            frames = max(1, int(duration_ms / 16))
                            interval = max(1, int(duration_ms / frames))

                            state = {'frame': 0}

                            def _send_mpv_geometry(pipe, geom_str):
                                try:
                                    import json as _json
                                    import time as _t
                                    pipe_path = f"\\\\.\\pipe\\{pipe}"
                                    deadline = _t.time() + 0.5
                                    f = None
                                    while _t.time() < deadline:
                                        try:
                                            f = open(pipe_path, 'r+b', buffering=0)
                                            break
                                        except (FileNotFoundError, OSError):
                                            _t.sleep(0.005)
                                    if f is None:
                                        return False
                                    cmd_obj = {"command": ["set_property", "geometry", geom_str]}
                                    f.write(_json.dumps(cmd_obj).encode('utf-8') + b'\n')
                                    f.flush()
                                    f.close()
                                    return True
                                except Exception:
                                    return False

                            anim_timer = QTimer()
                            anim_timer.setInterval(interval)

                            _target_size = getattr(player, '_video_target_size', None)
                            if _target_size:
                                anim_w, anim_h = int(_target_size[0]), int(_target_size[1])
                                print(f"  [视频动画] 使用目标尺寸: {anim_w}x{anim_h}")
                            else:
                                anim_w, anim_h = int(width), int(height)
                                print(f"  [视频动画] 使用实时尺寸: {anim_w}x{anim_h}")

                            def _on_anim_tick():
                                f = state['frame']
                                t = f / frames if frames > 0 else 1.0
                                if t > 1.0:
                                    t = 1.0

                                if easing == 'ease_in':
                                    eased = t * t
                                elif easing == 'ease_out':
                                    eased = 1 - (1 - t) * (1 - t)
                                elif easing == 'ease_in_out':
                                    if t < 0.5:
                                        eased = 2 * t * t
                                    else:
                                        eased = 1 - (-2 * t + 2) ** 2 / 2
                                else:
                                    eased = t

                                cx = int(start_x + (final_x - start_x) * eased)
                                cy = int(start_y + (final_y - start_y) * eased)

                                geom_str = f"{anim_w}x{anim_h}+{cx}+{cy}"
                                _send_mpv_geometry(pipe_name, geom_str)

                                state['frame'] += 1
                                if state['frame'] > frames:
                                    anim_timer.stop()
                                    final_geom = f"{anim_w}x{anim_h}+{int(final_x)}+{int(final_y)}"
                                    _send_mpv_geometry(pipe_name, final_geom)
                                    print(f"  [视频动画] 完成，最终位置 ({int(final_x)}, {int(final_y)})")

                            anim_timer.timeout.connect(_on_anim_tick)
                            anim_timer.start()

                            if not hasattr(player, '_video_anim_timers'):
                                player._video_anim_timers = []
                            player._video_anim_timers.append(anim_timer)

                            print(f"  [视频动画] 已启动 IPC 平滑移动: {frames} 帧, 间隔 {interval}ms")
                        else:
                            print(f"  [视频动画] 无 IPC 管道，退回 SetWindowPos")
                            SWP_NOSIZE = 0x0001
                            SWP_NOZORDER = 0x0004
                            SWP_NOACTIVATE = 0x0010
                            SWP_ASYNCWINDOWPOS = 0x4000
                            user32.SetWindowPos(
                                wintypes.HWND(hwnd), None,
                                final_x, final_y, 0, 0,
                                SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS
                            )
                except Exception as e:
                    print(f"  处理视频窗口移动失败: {e}")

    def execute_animations_for_external_window(self, ext_class, ext_handle, ext_title, animations):
        """为第三方窗口执行位移动画（逐帧 SetWindowPos）

        说明：
          - 位置计算完全复用 _calc_anim_final_position，支持
            相对百分比 / 绝对像素 / self / target / 集中目标 / 相对静止 / 边界限制
            全部现有模式
          - 缓动曲线与自家窗口的窗口位移动画保持一致
          - 后一次动画会打断同一 hwnd 上正在进行的上一次动画
        """
        if not animations:
            return
        try:
            import win32gui
        except ImportError:
            print("  [外部窗口动画] 缺少 win32gui 模块")
            return

        # ===== 1) 定位 HWND =====
        hwnd = self.command_executor._find_target_window(ext_class, ext_handle, ext_title)
        if not hwnd:
            print(f"  [外部窗口动画] 找不到目标窗口: class='{ext_class}', "
                  f"handle='{ext_handle}', title='{ext_title}'")
            return
        try:
            if not win32gui.IsWindow(hwnd):
                print(f"  [外部窗口动画] 句柄已失效")
                return
        except Exception:
            return

        # ===== 2) 读当前几何 =====
        try:
            rect = win32gui.GetWindowRect(hwnd)
            start_x = rect[0]
            start_y = rect[1]
            win_w = rect[2] - rect[0]
            win_h = rect[3] - rect[1]
        except Exception as e:
            print(f"  [外部窗口动画] 读取窗口位置失败: {e}")
            return

        # ===== 3) 从第一个动画读参数 =====
        first_anim = animations[0]
        position = first_anim.get('position', '0,0')
        position_type = first_anim.get('position_type', '相对位置')
        move_mode = first_anim.get('move_mode', '相对静止')
        boundary_restrict = first_anim.get('boundary_restrict', False)
        origin = first_anim.get('origin', 'screen')
        anim_target_class = first_anim.get('target_class', '')
        anim_target_handle = first_anim.get('target_handle', '')
        anim_target_title = first_anim.get('target_title', '')

        # 解析 position 中的 X / Y
        target_center_x = None
        target_center_y = None
        pos_parts = position.split(',')
        if len(pos_parts) >= 1 and pos_parts[0].strip():
            try:
                target_center_x = float(pos_parts[0].strip())
            except ValueError:
                pass
        if len(pos_parts) >= 2 and pos_parts[1].strip():
            try:
                target_center_y = float(pos_parts[1].strip())
            except ValueError:
                pass

        # target 模式：先解析基准窗口
        target_base_x = 0
        target_base_y = 0
        if origin == "target":
            resolved = self._resolve_target_base_pos(
                anim_target_class, anim_target_handle, anim_target_title
            )
            if resolved is None:
                print(f"  [外部窗口动画] target 模式：找不到基准窗口")
                return
            target_base_x, target_base_y = resolved

        # ===== 4) 计算 offset / target_pixel =====
        target_pixel_x = None
        target_pixel_y = None

        if origin in ("self", "target"):
            offset_x = int(target_center_x) if target_center_x is not None else 0
            offset_y = int(target_center_y) if target_center_y is not None else 0
        else:
            if move_mode == '集中目标':
                if target_center_x is None and target_center_y is None:
                    print(f"  [外部窗口动画] 集中目标模式未配置任何坐标，跳过")
                    return
            else:
                if target_center_x is None or target_center_y is None:
                    print(f"  [外部窗口动画] 相对静止模式必须同时配置X和Y")
                    return

            if position_type == '相对位置':
                screen_width = self.command_executor.player.screen_width
                screen_height = self.command_executor.player.screen_height
                if target_center_x is not None:
                    target_pixel_x = int((target_center_x / 100.0) * screen_width)
                if target_center_y is not None:
                    target_pixel_y = int((target_center_y / 100.0) * screen_height)
            else:
                target_pixel_x = int(target_center_x) if target_center_x is not None else None
                target_pixel_y = int(target_center_y) if target_center_y is not None else None

            if move_mode == '相对静止':
                # 第三方窗口没有编组，用"窗口自身中心"作为编组中心
                ext_center_x = start_x + win_w // 2
                ext_center_y = start_y + win_h // 2
                offset_x = (target_pixel_x - ext_center_x) if target_pixel_x is not None else 0
                offset_y = (target_pixel_y - ext_center_y) if target_pixel_y is not None else 0
            else:
                offset_x = 0
                offset_y = 0

        # ===== 5) 用统一的位置计算函数求最终位置 =====
        final_x, final_y = self._calc_anim_final_position(
            cur_x=start_x, cur_y=start_y,
            win_w=win_w, win_h=win_h,
            origin=origin,
            target_base_x=target_base_x, target_base_y=target_base_y,
            offset_x=offset_x, offset_y=offset_y,
            target_pixel_x=target_pixel_x, target_pixel_y=target_pixel_y,
            move_mode=move_mode, boundary_restrict=boundary_restrict,
        )

        duration_ms = int(first_anim.get('duration', 1000))
        easing_code = first_anim.get('easing', 'ease_in_out')

        print(f"  [外部窗口动画] class='{ext_class}' hwnd=0x{hwnd:08X} "
              f"从 ({start_x},{start_y}) 移动到 ({final_x},{final_y}), "
              f"时长={duration_ms}ms, 缓动={easing_code}")

        # ===== 6) 起逐帧动画 =====
        self.command_executor._animate_external_window(
            hwnd, start_x, start_y, win_w, win_h,
            final_x, final_y, duration_ms, easing_code
        )

    def _resolve_target_base_pos(self, anim_target_class, anim_target_handle, anim_target_title):
        """解析 target 模式的目标基准坐标（左上角 x, y）

        优先级：
          1. 活动窗口（用 class/handle/title 匹配）
          2. 脱壳缓存（仅按 class 查）
        失败返回 None
        """
        # ---- 1. 尝试查找活动窗口 ----
        target_hwnd = self.command_executor._find_target_window(
            anim_target_class, anim_target_handle, anim_target_title
        )
        if target_hwnd:
            try:
                import win32gui
                trect = win32gui.GetWindowRect(target_hwnd)
                return (trect[0], trect[1])
            except Exception as e:
                print(f"  【警告】 target：获取窗口位置失败: {e}")

        # ---- 2. 从脱壳缓存查 ----
        if anim_target_class:
            cache = getattr(self.command_executor.player, '_class_geometry_cache', {})
            if anim_target_class in cache:
                info = cache[anim_target_class]
                print(f"  【对了】 target：使用脱壳缓存位置 ({info['x']}, {info['y']})")
                return (info['x'], info['y'])

        return None

    def _calc_anim_final_position(
        self, cur_x, cur_y, win_w, win_h,
        origin, target_base_x, target_base_y,
        offset_x, offset_y,
        target_pixel_x, target_pixel_y,
        move_mode, boundary_restrict,
    ):
        """根据 origin 模式统一计算窗口的最终位置（左上角像素坐标）。"""
        if origin == "self":
            # 从窗口自己当前位置偏移
            final_x = cur_x + offset_x
            final_y = cur_y + offset_y
        elif origin == "target":
            # 目标窗口左上角对齐 + 偏移
            final_x = target_base_x + offset_x
            final_y = target_base_y + offset_y
        else:
            # ---- screen 模式（原有逻辑） ----
            if move_mode == '相对静止':
                final_x = cur_x + offset_x
                final_y = cur_y + offset_y
            else:  # 集中目标
                if target_pixel_x is not None:
                    final_x = target_pixel_x - win_w // 2
                else:
                    final_x = cur_x
                if target_pixel_y is not None:
                    final_y = target_pixel_y - win_h // 2
                else:
                    final_y = cur_y

        # ===== 应用屏幕边界限制 =====
        if boundary_restrict:
            screen = QApplication.primaryScreen()
            if screen:
                screen_rect = screen.availableGeometry()
                final_x = max(0, min(final_x, screen_rect.width() - win_w))
                final_y = max(0, min(final_y, screen_rect.height() - win_h))

        return int(final_x), int(final_y)

    def execute_animations_for_window(self, window, animations):
        """为单个窗口执行动画序列（已弃用，保留兼容）"""
        # 直接执行第一个动画（如果有）
        if animations:
            self.execute_single_animation_direct(window, animations[0])

    def _execute_animation_sequence(self, window, animations, index):
        """在主线程中递归执行动画序列"""
        if index >= len(animations):
            print(f"  动画序列执行完成")
            return

        if not window or not window.isVisible():
            print(f"  窗口已关闭，停止动画")
            return

        anim = animations[index]
        print(f"  执行动画 {index + 1}/{len(animations)}: {anim.get('comment', '无注释')}")

        # 先执行当前动画（在主线程中直接调用）
        self.execute_single_animation_direct(window, anim)

        # 等待动画完成后再执行下一个
        duration = anim.get('duration', 1000)
        QTimer.singleShot(int(duration) + 50, lambda: self._execute_animation_sequence(window, animations, index + 1))

    def execute_single_animation_direct(self, window, anim):
        """直接执行单个动画 - 使用 QPropertyAnimation 实现平滑过渡"""
        try:
            if not window:
                print(f"  执行单个动画失败: window为空")
                return

            position_type = anim.get('position_type', '绝对位置')
            position = anim.get('position', '0,0')
            duration = anim.get('duration', 1000)
            easing = anim.get('easing', 'linear')

            if 'position_x' in anim and 'position_y' in anim:
                position_x = anim.get('position_x', 0)
                position_y = anim.get('position_y', 0)
                position = f"{position_x},{position_y}"

            x_str, y_str = position.split(',')

            # 根据位置类型解析坐标
            if position_type == '相对位置':
                # 相对位置：百分比浮点数
                target_x = float(x_str.strip())
                target_y = float(y_str.strip())
                # 转换为像素
                screen_width = QApplication.primaryScreen().size().width() if QApplication.primaryScreen() else 1920
                screen_height = QApplication.primaryScreen().size().height() if QApplication.primaryScreen() else 1080
                target_x_px = int((target_x / 100.0) * screen_width)
                target_y_px = int((target_y / 100.0) * screen_height)
                print(f"  相对百分比 {target_x:.2f}%, {target_y:.2f}% -> 像素 ({target_x_px}, {target_y_px})")
                target_x = target_x_px
                target_y = target_y_px
            else:
                # 绝对位置：整数像素
                target_x = int(x_str.strip())
                target_y = int(y_str.strip())

            current_x = window.x()
            current_y = window.y()

            # ===== 获取移动方式和边界限制（从anim中读取） =====
            move_mode = anim.get('move_mode', '相对静止')
            boundary_restrict = anim.get('boundary_restrict', False)

            if position_type == '绝对位置':
                final_x = target_x
                final_y = target_y
            else:
                # 相对位置：基于当前位置移动（注意：此时target_x已经是像素值）
                final_x = current_x + target_x
                final_y = current_y + target_y

            # ===== 应用屏幕边界限制 =====
            if boundary_restrict:
                screen = QApplication.primaryScreen()
                if screen:
                    screen_rect = screen.availableGeometry()
                    window_width = window.width()
                    window_height = window.height()
                    final_x = max(0, min(final_x, screen_rect.width() - window_width))
                    final_y = max(0, min(final_y, screen_rect.height() - window_height))

            print(f"  动画移动: 从 ({current_x}, {current_y}) 到 ({final_x}, {final_y})")
            print(f"  [动画] 时长={duration}ms, 缓动={easing}")

            # 使用 QPropertyAnimation 实现平滑动画
            # 先确保窗口在起始位置
            window.move(current_x, current_y)

            # 创建位置动画
            anim_obj = QPropertyAnimation(window, b"pos")
            anim_obj.setDuration(int(duration))

            # 设置起始和结束位置
            from PyQt5.QtCore import QPoint
            anim_obj.setStartValue(QPoint(current_x, current_y))
            anim_obj.setEndValue(QPoint(final_x, final_y))

            # 设置缓动曲线
            easing_map = {
                'linear': QEasingCurve.Linear,
                'ease_in': QEasingCurve.InQuad,
                'ease_out': QEasingCurve.OutQuad,
                'ease_in_out': QEasingCurve.InOutQuad,
                'ease_in_back': QEasingCurve.InBack,
                'ease_out_back': QEasingCurve.OutBack,
                'ease_in_out_back': QEasingCurve.InOutBack,
                'ease_in_elastic': QEasingCurve.InElastic,
                'ease_out_elastic': QEasingCurve.OutElastic,
                'ease_in_out_elastic': QEasingCurve.InOutElastic,
                'ease_in_bounce': QEasingCurve.InBounce,
                'ease_out_bounce': QEasingCurve.OutBounce,
                'ease_in_out_bounce': QEasingCurve.InOutBounce,
            }
            easing_type = easing_map.get(easing, QEasingCurve.OutQuad)
            anim_obj.setEasingCurve(easing_type)

            # 启动动画
            anim_obj.start()
            print(f"  [动画] QPropertyAnimation 已启动")

            # 保存动画引用防止被回收
            if not hasattr(window, '_animations'):
                window._animations = []
            window._animations.append(anim_obj)
            # 动画完成后自动清理
            anim_obj.finished.connect(lambda: self._cleanup_animation(window, anim_obj))

        except Exception as e:
            print(f"执行单个动画失败: {e}")
            import traceback
            traceback.print_exc()

    def _cleanup_animation(self, window, anim_obj):
        """清理已完成的动画"""
        try:
            if hasattr(window, '_animations') and anim_obj in window._animations:
                window._animations.remove(anim_obj)
        except:
            pass

    def execute_single_animation(self, window, anim):
        """执行单个动画 - 使用 QTimer.singleShot 确保在主线程中执行 move"""
        try:
            if not window:
                print(f"  执行单个动画失败: window为空")
                return

            position_type = anim.get('position_type', '绝对位置')
            position = anim.get('position', '0,0')
            duration = anim.get('duration', 1000)
            easing = anim.get('easing', 'linear')

            if 'position_x' in anim and 'position_y' in anim:
                position_x = anim.get('position_x', 0)
                position_y = anim.get('position_y', 0)
                position = f"{position_x},{position_y}"

            x_str, y_str = position.split(',')
            target_x = int(x_str.strip())
            target_y = int(y_str.strip())

            current_x = window.x()
            current_y = window.y()

            if position_type == '绝对位置':
                final_x = target_x
                final_y = target_y
            else:
                final_x = current_x + target_x
                final_y = current_y + target_y

            screen = QApplication.primaryScreen()
            if screen:
                screen_rect = screen.availableGeometry()
                window_width = window.width()
                window_height = window.height()
                final_x = max(0, min(final_x, screen_rect.width() - window_width))
                final_y = max(0, min(final_y, screen_rect.height() - window_height))

            print(f"  动画: 从 ({current_x}, {current_y}) 到 ({final_x}, {final_y})")
            print(f"  [测试] 将在主线程中调用 window.move({final_x}, {final_y})")

            # 使用 QTimer.singleShot 确保在主线程中执行
            def do_move():
                try:
                    window.move(final_x, final_y)
                    print(f"  [测试] move() 调用完成，窗口实际位置: ({window.x()}, {window.y()})")
                except Exception as e:
                    print(f"  [测试] move() 失败: {e}")

            QTimer.singleShot(0, do_move)

        except Exception as e:
            print(f"执行单个动画失败: {e}")
            import traceback
            traceback.print_exc()

    def animate_window_movement(self, window, start_x, start_y, target_x, target_y, duration, easing):
        """执行窗口位移动画 - 临时版本：直接跳转到目标位置"""
        print(f"  [动画] 开始: ({start_x},{start_y}) -> ({target_x},{target_y}), 时长={duration}ms (临时：直接跳转)")

        if not window:
            print(f"  [动画] 窗口为空，停止")
            return

        # 直接移动到目标位置
        try:
            window.move(target_x, target_y)
            print(f"  [动画] 直接跳转完成: 移动到 ({target_x}, {target_y})")
            print(f"  [动画] 窗口实际位置: ({window.x()}, {window.y()})")
        except Exception as e:
            print(f"  [动画] 移动失败: {e}")

    def apply_easing(self, t, easing):
        """应用缓动函数"""
        if easing == 'linear':
            return t
        elif easing == 'ease_in':
            return t * t
        elif easing == 'ease_out':
            return 1 - (1 - t) * (1 - t)
        elif easing == 'ease_in_out':
            if t < 0.5:
                return 2 * t * t
            else:
                return 1 - math.pow(-2 * t + 2, 2) / 2
        else:
            return t

    def _move_external_window(self, hwnd, x, y, width, height):
        """移动外部窗口（非Qt窗口，如Pygame窗口）"""
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            # SetWindowPos 参数：hWnd, hWndInsertAfter, X, Y, cx, cy, uFlags
            SWP_NOSIZE = 0x0001
            SWP_NOZORDER = 0x0004
            # 只移动位置，不改变大小和Z序
            result = user32.SetWindowPos(
                wintypes.HWND(hwnd),
                None,
                x, y,
                0, 0,
                SWP_NOSIZE | SWP_NOZORDER
            )
            if not result:
                print(f"  [外部窗口] 移动失败，错误码: {ctypes.get_last_error()}")
        except Exception as e:
            print(f"  [外部窗口] 移动异常: {e}")


class GlobalCommandExecutor:
    """全局命令执行器 (PyQt5版本)"""

    def __init__(self, player):
        self.player = player
        self.window_groups = {}
        self.window_classes = {}
        self.animation_executor = WindowAnimationExecutor(self)
        self.pending_animations = []
        self.animation_lock = threading.Lock()

        self.key_map = {}
        self.modifier_map = {}

        # ===== 鼠标按键状态跟踪（用于"按下保持"） =====
        self._mouse_left_held = False
        self._mouse_move_timer = None

        # ===== 镜像克隆编组：跟随模式监听器 =====
        # 结构：{source_group_name: [listener_config, ...]}
        # listener_config 是已经解析好 data 的字典
        self._mirror_clone_listeners = {}
        # ===== 镜像克隆编组映射：target_group → {source_group, rearrange} =====
        # 用途：让克隆组也能应用源组的窗口位移动画（无专属动画时回退源动画）
        self._mirror_clone_group_map = {}
        # 用于生成克隆体唯一类名后缀的全局计数器
        self._mirror_clone_counter = 0

        # 导入 PyQt5 相关类用于 execute_code
        from PyQt5.QtWidgets import (
            QApplication, QMainWindow, QWidget, QLabel, QPushButton,
            QVBoxLayout, QHBoxLayout, QFrame, QMessageBox, QSystemTrayIcon,
            QMenu, QAction, QStyle, QSizePolicy
        )
        from PyQt5.QtCore import (
            Qt, QTimer, QThread, QPoint, QPropertyAnimation,
            QEasingCurve, QParallelAnimationGroup, QAbstractAnimation, QMetaObject,
            Q_ARG
        )
        from PyQt5.QtGui import (
            QPixmap, QImage, QIcon, QPainter, QColor, QFont,
            QMovie, QPainterPath, QRegion
        )

        if sys.platform == 'win32':
            self._init_key_maps()

    def _init_key_maps(self):
        """初始化按键映射"""
        VK_A, VK_B, VK_C, VK_D, VK_E, VK_F, VK_G, VK_H, VK_I, VK_J = range(0x41, 0x4B)
        VK_K, VK_L, VK_M, VK_N, VK_O, VK_P, VK_Q, VK_R, VK_S, VK_T = range(0x4B, 0x55)
        VK_U, VK_V, VK_W, VK_X, VK_Y, VK_Z = range(0x55, 0x5B)
        VK_0, VK_1, VK_2, VK_3, VK_4, VK_5, VK_6, VK_7, VK_8, VK_9 = range(0x30, 0x3A)

        self.key_map = {
            'Enter': win32con.VK_RETURN, 'Escape': win32con.VK_ESCAPE,
            'Tab': win32con.VK_TAB, 'Space': win32con.VK_SPACE,
            'Backspace': win32con.VK_BACK, 'Delete': win32con.VK_DELETE,
            'Insert': win32con.VK_INSERT, 'Home': win32con.VK_HOME,
            'End': win32con.VK_END, 'PageUp': win32con.VK_PRIOR,
            'PageDown': win32con.VK_NEXT, 'Up': win32con.VK_UP,
            'Down': win32con.VK_DOWN, 'Left': win32con.VK_LEFT,
            'Right': win32con.VK_RIGHT,
            'F1': win32con.VK_F1, 'F2': win32con.VK_F2, 'F3': win32con.VK_F3,
            'F4': win32con.VK_F4, 'F5': win32con.VK_F5, 'F6': win32con.VK_F6,
            'F7': win32con.VK_F7, 'F8': win32con.VK_F8, 'F9': win32con.VK_F9,
            'F10': win32con.VK_F10, 'F11': win32con.VK_F11, 'F12': win32con.VK_F12,
            'A': VK_A, 'B': VK_B, 'C': VK_C, 'D': VK_D, 'E': VK_E,
            'F': VK_F, 'G': VK_G, 'H': VK_H, 'I': VK_I, 'J': VK_J,
            'K': VK_K, 'L': VK_L, 'M': VK_M, 'N': VK_N, 'O': VK_O,
            'P': VK_P, 'Q': VK_Q, 'R': VK_R, 'S': VK_S, 'T': VK_T,
            'U': VK_U, 'V': VK_V, 'W': VK_W, 'X': VK_X, 'Y': VK_Y,
            'Z': VK_Z,
            '0': VK_0, '1': VK_1, '2': VK_2, '3': VK_3, '4': VK_4,
            '5': VK_5, '6': VK_6, '7': VK_7, '8': VK_8, '9': VK_9,
        }

        self.modifier_map = {
            'Ctrl': win32con.VK_CONTROL, 'Control': win32con.VK_CONTROL,
            'Alt': win32con.VK_MENU, 'Shift': win32con.VK_SHIFT,
            'Windows': win32con.VK_LWIN,
        }

    def register_window_group(self, window, group_name):
        """注册窗口到编组 - 不再检查可见性，因为窗口即将显示"""
        print(f"  [调试] register_window_group 被调用: group_name='{group_name}', window={window}")
        if not window:
            print(f"  [调试] 窗口无效，跳过注册")
            return

        if not group_name or group_name.strip() == '':
            print(f"  [调试] group_name为空，跳过注册")
            return

        # 不再检查 isVisible()，因为窗口可能尚未显示
        # 直接添加到编组
        if group_name in self.window_groups:
            if window not in self.window_groups[group_name]:
                self.window_groups[group_name].append(window)
                print(
                    f"  [调试] 窗口已添加到现有编组 '{group_name}'，当前共 {len(self.window_groups[group_name])} 个窗口")
            else:
                print(f"  [调试] 窗口已在编组 '{group_name}' 中")
        else:
            self.window_groups[group_name] = [window]
            print(f"  [调试] 创建新编组 '{group_name}'，添加第一个窗口")

    def register_window_class(self, window, class_name):
        """注册窗口类名"""
        print(f"  [调试] register_window_class 被调用: class_name='{class_name}', window={window}")
        if not class_name or class_name.strip() == '':
            print(f"  [调试] class_name为空，跳过注册")
            return
        if class_name not in self.window_classes:
            self.window_classes[class_name] = []
        if window not in self.window_classes[class_name]:
            self.window_classes[class_name].append(window)
            print(f"  [调试] 窗口已注册到类 '{class_name}'")
        else:
            print(f"  [调试] 窗口已在类 '{class_name}' 中")

    def remove_window(self, window):
        """从所有编组和类名中移除窗口"""
        # ===== PR 剪辑思维：从所有动画轨道退订 =====
        try:
            _player = getattr(self, 'player', None)
            if _player is not None:
                _track_runtime = getattr(_player, 'animation_track_runtime', None)
                if _track_runtime is not None:
                    _track_runtime.unsubscribe_window(window)
        except Exception:
            pass
        # ===== 新增：移除窗口前检查是否有类名配置（用于脱壳模式） =====
        class_name = None
        if hasattr(window, '_class_name'):
            class_name = window._class_name
        elif hasattr(window, 'window_class'):
            class_name = window.window_class

        for group_name, windows in list(self.window_groups.items()):
            if window in windows:
                windows.remove(window)
                if not windows:
                    del self.window_groups[group_name]

        for cls_name, windows in list(self.window_classes.items()):
            if window in windows:
                windows.remove(window)
                if not windows:
                    del self.window_classes[cls_name]

        # ===== 新增：脱壳模式 - 几何信息已在动画方法中保存到缓存 =====
        # 注意：实际的几何信息保存发生在 _save_geometry_for_shell_mode 中
        # 这里只负责清理窗口引用，不删除缓存（保留给后续引用）
        if class_name:
            # 如果该类名没有实际窗口了，但缓存中存在，说明是脱壳模式
            # 缓存由 _save_geometry_for_shell_mode 管理，这里不删除
            pass

    def execute_command(self, command_str):
        """执行全局命令"""
        print(f"执行全局命令: '{command_str}'")

        try:
            if ':' in command_str:
                cmd_type, params = command_str.split(':', 1)
            else:
                cmd_type = command_str
                params = ""

            cmd_type = cmd_type.strip()
            params = params.strip()

            if cmd_type == 'exit_program':
                self.execute_exit_program()
            elif cmd_type == 'close_all_popups':
                self.execute_close_all_popups(params)
            elif cmd_type == 'close_group_popups':
                self.execute_close_group_popups(params)
            elif cmd_type == 'close_class_popups':
                self.execute_close_class_popups(params)
            elif cmd_type == 'focus_window':
                self.execute_focus_window(params)
            elif cmd_type == 'show_desktop':
                self.execute_show_desktop()
            elif cmd_type == 'start_menu':
                self.execute_start_menu()
            elif cmd_type == 'mouse_move':
                self.execute_mouse_move(params)
            elif cmd_type == 'simulate_keypress':
                self.execute_simulate_keypress(params)
            elif cmd_type == 'type_text':
                self.execute_type_text(params)
            elif cmd_type == 'set_wallpaper':
                self.execute_set_wallpaper(params)
            elif cmd_type == 'custom_cmd':
                self.execute_custom_cmd(params)
            elif cmd_type == 'window_animation':
                self.animation_executor.execute_window_animation(params)
            elif cmd_type == 'array_transform':
                self.execute_array_transform(params)
            elif cmd_type == 'close_video':
                self.execute_close_video(params)
            elif cmd_type == 'execute_code':
                self.execute_code(params)
            elif cmd_type == 'mirror_clone_group':
                self.execute_mirror_clone_group(params)
            else:
                print(f"未知命令类型: {cmd_type}")

        except Exception as e:
            print(f"执行命令失败: {e}")

    def execute_exit_program(self):
        """退出程序"""
        print("执行命令: 退出程序")
        if self.player:
            threading.Thread(target=self.player.exit_program, daemon=True).start()

    def execute_close_all_popups(self, params):
        """关闭所有弹窗 - 在主线程中执行，避免卡死"""
        print(f"执行命令: 关闭所有弹窗, 参数: {params}")

        # ===== 先结束本进程启动的视频/壁纸 mpv 子进程（不杀音频 mpv，让背景音乐继续） =====
        try:
            self._kill_all_mpv_processes(include_audio=False)
        except Exception as _e:
            print(f"  [关闭所有弹窗] 清理 mpv 进程失败: {_e}")

        # 使用 QTimer.singleShot 在主线程中执行关闭操作
        from functools import partial
        QTimer.singleShot(0, partial(self._do_close_all_popups, params))
    def _kill_all_mpv_processes(self, include_audio=True):
        """结束本程序启动的所有 mpv 相关子进程（异步版，避免主线程卡顿）"""
        if sys.platform != 'win32':
            return

        print(f"  [mpv清理] ========== 派发后台清理所有 mpv 子进程 (include_audio={include_audio}) ==========")

        _audio_pid_to_skip = None
        if not include_audio:
            _ap_pre = getattr(self.player, '_audio_mpv_process', None)
            if _ap_pre is not None:
                try:
                    _audio_pid_to_skip = _ap_pre.pid
                except Exception:
                    _audio_pid_to_skip = None

        procs = []
        _vp = getattr(self.player, 'video_player_process', None)
        if _vp is not None:
            procs.append(('视频框主进程', _vp))

        try:
            for _cls, _info in list(getattr(self.player, '_video_window_classes', {}).items()):
                if isinstance(_info, dict):
                    _p = _info.get('process')
                    if _p is not None and _p not in [_x[1] for _x in procs]:
                        procs.append((f'视频框[{_cls}]', _p))
        except Exception:
            pass

        if include_audio:
            _ap = getattr(self.player, '_audio_mpv_process', None)
            if _ap is not None:
                procs.append(('音频mpv', _ap))

        _wp = getattr(self.player, '_mpv_wallpaper_process', None)
        if _wp is not None:
            procs.append(('mpv壁纸', _wp))

        # 立刻清空引用（这样主线程后续逻辑不会受阻塞影响）
        self.player.video_player_process = None
        try:
            self.player._video_window_classes.clear()
        except Exception:
            pass
        if include_audio:
            self.player._audio_mpv_process = None
            self.player._audio_mpv_ipc_pipe = None
        self.player._mpv_wallpaper_process = None

        def _async_kill():
            for _name, _proc in procs:
                try:
                    if _proc is None:
                        continue
                    if _proc.poll() is not None:
                        continue
                    try:
                        _proc.terminate()
                        _proc.wait(timeout=0.5)
                    except subprocess.TimeoutExpired:
                        try:
                            _proc.kill()
                        except Exception:
                            pass
                    except Exception:
                        try:
                            _proc.kill()
                        except Exception:
                            pass
                except Exception:
                    pass

            try:
                my_pid = os.getpid()
                result = subprocess.run(
                    ['wmic', 'process', 'where',
                     f"(ParentProcessId={my_pid}) and (Name like '%mpv%')",
                     'get', 'ProcessId'],
                    capture_output=True, text=True, timeout=5,
                    creationflags=subprocess.CREATE_NO_WINDOW
                )
                if result.stdout:
                    for line in result.stdout.splitlines():
                        line = line.strip()
                        if line.isdigit():
                            _pid = int(line)
                            if _audio_pid_to_skip is not None and _pid == _audio_pid_to_skip:
                                continue
                            try:
                                subprocess.run(
                                    ['taskkill', '/F', '/PID', str(_pid)],
                                    capture_output=True, timeout=3,
                                    creationflags=subprocess.CREATE_NO_WINDOW
                                )
                            except Exception:
                                pass
            except Exception:
                pass
            print("  [mpv清理] ========== 后台 mpv 子进程清理完成 ==========")

        import threading
        threading.Thread(target=_async_kill, daemon=True).start()

    def _do_close_all_popups(self, params):
        """实际执行关闭所有弹窗（在主线程中执行）"""
        print(f"  [主线程] 开始关闭所有弹窗")

        sequential = True
        if params:
            for param in params.split(':'):
                if '=' in param:
                    key, value = param.split('=', 1)
                    if key.strip() == 'sequential':
                        sequential = value.strip().lower() in ['true', 'yes', '1', 't']

        # 关闭视频播放器（不杀音频 mpv，避免"关闭所有弹窗"把背景音乐也停了）
        if self.player:
            print("  关闭所有视频播放器（保留音频 mpv）")
            self.player.stop_video_player(include_audio=False)

        # 废弃了同步扫描所有 python.exe 的逻辑，大幅提高关闭响应速度
        pass

        # 清理视频窗口注册信息
        video_classes = getattr(self.player, '_video_window_classes', {})
        for class_name in list(video_classes.keys()):
            del video_classes[class_name]
        for class_name in list(self.player.named_windows.keys()):
            if hasattr(self.player.named_windows[class_name], '_is_video_window'):
                del self.player.named_windows[class_name]

        # 收集所有需要关闭的窗口（先收集再关闭，避免迭代中修改）
        popups = []
        # 1. 从 current_windows 收集
        for window in self.player.current_windows[:]:
            if window is not self.player:
                popups.append(window)
        # 2. 从 named_windows 收集视频占位符
        for class_name, window in list(self.player.named_windows.items()):
            if hasattr(window, '_is_video_window') and window._is_video_window:
                if window not in popups:
                    popups.append(window)
                    print(f"  添加视频占位符到关闭列表: {class_name}")
        # 3. 从 findChildren 收集 Qt 弹窗
        for widget in self.player.findChildren(QWidget):
            if widget is self.player:
                continue
            if not (widget.windowFlags() & Qt.Window):
                continue
            if widget not in popups:
                try:
                    if widget.isVisible():
                        popups.append(widget)
                except:
                    popups.append(widget)

        print(f"  找到 {len(popups)} 个弹窗/占位符需要关闭")

        # 关闭所有窗口
        closed_count = 0
        for popup in popups:
            try:
                # 检查窗口是否还存在
                try:
                    if hasattr(popup, 'isVisible') and not popup.isVisible():
                        continue
                except:
                    pass

                # 视频占位符
                if hasattr(popup, '_is_video_window') and popup._is_video_window:
                    print(f"  跳过视频占位符（已处理）")
                    continue

                # 模类窗口 (QMainWindow)
                if isinstance(popup, QMainWindow) or hasattr(popup, '_is_class_window'):
                    try:
                        popup.close()
                        closed_count += 1
                        print(f"  关闭模类窗口")
                        continue
                    except:
                        pass

                # 常规 Qt 窗口
                if hasattr(popup, 'close'):
                    print(f"  [调试] 处理 Qt 窗口: {popup}, 类型: {type(popup).__name__}")
                    # ===== 关键修复：优先调用 close_window() 方法 =====
                    if hasattr(popup, 'close_window'):
                        try:
                            print(f"  [调试] 【对了】 调用 close_window() 关闭窗口（带出场动画）")
                            popup.close_window()
                            closed_count += 1
                            continue
                        except Exception as e:
                            print(f"  [调试] close_window() 失败: {e}")
                    else:
                        print(f"  [调试] 【警告】 窗口没有 close_window 方法")
                    # 如果有退出动画，播放动画
                    if hasattr(popup, '_has_animation') and popup._has_animation:
                        if hasattr(popup, '_play_exit_animation'):
                            try:
                                print(f"  [调试] 播放旧版退出动画")
                                popup._play_exit_animation()
                                closed_count += 1
                                continue
                            except Exception as anim_e:
                                print(f"  动画播放异常: {anim_e}")
                    print(f"  [调试] 直接调用 close()")
                    try:
                        popup.close()
                        closed_count += 1
                        print(f"  关闭 Qt 窗口")
                    except Exception as close_e:
                        print(f"  关闭窗口异常: {close_e}")
            except Exception as e:
                print(f"  处理窗口异常: {e}")

        # 清理所有引用
        self.player.current_windows.clear()
        self.window_groups.clear()
        self.window_classes.clear()
        self.player.named_windows.clear()

        # 强制处理事件，确保窗口真正关闭
        QApplication.processEvents()

        print(f"  所有窗口已关闭，共关闭 {closed_count} 个窗口，清理完成")

    def execute_close_group_popups(self, params):
        """关闭编组内的弹窗 - 修复主线程阻塞问题，使用 QTimer 在主线程中顺序关闭"""
        print(f"执行命令: 关闭编组弹窗, 参数: {params}")

        group_name = ""
        sequential = True

        if params:
            for param in params.split(':'):
                if '=' in param:
                    key, value = param.split('=', 1)
                    key = key.strip()
                    value = value.strip()
                    if key == 'group':
                        group_name = value
                    elif key == 'sequential':
                        sequential = value.lower() in ['true', 'yes', '1', 't']

        if not group_name:
            return

        if group_name not in self.window_groups:
            return

        popups = list(self.window_groups[group_name])  # 复制一份
        popup_index = 0
        total = len(popups)

        # 定义关闭单个窗口的函数，返回是否继续
        def close_one_popup():
            nonlocal popup_index
            if popup_index >= total:
                # 全部关闭完成，清理编组
                if group_name in self.window_groups:
                    # 过滤掉仍可见的窗口（如果有残留）
                    self.window_groups[group_name] = [
                        w for w in self.window_groups[group_name]
                        if (hasattr(w, '_is_video_window') and w._is_video_window) or
                           (hasattr(w, 'isVisible') and w.isVisible())
                    ]
                    if not self.window_groups[group_name]:
                        del self.window_groups[group_name]
                print(f"  编组 '{group_name}' 全部窗口已关闭")
                return

            popup = popups[popup_index]
            popup_index += 1
            try:
                print(f"  [调试] 处理窗口 {popup_index}/{total}: {popup}")
                print(f"  [调试] 窗口类型: {type(popup).__name__}")
                print(f"  [调试] 是否有 close_window 属性: {hasattr(popup, 'close_window')}")

                # 视频占位符处理
                if hasattr(popup, '_is_video_window') and popup._is_video_window:
                    class_name = getattr(popup, '_class_name', None)
                    if class_name:
                        print(f"  关闭视频窗口 (编组 {group_name}): {class_name}")
                        if self.player:
                            video_classes = getattr(self.player, '_video_window_classes', {})
                            proc = video_classes.get(class_name, {}).get('process')
                            if proc and proc.poll() is None:
                                try:
                                    proc.terminate()
                                    proc.wait(timeout=1)
                                except:
                                    try:
                                        proc.kill()
                                    except:
                                        pass
                            if class_name in video_classes:
                                del video_classes[class_name]
                            if class_name in self.player.named_windows:
                                del self.player.named_windows[class_name]
                    # 视频窗口关闭后，继续下一个
                else:
                    # 常规 Qt 窗口
                    if popup.isVisible():
                        if hasattr(popup, 'close_window'):
                            print(f"  [调试] 【对了】 调用 close_window() 关闭窗口（带出场动画）")
                            popup.close_window()
                        else:
                            if hasattr(popup, '_has_animation') and popup._has_animation:
                                if hasattr(popup, '_play_exit_animation'):
                                    print(f"  [调试] 播放旧版退出动画")
                                    popup._play_exit_animation()
                            else:
                                print(f"  [调试] 直接调用 close()")
                                popup.close()
                    else:
                        print(f"  [调试] 窗口不可见，跳过")
            except Exception as e:
                print(f"  关闭窗口异常: {e}")
                import traceback
                traceback.print_exc()

            # 安排下一个窗口的关闭
            if sequential:
                # 延迟 0.4 秒后关闭下一个，避免阻塞主线程
                QTimer.singleShot(400, close_one_popup)
            else:
                # 非顺序，立即处理下一个（但可能会阻塞，所以还是使用 QTimer，间隔 0 或很小）
                QTimer.singleShot(0, close_one_popup)

        # 开始关闭第一个窗口
        QTimer.singleShot(0, close_one_popup)

    def execute_close_class_popups(self, params):
        """关闭某类名的弹窗（也支持指定第三方窗口模式）"""
        print(f"执行命令: 关闭弹窗, 参数: {params}")

        class_name = ""
        sequential = True
        mode = "class"
        win_class = ""
        win_handle = ""
        win_title = ""

        if params:
            for param in params.split(':'):
                if '=' in param:
                    key, value = param.split('=', 1)
                    key = key.strip()
                    value = value.strip()
                    if key == 'class':
                        class_name = value
                    elif key == 'sequential':
                        sequential = value.lower() in ['true', 'yes', '1', 't']
                    elif key == 'mode':
                        mode = value
                    elif key == 'win_class':
                        win_class = value
                    elif key == 'win_handle':
                        win_handle = value
                    elif key == 'win_title':
                        # 反转义
                        win_title = value.replace("\u003B", ";").replace("\u003A", ":")

        # ===== 分支1：指定第三方窗口（先 WM_CLOSE，1秒未关则强制结束）=====
        if mode == "window":
            if not win_class and not win_handle and not win_title:
                print(f"  未指定第三方窗口信息")
                return
            self._close_external_window_sync(win_class, win_handle, win_title)
            return

        # ===== 分支2：按类名关闭（原有逻辑）=====
        if not class_name:
            print(f"  未指定类名")
            return

        print(f"  目标类名: '{class_name}'")
        print(f"  [调试] self.window_classes 内容: {list(self.window_classes.keys())}")
        print(f"  [调试] self.player.named_windows 内容: {list(self.player.named_windows.keys())}")
        print(f"  [调试] self.player.current_windows 数量: {len(self.player.current_windows)}")

        # ===== 方案1：直接从 named_windows 中查找 =====
        if class_name in self.player.named_windows:
            window = self.player.named_windows[class_name]
            print(f"  [调试] 从 named_windows 找到窗口: {window}, 类型: {type(window).__name__}")

            # 检查是否为视频窗口
            if hasattr(window, '_is_video_window') and window._is_video_window:
                print(f"  检测到视频窗口: {class_name}")
                video_classes = getattr(self.player, '_video_window_classes', {})
                pid_to_kill = None
                if class_name in video_classes:
                    pid_to_kill = video_classes[class_name].get('pid')
                if pid_to_kill and sys.platform == 'win32':
                    print(f"  使用 taskkill 结束 PID: {pid_to_kill}")
                    try:
                        subprocess.run(['taskkill', '/F', '/PID', str(pid_to_kill)], capture_output=True, timeout=3)
                    except Exception as e:
                        print(f"  taskkill 失败: {e}")
                if class_name in self.player.named_windows:
                    del self.player.named_windows[class_name]
                if class_name in video_classes:
                    del video_classes[class_name]
                print(f"  视频窗口已关闭: {class_name}")
                return

            # ===== 普通窗口：调用 close_window =====
            if hasattr(window, 'close_window'):
                print(f"  [调试] 【对了】 调用 close_window() 关闭窗口（带出场动画）")
                window.close_window()
                return
            else:
                print(f"  [调试] 【警告】 窗口没有 close_window 方法，尝试 close()")
                if hasattr(window, 'close'):
                    window.close()
                return

        # ===== 方案2：从 window_classes 中查找 =====
        if class_name in self.window_classes:
            print(f"  [调试] 从 window_classes 找到 '{class_name}'")
            popups = self.window_classes[class_name].copy()
            print(f"  关闭类名弹窗: {class_name} (共{len(popups)}个窗口)")

            def close_class_sequentially():
                for popup in popups:
                    try:
                        if hasattr(popup, '_is_video_window') and popup._is_video_window:
                            continue
                        if hasattr(popup, 'isVisible') and popup.isVisible():
                            if hasattr(popup, 'close_window'):
                                print(f"  [调试] 【对了】 调用 close_window()")
                                popup.close_window()
                                if sequential:
                                    time.sleep(0.4)
                                continue
                            if hasattr(popup, 'close'):
                                popup.close()
                                if sequential:
                                    time.sleep(0.4)
                    except Exception as e:
                        print(f"  关闭窗口异常: {e}")

                if class_name in self.window_classes:
                    self.window_classes[class_name] = []
                    del self.window_classes[class_name]

            if sequential:
                threading.Thread(target=close_class_sequentially, daemon=True).start()
            else:
                close_class_sequentially()
            return

        # ===== 方案3：从 current_windows 中查找 =====
        print(f"  [调试] 尝试从 current_windows 中查找匹配的窗口...")
        for window in self.player.current_windows[:]:
            if hasattr(window, 'window_class') and window.window_class == class_name:
                print(f"  [调试] 从 current_windows 找到窗口: {window}")
                if hasattr(window, 'close_window'):
                    print(f"  [调试] 【对了】 调用 close_window()")
                    window.close_window()
                    return
                elif hasattr(window, 'close'):
                    window.close()
                    return

        # ===== 最后：检查视频窗口 =====
        video_classes = getattr(self.player, '_video_window_classes', {})
        if class_name in video_classes:
            print(f"  检测到视频窗口: {class_name}")
            pid_to_kill = video_classes[class_name].get('pid')
            if pid_to_kill and sys.platform == 'win32':
                try:
                    subprocess.run(['taskkill', '/F', '/PID', str(pid_to_kill)], capture_output=True, timeout=3)
                except Exception as e:
                    print(f"  taskkill 失败: {e}")
            if class_name in self.player.named_windows:
                del self.player.named_windows[class_name]
            if class_name in video_classes:
                del video_classes[class_name]
            print(f"  视频窗口已关闭: {class_name}")
            return

        print(f"  [调试] 【错了】 未找到窗口类: {class_name}")

    def execute_focus_window(self, params):
        """执行命令: 获取焦点与置顶"""
        print(f"执行命令: 获取焦点与置顶, 参数: {params}")

        if sys.platform != 'win32':
            print("  仅支持 Windows 平台")
            return

        try:
            # ===== 解析参数 =====
            mode = "class"
            class_name = ""
            win_class = ""
            win_handle = ""
            win_title = ""
            topmost = True

            for seg in params.split(":"):
                if "=" in seg:
                    k, v = seg.split("=", 1)
                    k = k.strip()
                    v = v.strip()
                    if k == "mode":
                        mode = v
                    elif k == "class":
                        class_name = v
                    elif k == "win_class":
                        win_class = v
                    elif k == "win_handle":
                        win_handle = v
                    elif k == "win_title":
                        win_title = v.replace("\u003B", ";").replace("\u003A", ":")
                    elif k == "topmost":
                        topmost = (v.lower() == "true")

            # ===== 找到目标窗口句柄 =====
            target_hwnd = None

            if mode == "window":
                # ---- 第三方窗口：直接用 _find_target_window 拿句柄 ----
                target_hwnd = self._find_target_window(win_class, win_handle, win_title)
                if not target_hwnd:
                    print(f"  【错了】 找不到目标窗口: class='{win_class}', "
                          f"handle='{win_handle}', title='{win_title}'")
                    return
            else:
                # ---- 按类名：从 window_classes 或 named_windows 里找 ----
                # 优先 named_windows
                if class_name in self.player.named_windows:
                    win_obj = self.player.named_windows[class_name]
                    try:
                        target_hwnd = int(win_obj.winId())
                    except Exception:
                        target_hwnd = None

                # 其次 window_classes
                if not target_hwnd and class_name in self.window_classes:
                    for w in self.window_classes[class_name]:
                        try:
                            target_hwnd = int(w.winId())
                            break
                        except Exception:
                            continue

                # 最后从 current_windows 里找
                if not target_hwnd:
                    for w in self.player.current_windows:
                        if hasattr(w, 'window_class') and w.window_class == class_name:
                            try:
                                target_hwnd = int(w.winId())
                                break
                            except Exception:
                                continue

                if not target_hwnd:
                    print(f"  【错了】 找不到类名窗口: '{class_name}'")
                    return

            # ===== 激活窗口（获取焦点）=====
            try:
                import win32gui
                import win32con

                # 先还原窗口（如果最小化了）
                try:
                    win32gui.ShowWindow(target_hwnd, win32con.SW_RESTORE)
                except Exception:
                    pass

                # 尝试激活
                activated = False
                try:
                    win32gui.SetForegroundWindow(target_hwnd)
                    activated = True
                    print(f"  【对了】 已激活窗口 (hwnd=0x{target_hwnd:08X})")
                except Exception as e:
                    print(f"  【警告】 SetForegroundWindow 失败: {e}，尝试 BringWindowToTop")
                    try:
                        win32gui.BringWindowToTop(target_hwnd)
                        activated = True
                        print(f"  【对了】 已置前窗口 (hwnd=0x{target_hwnd:08X})")
                    except Exception as e2:
                        print(f"  【错了】 BringWindowToTop 也失败: {e2}")

                # ===== 置顶 / 取消置顶（topmost=True 置顶；topmost=False 取消置顶）=====
                try:
                    SWP_NOMOVE = 0x0002
                    SWP_NOSIZE = 0x0001
                    SWP_NOACTIVATE = 0x0010
                    _insert_after = win32con.HWND_TOPMOST if topmost else win32con.HWND_NOTOPMOST
                    win32gui.SetWindowPos(
                        target_hwnd, _insert_after,
                        0, 0, 0, 0,
                        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
                    )
                    if topmost:
                        print(f"  【对了】 已置顶窗口 (hwnd=0x{target_hwnd:08X})")
                    else:
                        print(f"  【对了】 已取消置顶窗口 (hwnd=0x{target_hwnd:08X})")
                except Exception as e:
                    print(f"  【警告】 SetWindowPos 置顶/取消置顶失败: {e}")

            except ImportError:
                print("  【错了】 缺少 win32gui 模块，无法执行窗口操作")
                return

        except Exception as e:
            print(f"获取焦点与置顶失败: {e}")
            import traceback
            traceback.print_exc()

    def execute_show_desktop(self):
        """显示桌面 - 参考 runCZE.py 中 execute_start_menu 的原理"""
        if sys.platform != 'win32':
            print("仅支持Windows系统")
            return

        try:
            from ctypes import wintypes
            user32 = ctypes.windll.user32

            MOUSEEVENTF_LEFTDOWN = 0x0002
            MOUSEEVENTF_LEFTUP = 0x0004

            class POINT(ctypes.Structure):
                _fields_ = [('x', ctypes.c_long), ('y', ctypes.c_long)]

            # ---------- 缓存变量 ----------
            _SCREEN_WIDTH = 0
            _SCREEN_HEIGHT = 0
            _TASKBAR_HWND = None
            _TASKBAR_RECT = None
            _TASKBAR_EDGE = None  # 'bottom', 'top', 'left', 'right'

            def get_cursor_pos():
                pt = POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                return pt.x, pt.y

            def set_cursor_pos(x, y):
                return user32.SetCursorPos(x, y)

            def mouse_click():
                user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
                user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)

            def get_screen_size():
                nonlocal _SCREEN_WIDTH, _SCREEN_HEIGHT
                if _SCREEN_WIDTH == 0:
                    _SCREEN_WIDTH = user32.GetSystemMetrics(0)
                    _SCREEN_HEIGHT = user32.GetSystemMetrics(1)
                return _SCREEN_WIDTH, _SCREEN_HEIGHT

            def find_taskbar():
                nonlocal _TASKBAR_HWND
                if _TASKBAR_HWND is None:
                    _TASKBAR_HWND = user32.FindWindowW("Shell_TrayWnd", None)
                return _TASKBAR_HWND

            def get_taskbar_edge():
                """获取任务栏所在边缘（带缓存）"""
                nonlocal _TASKBAR_EDGE, _TASKBAR_RECT

                if _TASKBAR_EDGE is not None:
                    return _TASKBAR_EDGE

                hwnd_taskbar = find_taskbar()
                if not hwnd_taskbar:
                    return 'bottom'

                rect = wintypes.RECT()
                if not user32.GetWindowRect(hwnd_taskbar, ctypes.byref(rect)):
                    return 'bottom'

                _TASKBAR_RECT = (rect.left, rect.top, rect.right, rect.bottom)
                left, top, right, bottom = _TASKBAR_RECT
                screen_w, screen_h = get_screen_size()

                if bottom >= screen_h - 2 and right - left > 100:
                    _TASKBAR_EDGE = 'bottom'
                elif top <= 2 and right - left > 100:
                    _TASKBAR_EDGE = 'top'
                elif left <= 2 and bottom - top > 100:
                    _TASKBAR_EDGE = 'left'
                elif right >= screen_w - 2 and bottom - top > 100:
                    _TASKBAR_EDGE = 'right'
                else:
                    _TASKBAR_EDGE = 'bottom'

                return _TASKBAR_EDGE

            def show_taskbar():
                """唤出任务栏（自动隐藏时需要）- 完全参考 runCZE.py"""
                screen_w, screen_h = get_screen_size()
                edge = get_taskbar_edge()

                if edge == 'bottom':
                    set_cursor_pos(screen_w // 2, screen_h - 1)
                    time.sleep(0.08)
                    set_cursor_pos(screen_w // 2 + 30, screen_h - 1)
                    time.sleep(0.05)
                elif edge == 'top':
                    set_cursor_pos(screen_w // 2, 0)
                    time.sleep(0.08)
                    set_cursor_pos(screen_w // 2 + 30, 0)
                    time.sleep(0.05)
                elif edge == 'left':
                    set_cursor_pos(0, screen_h // 2)
                    time.sleep(0.08)
                    set_cursor_pos(0, screen_h // 2 + 30)
                    time.sleep(0.05)
                elif edge == 'right':
                    set_cursor_pos(screen_w - 1, screen_h // 2)
                    time.sleep(0.08)
                    set_cursor_pos(screen_w - 1, screen_h // 2 + 30)
                    time.sleep(0.05)

            # 记录原始鼠标位置
            orig_x, orig_y = get_cursor_pos()

            try:
                # 获取任务栏
                hwnd_taskbar = find_taskbar()
                if not hwnd_taskbar:
                    print("  未找到任务栏")
                    return

                # ===== 关键：先唤出任务栏（自动隐藏时） =====
                show_taskbar()

                # 获取任务栏边缘
                edge = get_taskbar_edge()

                # 获取屏幕尺寸
                screen_w, screen_h = get_screen_size()

                # 获取任务栏矩形
                rect = wintypes.RECT()
                if not user32.GetWindowRect(hwnd_taskbar, ctypes.byref(rect)):
                    print("  获取任务栏位置失败")
                    return

                left, top, right, bottom = rect.left, rect.top, rect.right, rect.bottom

                # ===== 根据任务栏位置计算"显示桌面"按钮位置（最边角） =====
                if edge == 'bottom':
                    x = right - 1
                    y = bottom - 1
                elif edge == 'top':
                    x = right - 1
                    y = top + 1
                elif edge == 'left':
                    x = left + 1
                    y = bottom - 1
                elif edge == 'right':
                    x = right - 1
                    y = bottom - 1
                else:
                    x = screen_w - 1
                    y = screen_h - 1

                print(f"  点击位置: ({x}, {y}), 任务栏位置: {edge}")

                # 移动到点击位置
                set_cursor_pos(x, y)
                time.sleep(0.02)

                # 点击显示桌面按钮
                mouse_click()

                print("  已显示桌面")

            finally:
                # 恢复鼠标位置
                set_cursor_pos(orig_x, orig_y)

        except Exception as e:
            print(f"显示桌面失败: {e}")
            import traceback
            traceback.print_exc()

    def execute_start_menu(self):
        """打开开始菜单（极速版 - 支持任务栏任意位置）"""
        print("执行命令: 打开开始菜单")

        if sys.platform != 'win32':
            return

        try:
            # 导入所需模块
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32

            MOUSEEVENTF_LEFTDOWN = 0x0002
            MOUSEEVENTF_LEFTUP = 0x0004

            class POINT(ctypes.Structure):
                _fields_ = [('x', ctypes.c_long), ('y', ctypes.c_long)]

            # ---------- 缓存变量 ----------
            _SCREEN_WIDTH = 0
            _SCREEN_HEIGHT = 0
            _TASKBAR_HWND = None
            _START_BUTTON_RECT = None
            _TASKBAR_RECT = None
            _TASKBAR_EDGE = None  # 'bottom', 'top', 'left', 'right'

            def get_cursor_pos():
                pt = POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                return pt.x, pt.y

            def set_cursor_pos(x, y):
                return user32.SetCursorPos(x, y)

            def mouse_click():
                user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
                user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)

            def get_screen_size():
                nonlocal _SCREEN_WIDTH, _SCREEN_HEIGHT
                if _SCREEN_WIDTH == 0:
                    _SCREEN_WIDTH = user32.GetSystemMetrics(0)
                    _SCREEN_HEIGHT = user32.GetSystemMetrics(1)
                return _SCREEN_WIDTH, _SCREEN_HEIGHT

            def find_taskbar():
                nonlocal _TASKBAR_HWND
                if _TASKBAR_HWND is None:
                    _TASKBAR_HWND = user32.FindWindowW("Shell_TrayWnd", None)
                return _TASKBAR_HWND

            def get_taskbar_edge():
                """获取任务栏所在边缘（带缓存）"""
                nonlocal _TASKBAR_EDGE, _TASKBAR_RECT

                if _TASKBAR_EDGE is not None:
                    return _TASKBAR_EDGE

                hwnd_taskbar = find_taskbar()
                if not hwnd_taskbar:
                    return 'bottom'

                rect = wintypes.RECT()
                if not user32.GetWindowRect(hwnd_taskbar, ctypes.byref(rect)):
                    return 'bottom'

                _TASKBAR_RECT = (rect.left, rect.top, rect.right, rect.bottom)
                left, top, right, bottom = _TASKBAR_RECT
                screen_w, screen_h = get_screen_size()

                if bottom >= screen_h - 2 and right - left > 100:
                    _TASKBAR_EDGE = 'bottom'
                elif top <= 2 and right - left > 100:
                    _TASKBAR_EDGE = 'top'
                elif left <= 2 and bottom - top > 100:
                    _TASKBAR_EDGE = 'left'
                elif right >= screen_w - 2 and bottom - top > 100:
                    _TASKBAR_EDGE = 'right'
                else:
                    _TASKBAR_EDGE = 'bottom'

                return _TASKBAR_EDGE

            def show_taskbar():
                """唤出任务栏（自动隐藏时需要）- 支持任务栏在任意位置"""
                screen_w, screen_h = get_screen_size()
                edge = get_taskbar_edge()

                if edge == 'bottom':
                    set_cursor_pos(screen_w // 2, screen_h - 1)
                    time.sleep(0.08)
                    set_cursor_pos(screen_w // 2 + 30, screen_h - 1)
                    time.sleep(0.05)
                elif edge == 'top':
                    set_cursor_pos(screen_w // 2, 0)
                    time.sleep(0.08)
                    set_cursor_pos(screen_w // 2 + 30, 0)
                    time.sleep(0.05)
                elif edge == 'left':
                    set_cursor_pos(0, screen_h // 2)
                    time.sleep(0.08)
                    set_cursor_pos(0, screen_h // 2 + 30)
                    time.sleep(0.05)
                elif edge == 'right':
                    set_cursor_pos(screen_w - 1, screen_h // 2)
                    time.sleep(0.08)
                    set_cursor_pos(screen_w - 1, screen_h // 2 + 30)
                    time.sleep(0.05)

            def get_start_button_rect():
                """获取开始按钮位置（带缓存）"""
                nonlocal _START_BUTTON_RECT

                if _START_BUTTON_RECT is not None:
                    return _START_BUTTON_RECT

                hwnd_taskbar = find_taskbar()
                if not hwnd_taskbar:
                    return None

                hwnd_start = user32.FindWindowExW(hwnd_taskbar, None, "Start", None)
                if not hwnd_start:
                    hwnd_start = user32.FindWindowExW(hwnd_taskbar, None, "Button", None)

                if not hwnd_start:
                    return None

                rect = wintypes.RECT()
                if user32.GetWindowRect(hwnd_start, ctypes.byref(rect)):
                    _START_BUTTON_RECT = (rect.left, rect.top, rect.right, rect.bottom)
                    return _START_BUTTON_RECT

                return None

            # 记录原始鼠标位置
            orig_x, orig_y = get_cursor_pos()

            try:
                # 获取开始按钮位置
                rect = get_start_button_rect()
                if not rect:
                    print("  未找到开始按钮")
                    return

                # 唤出任务栏（处理自动隐藏情况）
                show_taskbar()

                # 计算点击位置
                left, top, right, bottom = rect
                x = (left + right) // 2
                y = (top + bottom) // 2

                # 点击开始按钮
                set_cursor_pos(x, y)
                mouse_click()
                print("  已打开开始菜单")

            finally:
                # 恢复鼠标位置
                set_cursor_pos(orig_x, orig_y)

        except Exception as e:
            print(f"打开开始菜单失败: {e}")

    def execute_mouse_move(self, params):
        """鼠标移动 - 支持屏幕坐标 / 相对鼠标位置 / 移动到指定窗口"""
        print(f"执行命令: 鼠标移动, 参数: {params}")

        if sys.platform != 'win32':
            return

        try:
            # ========== 1. 解析所有参数 ==========
            x = 0
            y = 0
            origin_relative = False
            target_window = False
            target_class = ""
            target_handle = ""
            target_title = ""
            start_event = "none"
            end_event = "none"
            easing_code = "ease_in_out"   # 默认缓入缓出，与主程序保持一致

            segments = params.split(";")
            for seg in segments:
                seg = seg.strip()
                if not seg:
                    continue
                # 坐标格式："x,y"（含逗号且不含等号）
                if ("," in seg) and ("=" not in seg):
                    parts = seg.split(",", 1)
                    try:
                        x = float(parts[0].strip())
                        y = float(parts[1].strip())
                    except ValueError:
                        print(f"  警告: 无法解析坐标: '{seg}'")
                elif "=" in seg:
                    key, value = seg.split("=", 1)
                    key = key.strip()
                    value = value.strip()
                    if key == "origin":
                        if value == "relative":
                            origin_relative = True
                    elif key == "target":
                        if value == "window":
                            target_window = True
                    elif key == "class":
                        target_class = value
                    elif key == "handle":
                        target_handle = value
                    elif key == "title":
                        target_title = value.replace("\u003B", ";").replace("\u003A", ":")
                    elif key == "start":
                        start_event = value
                    elif key == "end":
                        end_event = value
                    elif key == "easing":
                        # 英文缓动码，用于实际计算：linear / ease_in / ease_out / ease_in_out
                        easing_code = value
                    elif key == "easing_display":
                        # 中文显示值，仅用于日志，不参与计算
                        pass

            # ========== 2. 计算最终位置 ==========
            current_x, current_y = win32api.GetCursorPos()

            if target_window:
                # ---- 模式：移动到指定窗口 ----
                # 确保 win32gui 已导入（函数内局部导入，避免顶部依赖）
                try:
                    import win32gui
                except ImportError:
                    print(f"  【错了】 target 模式：缺少 win32gui 模块，无法获取窗口位置")
                    return

                target_hwnd = self._find_target_window(target_class, target_handle, target_title)
                if not target_hwnd:
                    print(f"  【错了】 target 模式：找不到目标窗口 "
                          f"(class='{target_class}', handle='{target_handle}', title='{target_title}')")
                    return
                try:
                    trect = win32gui.GetWindowRect(target_hwnd)
                    base_x, base_y = trect[0], trect[1]
                    print(f"  【对了】 target 模式：找到目标窗口 hwnd=0x{target_hwnd:08X}, "
                          f"位置=({base_x}, {base_y})")
                except Exception as e:
                    print(f"  【错了】 target 模式：获取窗口位置失败: {e}")
                    return
                final_x = int(base_x + x)
                final_y = int(base_y + y)
            elif origin_relative:
                # ---- 模式：以鼠标当前位置为原点 ----
                final_x = int(current_x + x)
                final_y = int(current_y + y)
            else:
                # ---- 模式：屏幕绝对坐标（默认） ----
                final_x = int(x)
                final_y = int(y)

            print(f"  起点: ({current_x}, {current_y})  →  终点: ({final_x}, {final_y})")
            print(f"  模式: "
                  f"{'target=' + (target_class or target_handle or target_title) if target_window else ('relative' if origin_relative else 'screen')}")
            print(f"  缓动: {easing_code}")

            # ========== 3. 执行 start 事件（如果有） ==========
            if start_event and start_event != "none":
                self._do_mouse_event(start_event)

            # ========== 4. 平滑移动 + end 事件（主线程逐帧，保证 end 事件生效） ==========
            # 说明：旧实现用后台线程 + QTimer.singleShot(0, ...) 排 end 事件，
            # 但 QTimer 依赖事件循环，子线程没有事件循环 → end 事件永远不执行，
            # 导致 end=press 之类的鼠标事件丢失
            # 现改为在主线程里用 QTimer 逐帧移动，end 事件自然在主线程执行
            total_steps = 30
            step_interval = max(1, int(500 / total_steps))

            move_state = {'step': 0}

            # 先停掉可能存在的旧移动定时器，避免叠加
            if getattr(self, '_mouse_move_timer', None) is not None:
                try:
                    self._mouse_move_timer.stop()
                except Exception:
                    pass
                self._mouse_move_timer = None

            move_timer = QTimer()
            move_timer.setInterval(step_interval)

            # 按住状态下的拖拽：用 mouse_event 增量移动，让系统识别为"拖拽"
            # 非按住状态：SetCursorPos 直接跳，快且准
            drag_state = {'last_x': int(current_x), 'last_y': int(current_y)}

            def on_move_step():
                move_state['step'] += 1
                t = move_state['step'] / total_steps
                if t > 1.0:
                    t = 1.0

                # ===== 缓动曲线（与窗口位移动画保持一致） =====
                # 约定：
                #   linear      → 匀速
                #   ease_in     → 慢起步，快结束（t^2）
                #   ease_out    → 快起步，慢结束（1-(1-t)^2）
                #   ease_in_out → 慢起步，快中间，慢结束（默认）
                if easing_code == 'ease_in':
                    ease_t = t * t
                elif easing_code == 'ease_out':
                    ease_t = 1 - (1 - t) * (1 - t)
                elif easing_code == 'ease_in_out':
                    if t < 0.5:
                        ease_t = 2 * t * t
                    else:
                        tt = t * 2 - 1
                        ease_t = 1 - (1 - tt) * (1 - tt) / 2
                else:
                    # 'linear' 或未知值 → 匀速兜底
                    ease_t = t

                nx = int(current_x + (final_x - current_x) * ease_t)
                ny = int(current_y + (final_y - current_y) * ease_t)

                if getattr(self, '_mouse_left_held', False):
                    # 按下状态：用 mouse_event 增量移动，让 Windows 识别为拖拽
                    try:
                        import ctypes
                        _u32 = ctypes.windll.user32
                        MOUSEEVENTF_MOVE = 0x0001
                        dx = nx - drag_state['last_x']
                        dy = ny - drag_state['last_y']
                        if dx != 0 or dy != 0:
                            _u32.mouse_event(MOUSEEVENTF_MOVE, dx, dy, 0, 0)
                            drag_state['last_x'] = nx
                            drag_state['last_y'] = ny
                    except Exception as _e:
                        # 兜底：退回 SetCursorPos
                        try:
                            win32api.SetCursorPos((nx, ny))
                        except Exception:
                            pass
                else:
                    # 非按住状态：直接跳
                    try:
                        win32api.SetCursorPos((nx, ny))
                    except Exception:
                        pass

                if move_state['step'] >= total_steps:
                    try:
                        move_timer.stop()
                    except Exception:
                        pass

                    # 移动完成 → 执行 end 事件（主线程）
                    if end_event and end_event != "none":
                        self._do_mouse_event(end_event)
                    else:
                        # 本次没有 end 事件：
                        # 如果之前是按下状态，但系统鼠标键被外力/干扰松开了，
                        # 通过 GetAsyncKeyState 检查并恢复按下状态
                        if getattr(self, '_mouse_left_held', False):
                            try:
                                import ctypes
                                _u32 = ctypes.windll.user32
                                VK_LBUTTON = 0x01
                                state = _u32.GetAsyncKeyState(VK_LBUTTON)
                                # 高位为 1 表示当前按下
                                if not (state & 0x8000):
                                    _u32.mouse_event(0x0002, 0, 0, 0, 0)
                                    print(f"  [鼠标事件] 恢复按下状态（end 为空但之前按住）")
                                else:
                                    print(f"  [鼠标事件] 保持按下状态（无需恢复）")
                            except Exception as _e:
                                print(f"  [鼠标事件] 检查/恢复按下状态失败: {_e}")

            move_timer.timeout.connect(on_move_step)
            move_timer.start()
            # 保持引用防止被回收
            self._mouse_move_timer = move_timer

        except Exception as e:
            print(f"鼠标移动失败: {e}")
            import traceback
            traceback.print_exc()

    def _find_target_window(self, class_name="", handle_str="", title=""):
        """查找匹配的窗口句柄（支持参数降级匹配）

        匹配优先级（从高到低）：
          ① handle 精确命中 → 直接返回
          ② 类名 + 标题 同时匹配
          ③ 类名 单独匹配
          ④ 标题 单独匹配（包含匹配，不区分大小写）
        匹配失败返回 None
        """
        if sys.platform != 'win32':
            return None
        try:
            import win32gui
        except ImportError:
            return None

        # ---------- 1. 优先按 handle 精确匹配 ----------
        if handle_str:
            hs = str(handle_str).strip()
            hwnd_try = None
            try:
                if hs.startswith(("0x", "0X")):
                    hwnd_try = int(hs, 16)
                else:
                    hwnd_try = int(hs, 16)
            except Exception:
                try:
                    hwnd_try = int(hs)
                except Exception:
                    hwnd_try = None
            if hwnd_try and win32gui.IsWindow(hwnd_try):
                print(f"  [查找窗口] 句柄命中: 0x{hwnd_try:08X}")
                return hwnd_try

        # ---------- 2. 枚举所有可见顶层窗口 ----------
        if not class_name and not title:
            return None

        cls_lower = class_name.lower() if class_name else ""
        ttl_lower = title.lower() if title else ""

        all_windows = []  # [(hwnd, cls, txt), ...]

        def enum_cb(hwnd, lparam):
            try:
                if not win32gui.IsWindowVisible(hwnd):
                    return True
                cls = win32gui.GetClassName(hwnd)
                txt = win32gui.GetWindowText(hwnd)
                lparam.append((hwnd, cls, txt))
            except Exception:
                pass
            return True

        try:
            win32gui.EnumWindows(enum_cb, all_windows)
        except Exception as e:
            print(f"  [查找窗口] 枚举失败: {e}")
            return None

        # ---------- 3. 参数降级匹配 ----------
        # 优先匹配"类名 + 标题"
        if cls_lower and ttl_lower:
            for h, cls, txt in all_windows:
                if cls.lower() == cls_lower and ttl_lower in txt.lower():
                    print(f"  [查找窗口] 类名+标题匹配: hwnd=0x{h:08X}, "
                          f"class='{cls}', title='{txt}'")
                    return h

        # 然后匹配"类名"
        if cls_lower:
            for h, cls, txt in all_windows:
                if cls.lower() == cls_lower:
                    print(f"  [查找窗口] 类名匹配: hwnd=0x{h:08X}, "
                          f"class='{cls}', title='{txt}'")
                    return h

        # 最后匹配"标题"（包含匹配）
        if ttl_lower:
            for h, cls, txt in all_windows:
                if ttl_lower in txt.lower():
                    print(f"  [查找窗口] 标题匹配: hwnd=0x{h:08X}, "
                          f"class='{cls}', title='{txt}'")
                    return h

        return None

    def _get_external_window_rect(self, hwnd):
        """读取第三方窗口的 (x, y, w, h)。失败返回 None。"""
        if sys.platform != 'win32':
            return None
        try:
            import win32gui
            rect = win32gui.GetWindowRect(hwnd)
            return (rect[0], rect[1], rect[2] - rect[0], rect[3] - rect[1])
        except Exception:
            return None

    # ==================== 镜像克隆编组 ====================

    def execute_mirror_clone_group(self, params):
        print(f"执行命令: 镜像克隆编组, 参数: {params[:120]}...")

        try:
            data = self._parse_mirror_clone_data(params)
            if data is None:
                print("  [镜像克隆] 解析 data 失败")
                return

            source_group = (data.get('source_group', '') or '').strip()
            target_group = (data.get('target_group', '') or '').strip()
            if not source_group or not target_group:
                print(f"  [镜像克隆] 缺少 source_group 或 target_group")
                return
            if source_group == target_group:
                print(f"  [镜像克隆] source_group 与 target_group 相同，跳过")
                return

            from_current_state = bool(data.get('from_current_state', True))
            position_cfg = data.get('position', {}) or {}
            rearrange_cfg = data.get('rearrange', {}) or {}

            # ===== 1) 从 player.notes 里实时抓源编组音符 =====
            source_notes = []
            for note in (getattr(self.player, 'notes', []) or []):
                if not isinstance(note, dict):
                    continue
                cze = note.get('cze_makers')
                if not isinstance(cze, dict):
                    continue
                if cze.get('window_group') == source_group:
                    source_notes.append(note)

            if not source_notes:
                print(f"  [镜像克隆] 源编组 '{source_group}' 里没有音符，命令空转")
                return

            # 按 start_s 排序（防御性）
            source_notes.sort(key=lambda n: n.get('start_s', 0))
            first_start_s = source_notes[0].get('start_s', 0)

            # ===== 2) 判定模式：跟随 / 快照 =====
            try:
                elapsed = time.time() - (self.player.start_time or time.time())
            except Exception:
                elapsed = 0.0

            if elapsed <= first_start_s:
                print(f"  [镜像克隆] 跟随模式：命令触发({elapsed:.2f}s) ≤ 源编组开始({first_start_s:.2f}s)")
                self._register_mirror_clone_listener(
                    source_group, target_group, position_cfg, rearrange_cfg
                )
            else:
                print(f"  [镜像克隆] 快照模式：命令触发({elapsed:.2f}s) > 源编组开始({first_start_s:.2f}s)")
                self._do_mirror_clone_snapshot(
                    source_notes, source_group, target_group,
                    position_cfg, rearrange_cfg, from_current_state
                )

        except Exception as e:
            print(f"  [镜像克隆] 执行失败: {e}")
            import traceback
            traceback.print_exc()

    def _parse_mirror_clone_data(self, params):
        """解析 mirror_clone_group 命令里的 data=JSON。"""
        try:
            m = re.search(r'data=(.+)', params, re.DOTALL)
            if not m:
                return None
            data_str = m.group(1).strip()
            data = json.loads(data_str)
            if not isinstance(data, dict):
                return None
            return data
        except Exception as e:
            print(f"  [镜像克隆] 解析 data 失败: {e}")
            return None

    def _register_mirror_clone_listener(self, source_group, target_group,
                                         position_cfg, rearrange_cfg):
        """注册跟随模式监听器。"""
        if not hasattr(self, '_mirror_clone_listeners') or self._mirror_clone_listeners is None:
            self._mirror_clone_listeners = {}
        config = {
            'source_group': source_group,
            'target_group': target_group,
            'position': position_cfg,
            'rearrange': rearrange_cfg,
        }
        self._mirror_clone_listeners.setdefault(source_group, []).append(config)
        # ===== 记录镜像克隆映射（供窗口位移动画回退查找源组）=====
        if not hasattr(self, '_mirror_clone_group_map') or self._mirror_clone_group_map is None:
            self._mirror_clone_group_map = {}
        self._mirror_clone_group_map[target_group] = {
            'source_group': source_group,
            'rearrange': rearrange_cfg or {},
        }
        print(f"  [镜像克隆] 已注册跟随监听器: '{source_group}' → '{target_group}'")

    def _trigger_mirror_clone_followers(self, source_note):
        """当源编组弹出一个窗口时，为每个监听器创建一个克隆窗口。"""
        if not hasattr(self, '_mirror_clone_listeners') or not self._mirror_clone_listeners:
            return
        if not isinstance(source_note, dict):
            return
        cze = source_note.get('cze_makers', {}) or {}
        source_group = (cze.get('window_group', '') or '').strip()
        if not source_group:
            return
        listeners = self._mirror_clone_listeners.get(source_group, [])
        if not listeners:
            return
        # 气泡（notice）没有独立窗口，跳过
        if cze.get('window_type') == 'notice':
            return

        # ===== 计算当前音符相对源编组第一个音符的偏移 =====
        note_offset = self._compute_follow_note_offset(source_note, source_group)

        for listener in list(listeners):
            try:
                self._create_one_mirror_clone(
                    source_note,
                    listener['target_group'],
                    listener['position'],
                    listener['rearrange'],
                    note_offset,
                )
            except Exception as e:
                print(f"  [镜像克隆] 跟随克隆失败: {e}")
                import traceback
                traceback.print_exc()

    def _do_mirror_clone_snapshot(self, source_notes, source_group, target_group,
                                   position_cfg, rearrange_cfg, from_current_state):
        """快照模式：命令触发时立即克隆。"""
        if not source_notes:
            return
        # ===== 记录镜像克隆映射（供窗口位移动画回退查找源组）=====
        if not hasattr(self, '_mirror_clone_group_map') or self._mirror_clone_group_map is None:
            self._mirror_clone_group_map = {}
        self._mirror_clone_group_map[target_group] = {
            'source_group': source_group,
            'rearrange': rearrange_cfg or {},
        }

        # ===== 先算好源编组每个音符相对第一个音符的偏移 =====
        note_offsets = self._compute_source_note_offsets(source_notes, source_group)

        # ===== 从当前状态开始：只保留"当前还活着"的源窗口 =====
        if from_current_state:
            alive_notes = self._filter_alive_source_notes(source_notes)
            print(f"  [镜像克隆] 从当前状态开始：原 {len(source_notes)} 个音符，存活 {len(alive_notes)} 个")
            for src_note in alive_notes:
                try:
                    offset = note_offsets.get(id(src_note), (0, 0))
                    self._create_one_mirror_clone(
                        src_note, target_group, position_cfg, rearrange_cfg, offset
                    )
                except Exception as e:
                    print(f"  [镜像克隆] 克隆单个音符失败: {e}")
                    import traceback
                    traceback.print_exc()
            return

        # ===== 完整复刻：按源编组的原始相对节拍重演一遍 =====
        base_start = source_notes[0].get('start_s', 0)
        print(f"  [镜像克隆] 完整复刻：按原始相对节拍重演 {len(source_notes)} 个音符")
        for src_note in source_notes:
            try:
                delay_s = src_note.get('start_s', 0) - base_start
            except Exception:
                delay_s = 0
            delay_ms = int(max(0.0, delay_s) * 1000)
            offset = note_offsets.get(id(src_note), (0, 0))

            if delay_ms <= 0:
                try:
                    self._create_one_mirror_clone(
                        src_note, target_group, position_cfg, rearrange_cfg, offset
                    )
                except Exception as e:
                    print(f"  [镜像克隆] 克隆单个音符失败: {e}")
                    import traceback
                    traceback.print_exc()
            else:
                from functools import partial
                QTimer.singleShot(
                    delay_ms,
                    partial(self._safe_mirror_clone, src_note, target_group,
                            position_cfg, rearrange_cfg, offset)
                )

    def _safe_mirror_clone(self, source_note, target_group, position_cfg,
                            rearrange_cfg, note_offset=(0, 0)):
        """带异常保护的延迟克隆调用。"""
        try:
            self._create_one_mirror_clone(
                source_note, target_group, position_cfg, rearrange_cfg, note_offset
            )
        except Exception as e:
            print(f"  [镜像克隆] 延迟克隆失败: {e}")
            import traceback
            traceback.print_exc()
    def _compute_source_note_offsets(self, source_notes, source_group):
        """计算源编组里每个音符相对第一个音符的偏移

        返回：{id(note): (dx, dy)}
        说明：
          - 优先用 ArrayRuntime 的绿点位置（如果编组被阵列接管）
          - 否则用 player.calculate_position 算配置位置
          - 第一个音符的偏移永远是 (0, 0)
        """
        offsets = {}
        if not source_notes:
            return offsets

        base_pos = None
        for idx, src_note in enumerate(source_notes):
            pos = self._compute_source_note_actual_position(
                src_note, source_group, source_notes, idx
            )
            if pos is None:
                offsets[id(src_note)] = (0, 0)
                continue
            if base_pos is None:
                base_pos = pos
                offsets[id(src_note)] = (0, 0)
            else:
                offsets[id(src_note)] = (pos[0] - base_pos[0], pos[1] - base_pos[1])
        return offsets

    def _compute_follow_note_offset(self, source_note, source_group):
        """跟随模式下：算出当前音符相对源编组第一个音符的偏移。"""
        all_source_notes = []
        for note in (getattr(self.player, 'notes', []) or []):
            if not isinstance(note, dict):
                continue
            cze = note.get('cze_makers', {})
            if not isinstance(cze, dict):
                continue
            if cze.get('window_group') == source_group:
                all_source_notes.append(note)
        all_source_notes.sort(key=lambda n: n.get('start_s', 0))
        if not all_source_notes:
            return (0, 0)

        idx = None
        for i, n in enumerate(all_source_notes):
            if n is source_note:
                idx = i
                break
        if idx is None:
            return (0, 0)

        offsets = self._compute_source_note_offsets(all_source_notes, source_group)
        return offsets.get(id(source_note), (0, 0))

    def _compute_source_note_actual_position(self, src_note, source_group, all_source_notes, idx):
        """计算源音符的"实际会出现的位置"（左上角像素）

        优先用阵列绿点；否则用配置位置
        """
        # 1) 编组被阵列接管 → 用阵列绿点
        try:
            if self.player.array_runtime.is_group_captured(source_group):
                arr = self.player.array_runtime.get_array_for_group(source_group)
                if arr:
                    N = len(all_source_notes)
                    points = self.player.array_runtime._compute_points(arr, N)
                    if idx < len(points):
                        cx, cy = points[idx]
                        # 绿点是窗口中心，需要转左上角
                        # 拿不到实际窗口尺寸，用默认估算值（264x140 ≈ 常规弹窗）
                        w_est, h_est = 264, 140
                        return (cx - w_est / 2.0, cy - h_est / 2.0)
        except Exception as _e:
            print(f"  [镜像克隆] 用阵列绿点算位置失败: {_e}")

        # 2) 否则用配置的位置
        cze = src_note.get('cze_makers', {}) or {}
        pos_info = cze.get('window_position')
        if pos_info:
            try:
                p = self.player.calculate_position(pos_info)
                if p:
                    return (float(p[0]), float(p[1]))
            except Exception as _e:
                print(f"  [镜像克隆] 用配置位置算位置失败: {_e}")
        return None

    def _filter_alive_source_notes(self, source_notes):
        """过滤出"当前还活着"的源编组音符
        策略：
          - 有类名：查 window_classes / named_windows，找到可见窗口就算存活
          - 无类名：只要 window_group 里还有任意可见窗口就算存活
        """
        alive = []
        try:
            for note in source_notes:
                cze = note.get('cze_makers', {}) or {}
                cls = (cze.get('window_class', '') or '').strip()
                grp = (cze.get('window_group', '') or '').strip()

                found = False

                if cls:
                    if cls in self.window_classes:
                        for w in self.window_classes[cls]:
                            if w is None:
                                continue
                            try:
                                if hasattr(w, 'isVisible') and w.isVisible():
                                    found = True
                                    break
                            except Exception:
                                continue
                    if not found and cls in self.player.named_windows:
                        w = self.player.named_windows[cls]
                        try:
                            if hasattr(w, 'isVisible') and w.isVisible():
                                found = True
                        except Exception:
                            pass
                else:
                    if grp in self.window_groups:
                        for w in self.window_groups[grp]:
                            if w is None:
                                continue
                            try:
                                if hasattr(w, 'isVisible') and w.isVisible():
                                    found = True
                                    break
                            except Exception:
                                continue

                if found:
                    alive.append(note)
        except Exception as e:
            print(f"  [镜像克隆] 过滤存活音符失败: {e}")
            import traceback
            traceback.print_exc()
        return alive

    def _create_one_mirror_clone(self, source_note, target_group,
                                   position_cfg, rearrange_cfg, note_offset=(0, 0)):
        """为单个源音符创建一个克隆音符，并弹出窗口

        参数：
            note_offset: (dx, dy)，此源音符相对"源编组第一个音符"的位置偏移
                         命令面板里的位置决定第一个克隆体在哪；
                         其余克隆体在此基础上加上这个偏移，保持源编组的相对形状
        """
        import copy
        if not isinstance(source_note, dict):
            return
        src_cze = source_note.get('cze_makers')
        if not isinstance(src_cze, dict):
            return

        # ===== 1) 深拷贝音符和 cze =====
        new_note = copy.deepcopy(source_note)
        new_cze = new_note['cze_makers']

        # ===== 2) 修改 window_group 为目标编组 =====
        new_cze['window_group'] = target_group

        # ===== 3) 重新生成 window_class（避免与源冲突） =====
        src_cls = (src_cze.get('window_class', '') or '').strip()
        if src_cls:
            self._mirror_clone_counter = getattr(self, '_mirror_clone_counter', 0) + 1
            new_cls = f"{src_cls}@{target_group}#{self._mirror_clone_counter}"
            new_cze['window_class'] = new_cls

        # ===== 4) 重编排：先翻转 note_offset =====
        dx, dy = note_offset
        if isinstance(rearrange_cfg, dict) and rearrange_cfg.get('enabled'):
            _mode = rearrange_cfg.get('mode', 'original')
            if _mode == 'horizontal_reverse':
                dx = -dx
            elif _mode == 'vertical_reverse':
                dy = -dy
            elif _mode == 'full_reverse':
                dx = -dx
                dy = -dy
        note_offset = (dx, dy)

        # ===== 5) 位置：用命令里配的位置 + 相对偏移 =====
        if position_cfg:
            converted = self._convert_mirror_position_cfg(position_cfg, target_group)
            if converted:
                # 命令面板位置 = 第一个克隆体的目标位置
                base_pos = None
                try:
                    base_pos = self.player.calculate_position(converted)
                except Exception as _e:
                    print(f"  [镜像克隆] 计算基准位置失败: {_e}")
                if base_pos:
                    final_x = int(base_pos[0] + note_offset[0])
                    final_y = int(base_pos[1] + note_offset[1])
                    # 用绝对像素坐标覆盖
                    new_cze['window_position'] = {
                        'type': 'screen',
                        'screen_coords': {
                            'coord_type': 'abs',
                            'x_abs': str(final_x),
                            'y_abs': str(final_y),
                            'x_rel': '',
                            'y_rel': '',
                        }
                    }

        # ===== 6) 重编排：对 link 方向 / 动画类型做反转 =====
        self._apply_mirror_rearrange(new_cze, rearrange_cfg)

        # ===== 7) 打标记，避免克隆体再次触发监听 =====
        new_note['_is_mirror_clone'] = True

        # ===== 8) 通过 player 弹出克隆窗口 =====
        try:
            self.player.create_window_now(new_note)
            print(f"  [镜像克隆] 已创建克隆窗口: cls='{new_cze.get('window_class', '')}', "
                  f"group='{target_group}', offset=({note_offset[0]:.0f},{note_offset[1]:.0f})")
        except Exception as e:
            print(f"  [镜像克隆] create_window_now 失败: {e}")
            import traceback
            traceback.print_exc()

    def _convert_mirror_position_cfg(self, position_cfg, target_group):
        """把镜像克隆命令里保存的位置配置，转成 player.calculate_position 能接受的格式

        命令面板保存的格式：           player 期望的格式：
          {"type": "screen", "screen": {...}}          →  {"type": "screen", "screen_coords": {...}}
          {"type": "align", "align": {...}}            →  {"type": "align",  "align_coords": {...}}
          {"type": "link", "link": {...}}              →  {"type": "link",   "link_window": {...}}
          {"type": "random"}                           →  {"type": "random"}
        """
        if not isinstance(position_cfg, dict):
            return None
        ptype = position_cfg.get('type', '')
        if ptype == 'screen':
            sc = position_cfg.get('screen', {}) or {}
            return {
                'type': 'screen',
                'screen_coords': {
                    'coord_type': sc.get('coord_type', 'abs'),
                    'x_abs': sc.get('x_abs', ''),
                    'y_abs': sc.get('y_abs', ''),
                    'x_rel': sc.get('x_rel', ''),
                    'y_rel': sc.get('y_rel', ''),
                }
            }
        if ptype == 'align':
            al = position_cfg.get('align', {}) or {}
            return {
                'type': 'align',
                'align_coords': {
                    'direction': al.get('direction', '•'),
                    'coord_type': al.get('coord_type', 'abs'),
                    'x_abs': al.get('x_abs', ''),
                    'y_abs': al.get('y_abs', ''),
                    'x_rel': al.get('x_rel', ''),
                    'y_rel': al.get('y_rel', ''),
                }
            }
        if ptype == 'link':
            lk = position_cfg.get('link', {}) or {}
            return {
                'type': 'link',
                'link_window': {
                    'window_name': lk.get('window', ''),
                    'window_class': lk.get('window', ''),  # 兼容字段名
                    'link_type': lk.get('type', 'sys'),
                    'add_value': lk.get('add_value', ''),
                    'add_unit': lk.get('add_unit', 'px'),
                    'direction': lk.get('direction', '↘'),
                }
            }
        if ptype == 'random':
            return {'type': 'random'}
        return None

    def _apply_mirror_rearrange(self, new_cze, rearrange_cfg):
        """对克隆体应用重编排（方向反转 + 入场/出场动画反转）。"""
        if not isinstance(new_cze, dict):
            return
        if not isinstance(rearrange_cfg, dict):
            return
        if not rearrange_cfg.get('enabled', False):
            return
        mode = rearrange_cfg.get('mode', 'original')
        if mode == 'original':
            return

        # ===== 方向反转映射表 =====
        dir_full = {
            '↖': '↘', '↗': '↙', '↙': '↗', '↘': '↖',
            '←': '→', '→': '←', '↑': '↓', '↓': '↑', '•': '•',
        }
        dir_h = {
            '↖': '↗', '↗': '↖', '↙': '↘', '↘': '↙',
            '←': '→', '→': '←', '↑': '↑', '↓': '↓', '•': '•',
        }
        dir_v = {
            '↖': '↙', '↙': '↖', '↗': '↘', '↘': '↗',
            '↑': '↓', '↓': '↑', '←': '←', '→': '→', '•': '•',
        }

        # ===== 动画类型反转映射表 =====
        # 键 h = 水平反转结果；键 v = 垂直反转结果；键 f = 全面反转结果
        anim_map = {
            'slide_left':  {'h': 'slide_right', 'v': 'slide_left', 'f': 'slide_right'},
            'slide_right': {'h': 'slide_left', 'v': 'slide_right', 'f': 'slide_left'},
            'slide_top':   {'h': 'slide_top', 'v': 'slide_bottom', 'f': 'slide_bottom'},
            'slide_bottom': {'h': 'slide_bottom', 'v': 'slide_top', 'f': 'slide_top'},
            'slide_topleft':     {'h': 'slide_topright', 'v': 'slide_bottomleft', 'f': 'slide_bottomright'},
            'slide_topright':    {'h': 'slide_topleft', 'v': 'slide_bottomright', 'f': 'slide_bottomleft'},
            'slide_bottomleft':  {'h': 'slide_bottomright', 'v': 'slide_topleft', 'f': 'slide_topright'},
            'slide_bottomright': {'h': 'slide_bottomleft', 'v': 'slide_topright', 'f': 'slide_topleft'},
            'micro_slide_left':  {'h': 'micro_slide_right', 'v': 'micro_slide_left', 'f': 'micro_slide_right'},
            'micro_slide_right': {'h': 'micro_slide_left', 'v': 'micro_slide_right', 'f': 'micro_slide_left'},
            'micro_slide_top':   {'h': 'micro_slide_top', 'v': 'micro_slide_bottom', 'f': 'micro_slide_bottom'},
            'micro_slide_bottom': {'h': 'micro_slide_bottom', 'v': 'micro_slide_top', 'f': 'micro_slide_top'},
            'micro_slide_topleft':     {'h': 'micro_slide_topright', 'v': 'micro_slide_bottomleft', 'f': 'micro_slide_bottomright'},
            'micro_slide_topright':    {'h': 'micro_slide_topleft', 'v': 'micro_slide_bottomright', 'f': 'micro_slide_bottomleft'},
            'micro_slide_bottomleft':  {'h': 'micro_slide_bottomright', 'v': 'micro_slide_topleft', 'f': 'micro_slide_topright'},
            'micro_slide_bottomright': {'h': 'micro_slide_bottomleft', 'v': 'micro_slide_topright', 'f': 'micro_slide_topleft'},
            'bounce_left':  {'h': 'bounce_right', 'v': 'bounce_left', 'f': 'bounce_right'},
            'bounce_right': {'h': 'bounce_left', 'v': 'bounce_right', 'f': 'bounce_left'},
            'bounce_top':   {'h': 'bounce_top', 'v': 'bounce_bottom', 'f': 'bounce_bottom'},
            'bounce_bottom': {'h': 'bounce_bottom', 'v': 'bounce_top', 'f': 'bounce_top'},
            'elastic_left':  {'h': 'elastic_right', 'v': 'elastic_left', 'f': 'elastic_right'},
            'elastic_right': {'h': 'elastic_left', 'v': 'elastic_right', 'f': 'elastic_left'},
            'elastic_top':   {'h': 'elastic_top', 'v': 'elastic_bottom', 'f': 'elastic_bottom'},
            'elastic_bottom': {'h': 'elastic_bottom', 'v': 'elastic_top', 'f': 'elastic_top'},
            'elastic_top_left':     {'h': 'elastic_top_right', 'v': 'elastic_bottom_left', 'f': 'elastic_bottom_right'},
            'elastic_top_right':    {'h': 'elastic_top_left', 'v': 'elastic_bottom_right', 'f': 'elastic_bottom_left'},
            'elastic_bottom_left':  {'h': 'elastic_bottom_right', 'v': 'elastic_top_left', 'f': 'elastic_top_right'},
            'elastic_bottom_right': {'h': 'elastic_bottom_left', 'v': 'elastic_top_right', 'f': 'elastic_top_left'},
            'expand_up':    {'h': 'expand_up', 'v': 'expand_down', 'f': 'expand_down'},
            'expand_down':  {'h': 'expand_down', 'v': 'expand_up', 'f': 'expand_up'},
            'expand_left':  {'h': 'expand_right', 'v': 'expand_left', 'f': 'expand_right'},
            'expand_right': {'h': 'expand_left', 'v': 'expand_right', 'f': 'expand_left'},
            'expand_topleft':     {'h': 'expand_topright', 'v': 'expand_bottomleft', 'f': 'expand_bottomright'},
            'expand_topright':    {'h': 'expand_topleft', 'v': 'expand_bottomright', 'f': 'expand_bottomleft'},
            'expand_bottomleft':  {'h': 'expand_bottomright', 'v': 'expand_topleft', 'f': 'expand_topright'},
            'expand_bottomright': {'h': 'expand_bottomleft', 'v': 'expand_topright', 'f': 'expand_topleft'},
        }

        def _rev_dir(d):
            if mode == 'full_reverse':
                return dir_full.get(d, d)
            if mode == 'horizontal_reverse':
                return dir_h.get(d, d)
            if mode == 'vertical_reverse':
                return dir_v.get(d, d)
            return d

        def _rev_anim(t):
            if not t or t == 'fade':
                return t
            entry = anim_map.get(t)
            if not entry:
                return t
            if mode == 'full_reverse':
                return entry.get('f', t)
            if mode == 'horizontal_reverse':
                return entry.get('h', t)
            if mode == 'vertical_reverse':
                return entry.get('v', t)
            return t

        # ===== 1) link 位置里的方向反转 =====
        pos = new_cze.get('window_position', {})
        if isinstance(pos, dict) and pos.get('type') == 'link':
            lk = pos.get('link_window', {}) or {}
            lk['direction'] = _rev_dir(lk.get('direction', '↘'))
            pos['link_window'] = lk
            new_cze['window_position'] = pos

        # ===== 2) transition 里的 enter / exit 动画反转 =====
        trans = new_cze.get('transition')
        if isinstance(trans, dict):
            for key in ('enter', 'exit'):
                cfg = trans.get(key)
                if isinstance(cfg, dict):
                    t = cfg.get('type', '')
                    new_t = _rev_anim(t)
                    if new_t:
                        cfg['type'] = new_t
                        trans[key] = cfg
                elif isinstance(cfg, str):
                    new_t = _rev_anim(cfg)
                    trans[key] = new_t
            new_cze['transition'] = trans
        elif isinstance(trans, str):
            new_t = _rev_anim(trans)
            if new_t:
                new_cze['transition'] = new_t

    def _animate_external_window(self, hwnd, start_x, start_y, start_w, start_h,
                                  final_x, final_y, duration_ms, easing_code):
        """逐帧 SetWindowPos 移动第三方窗口（后一次会打断同一 hwnd 上的上一次）。"""
        if sys.platform != 'win32':
            return
        try:
            import win32gui
            import win32con
        except ImportError:
            print(f"  [外部窗口动画] 缺少 win32 模块")
            return

        try:
            duration_ms = int(duration_ms)
        except (ValueError, TypeError):
            duration_ms = 1000
        duration_ms = max(50, min(5000, duration_ms))

        total_frames = max(1, int(duration_ms / 16))
        frame_interval = max(1, int(duration_ms / total_frames))

        # ===== 打断同一 hwnd 上已有的动画 =====
        if not hasattr(self, '_external_anim_timers'):
            self._external_anim_timers = {}
        old_timer = self._external_anim_timers.get(hwnd)
        if old_timer is not None:
            try:
                old_timer.stop()
            except Exception:
                pass
            print(f"  [外部窗口动画] 已打断 hwnd=0x{hwnd:08X} 上的旧动画")

        state = {'frame': 0}
        timer = QTimer()
        timer.setInterval(frame_interval)
        self._external_anim_timers[hwnd] = timer

        SWP_FLAGS = (win32con.SWP_NOSIZE | win32con.SWP_NOZORDER |
                     win32con.SWP_NOACTIVATE | win32con.SWP_ASYNCWINDOWPOS)

        def _on_tick():
            # ===== 检查窗口还在不在 =====
            try:
                if not win32gui.IsWindow(hwnd):
                    timer.stop()
                    self._external_anim_timers.pop(hwnd, None)
                    print(f"  [外部窗口动画] 窗口已关闭，动画停止")
                    return
            except Exception:
                timer.stop()
                self._external_anim_timers.pop(hwnd, None)
                return

            f = state['frame']
            t = f / total_frames if total_frames > 0 else 1.0
            if t > 1.0:
                t = 1.0

            # ===== 缓动曲线（与自家窗口位移动画一致）=====
            if easing_code == 'ease_in':
                ease_t = t * t
            elif easing_code == 'ease_out':
                ease_t = 1 - (1 - t) * (1 - t)
            elif easing_code == 'ease_in_out':
                if t < 0.5:
                    ease_t = 2 * t * t
                else:
                    tt = t * 2 - 1
                    ease_t = 1 - (1 - tt) * (1 - tt) / 2
            else:
                ease_t = t

            cx = int(start_x + (final_x - start_x) * ease_t)
            cy = int(start_y + (final_y - start_y) * ease_t)

            try:
                win32gui.SetWindowPos(hwnd, None, cx, cy, 0, 0, SWP_FLAGS)
            except Exception as e:
                print(f"  [外部窗口动画] SetWindowPos 失败: {e}")

            state['frame'] += 1
            if state['frame'] > total_frames:
                timer.stop()
                self._external_anim_timers.pop(hwnd, None)
                # 最终对齐
                try:
                    win32gui.SetWindowPos(
                        hwnd, None, int(final_x), int(final_y), 0, 0, SWP_FLAGS
                    )
                    print(f"  [外部窗口动画] 完成，最终位置 ({int(final_x)}, {int(final_y)})")
                except Exception:
                    pass

        timer.timeout.connect(_on_tick)
        timer.start()
        print(f"  [外部窗口动画] 已启动：{total_frames} 帧, 间隔 {frame_interval}ms")

    def _close_external_window_sync(self, class_name="", handle_str="", title=""):
        """关闭第三方窗口：先 WM_CLOSE，1 秒内未关则 TerminateProcess

        完全照搬"控制第三方窗口.py"的逻辑，全程无确认弹窗
        """
        if sys.platform != 'win32':
            return
        try:
            import win32gui
            import win32con
            import win32process
            import win32api
        except ImportError:
            print(f"  [关闭外部窗口] 缺少 win32 模块")
            return

        hwnd = self._find_target_window(class_name, handle_str, title)
        if not hwnd:
            print(f"  [关闭外部窗口] 找不到目标窗口: "
                  f"class='{class_name}', handle='{handle_str}', title='{title}'")
            return
        try:
            if not win32gui.IsWindow(hwnd):
                print(f"  [关闭外部窗口] 句柄已失效")
                return
        except Exception:
            return

        # 提前拿 PID（窗口关闭后 hwnd 就查不到进程了）
        pid = None
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
        except Exception:
            pid = None

        try:
            # ===== 第一步：WM_CLOSE（等同点击 X 按钮）=====
            win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
            print(f"  [关闭外部窗口] 已发送 WM_CLOSE (hwnd=0x{hwnd:08X})，等待关闭...")

            # 最多等 1 秒，每 100ms 检查一次
            closed = False
            for _ in range(10):
                time.sleep(0.1)
                try:
                    QApplication.processEvents()
                except Exception:
                    pass
                try:
                    if not win32gui.IsWindow(hwnd):
                        closed = True
                        break
                except Exception:
                    closed = True
                    break

            if closed:
                print(f"  [关闭外部窗口] 【对了】 已正常关闭")
                return

            # ===== 第二步：强制结束进程 =====
            if pid is None:
                print(f"  [关闭外部窗口] 无法获取 PID，放弃强制关闭")
                return
            try:
                handle = win32api.OpenProcess(win32con.PROCESS_TERMINATE, False, pid)
                win32api.TerminateProcess(handle, 0)
                win32api.CloseHandle(handle)
                print(f"  [关闭外部窗口] 【对了】 已强制结束进程 PID={pid}")
            except Exception as e:
                print(f"  [关闭外部窗口] 【错了】 强制结束失败: {e}")

        except Exception as e:
            print(f"  [关闭外部窗口] 出错: {e}")
            import traceback
            traceback.print_exc()

    def _do_mouse_event(self, event_type):
        """执行鼠标事件：click/double/press/release"""
        if sys.platform != 'win32':
            return
        try:
            import ctypes
            user32 = ctypes.windll.user32
            MOUSEEVENTF_LEFTDOWN = 0x0002
            MOUSEEVENTF_LEFTUP = 0x0004

            if event_type == "click":
                user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
                time.sleep(0.02)
                user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
                print(f"  [鼠标事件] 单击")
            elif event_type == "double":
                for _ in range(2):
                    user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
                    time.sleep(0.02)
                    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
                    time.sleep(0.05)
                print(f"  [鼠标事件] 双击")
            elif event_type == "press":
                user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
                # 记录按下状态（供后续 mouse_move 保持）
                self._mouse_left_held = True
                print(f"  [鼠标事件] 按下（保持按下状态）")
            elif event_type == "release":
                user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
                # 清除按下状态
                self._mouse_left_held = False
                print(f"  [鼠标事件] 抬起")
        except Exception as e:
            print(f"  [鼠标事件] 执行失败: {e}")

    def smooth_move_mouse(self, start_x, start_y, target_x, target_y, duration=0.5):
        """平滑移动鼠标"""
        steps = 60
        delay = duration / steps

        for i in range(steps + 1):
            t = i / steps
            if t < 0.5:
                ease_t = 2 * t * t
            else:
                t = t * 2 - 1
                ease_t = 1 - (1 - t) * (1 - t) / 2

            current_x = start_x + (target_x - start_x) * ease_t
            current_y = start_y + (target_y - start_y) * ease_t

            win32api.SetCursorPos((int(current_x), int(current_y)))
            time.sleep(delay)

    def execute_simulate_keypress(self, params):
        """模拟按键 - 支持test.py快捷键风格 (Alt代替Win)"""
        print(f"执行命令: 模拟按键, 参数: {params}")

        if sys.platform != 'win32':
            return

        try:
            # ===== 新增：检查是否为 test.py 风格的快捷键 (Alt+字母) =====
            # test.py 中的快捷键格式: alt+r, alt+e, alt+t, alt+i, alt+c, alt+d, alt+f4, alt+f5, alt+l, alt+q, alt+n, alt+s
            import re
            test_style_pattern = r'^alt\+([a-z0-9])$'
            test_style_match = re.match(test_style_pattern, params.lower().strip())

            if test_style_match:
                # 这是 test.py 风格的快捷键 (Alt+字母)
                key_char = test_style_match.group(1)
                print(f"  检测到 test.py 风格快捷键: Alt+{key_char.upper()}")
                self._execute_test_style_hotkey(key_char)
                return

            # ===== 原有的按键模拟逻辑 =====
            keys = params.split('+')
            modifier_keys = []

            for key in keys[:-1]:
                key = key.strip()
                if key in self.modifier_map:
                    vk_code = self.modifier_map[key]
                    win32api.keybd_event(vk_code, 0, 0, 0)
                    modifier_keys.append(vk_code)
                    time.sleep(0.01)

            main_key = keys[-1].strip()
            if main_key in self.key_map:
                vk_code = self.key_map[main_key]
                win32api.keybd_event(vk_code, 0, 0, 0)
                time.sleep(0.05)
                win32api.keybd_event(vk_code, 0, win32con.KEYEVENTF_KEYUP, 0)
            else:
                if len(main_key) == 1:
                    ascii_code = ord(main_key.upper())
                    win32api.keybd_event(ascii_code, 0, 0, 0)
                    time.sleep(0.05)
                    win32api.keybd_event(ascii_code, 0, win32con.KEYEVENTF_KEYUP, 0)
                else:
                    print(f"未知按键: {main_key}")

            time.sleep(0.05)
            for vk_code in modifier_keys:
                win32api.keybd_event(vk_code, 0, win32con.KEYEVENTF_KEYUP, 0)

            print(f"已模拟按键: {params}")

        except Exception as e:
            print(f"模拟按键失败: {e}")

    def execute_type_text(self, params):
        """执行打字录入命令 - 使用 SendInput 直接注入 Unicode 字符，不使用剪贴板"""
        print(f"执行命令: 打字录入, 参数: {params}")

        if sys.platform != 'win32':
            print("  仅支持 Windows 平台")
            return

        try:
            import json
            import time
            import threading
            import ctypes
            from ctypes import wintypes

            # ===== 解析参数 =====
            content = ""
            interval = 200

            if "content=" in params:
                content_match = re.search(r'content=(.+?)(?:;interval=|$)', params, re.DOTALL)
                if content_match:
                    content_str = content_match.group(1).strip()
                    try:
                        content = json.loads(content_str)
                    except Exception:
                        content = content_str
            if "interval=" in params:
                interval_match = re.search(r'interval=(\d+)', params)
                if interval_match:
                    try:
                        interval = int(interval_match.group(1))
                    except ValueError:
                        interval = 200

            if not content:
                print("  打字内容为空，跳过")
                return

            print(f"  打字内容: {repr(content)}，字符间隔: {interval}ms")

            # ===== 修正 ctypes 结构体定义（必须包含 MOUSEINPUT 和 HARDWAREINPUT） =====
            if ctypes.sizeof(ctypes.c_void_p) == 8:
                ULONG_PTR = ctypes.c_ulonglong
            else:
                ULONG_PTR = ctypes.c_ulong

            class MOUSEINPUT(ctypes.Structure):
                _fields_ = [
                    ("dx", wintypes.LONG),
                    ("dy", wintypes.LONG),
                    ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD),
                    ("dwExtraInfo", ULONG_PTR)
                ]

            class KEYBDINPUT(ctypes.Structure):
                _fields_ = [
                    ("wVk", wintypes.WORD),
                    ("wScan", wintypes.WORD),
                    ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD),
                    ("dwExtraInfo", ULONG_PTR)
                ]

            class HARDWAREINPUT(ctypes.Structure):
                _fields_ = [
                    ("uMsg", wintypes.DWORD),
                    ("wParamL", wintypes.WORD),
                    ("wParamH", wintypes.WORD)
                ]

            class INPUT(ctypes.Structure):
                class _I(ctypes.Union):
                    _fields_ = [
                        ("mi", MOUSEINPUT),
                        ("ki", KEYBDINPUT),
                        ("hi", HARDWAREINPUT)
                    ]
                _anonymous_ = ("i",)
                _fields_ = [("type", wintypes.DWORD), ("i", _I)]

            SendInput = ctypes.windll.user32.SendInput
            SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
            SendInput.restype = wintypes.UINT

            KEYEVENTF_UNICODE = 0x0004
            KEYEVENTF_KEYUP = 0x0002
            INPUT_KEYBOARD = 1

            # 打印一次结构体大小，确认正确（64位系统应该为 40）
            print(f"  [调试] INPUT 结构体大小: {ctypes.sizeof(INPUT)} 字节（64位系统应为 40）")

            def send_unicode_char(ch):
                """发送单个 Unicode 字符"""
                encoded = ch.encode('utf-16-le')
                for i in range(0, len(encoded), 2):
                    scan = int.from_bytes(encoded[i:i+2], 'little')

                    inp_down = INPUT()
                    inp_down.type = INPUT_KEYBOARD
                    inp_down.ki.wVk = 0
                    inp_down.ki.wScan = scan
                    inp_down.ki.dwFlags = KEYEVENTF_UNICODE
                    inp_down.ki.time = 0
                    inp_down.ki.dwExtraInfo = 0

                    inp_up = INPUT()
                    inp_up.type = INPUT_KEYBOARD
                    inp_up.ki.wVk = 0
                    inp_up.ki.wScan = scan
                    inp_up.ki.dwFlags = KEYEVENTF_UNICODE | KEYEVENTF_KEYUP
                    inp_up.ki.time = 0
                    inp_up.ki.dwExtraInfo = 0

                    res1 = SendInput(1, ctypes.byref(inp_down), ctypes.sizeof(INPUT))
                    time.sleep(0.005)
                    res2 = SendInput(1, ctypes.byref(inp_up), ctypes.sizeof(INPUT))

                    if res1 == 0 or res2 == 0:
                        err = ctypes.get_last_error()
                        print(f"  [警告] SendInput 失败: 字符={ch!r}, scan=0x{scan:04X}, "
                              f"res1={res1}, res2={res2}, 错误码={err}")

            def typing_thread():
                try:
                    for ch in content:
                        if not getattr(self.player, 'running', True):
                            break
                        send_unicode_char(ch)
                        time.sleep(interval / 1000.0)
                    print(f"  打字录入完成: {len(content)} 个字符")
                except Exception as e:
                    print(f"  打字录入线程出错: {e}")
                    import traceback
                    traceback.print_exc()

            threading.Thread(target=typing_thread, daemon=True).start()

        except Exception as e:
            print(f"打字录入失败: {e}")
            import traceback
            traceback.print_exc()

    def _execute_test_style_hotkey(self, key_char):
        """执行 test.py 风格的快捷键 (Alt+字母)，直接执行对应的命令"""
        try:
            # ===== test.py 快捷键映射表 =====
            # 将 Alt+字母 映射为实际要执行的命令
            test_style_commands = {
                'r': 'cmd',  # Alt+R -> 运行
                'e': 'explorer',  # Alt+E -> 文件资源管理器
                't': 'taskmgr',  # Alt+T -> 任务管理器
                'i': 'ms-settings:',  # Alt+I -> 设置
                'c': 'control',  # Alt+C -> 控制面板
                'd': 'cmd',  # Alt+D -> 命令提示符
                'l': 'rundll32.exe user32.dll,LockWorkStation',  # Alt+L -> 锁屏
                'q': 'calc',  # Alt+Q -> 计算器
                'n': 'notepad',  # Alt+N -> 记事本
                's': 'snippingtool',  # Alt+S -> 截图工具
            }

            # 特殊处理 Alt+F4 和 Alt+F5
            if key_char.lower() == 'f4':
                print(f"  执行 Alt+F4: 关闭当前窗口")
                # 模拟 Alt+F4
                win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
                time.sleep(0.02)
                win32api.keybd_event(win32con.VK_F4, 0, 0, 0)
                time.sleep(0.05)
                win32api.keybd_event(win32con.VK_F4, 0, win32con.KEYEVENTF_KEYUP, 0)
                time.sleep(0.02)
                win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
                return
            elif key_char.lower() == 'f5':
                print(f"  执行 Alt+F5: 重启电脑")
                # 使用 shutdown 命令重启
                subprocess.run(['shutdown', '/r', '/t', '0'], shell=True)
                return

            # 检查是否有对应的命令
            key_lower = key_char.lower()
            if key_lower in test_style_commands:
                command = test_style_commands[key_lower]
                print(f"  执行命令: {command}")

                # 执行命令
                if command.startswith('rundll32'):
                    subprocess.run(command.split())
                elif 'ms-settings:' in command:
                    subprocess.run(['start', command], shell=True)
                else:
                    subprocess.Popen(command, shell=True)
            else:
                # 如果不是预定义的快捷键，则模拟按键
                print(f"  未找到预定义命令，模拟按键: Alt+{key_char.upper()}")
                vk_key = self.key_map.get(key_char.upper())
                if not vk_key:
                    print(f"  未知按键: {key_char}")
                    return

                win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
                time.sleep(0.02)
                win32api.keybd_event(vk_key, 0, 0, 0)
                time.sleep(0.05)
                win32api.keybd_event(vk_key, 0, win32con.KEYEVENTF_KEYUP, 0)
                time.sleep(0.02)
                win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)

        except Exception as e:
            print(f"  执行 test.py 风格快捷键失败: {e}")
            import traceback
            traceback.print_exc()

    def set_wallpaper_thread(self, actual_path):
        """在独立线程中设置壁纸"""
        try:
            SPI_SETDESKWALLPAPER = 20
            SPIF_UPDATEINIFILE = 0x01
            SPIF_SENDWININICHANGE = 0x02

            result = ctypes.windll.user32.SystemParametersInfoW(
                SPI_SETDESKWALLPAPER,
                0,
                actual_path,
                SPIF_UPDATEINIFILE | SPIF_SENDWININICHANGE
            )

            if result:
                print(f"已设置桌面背景: {actual_path}")
            else:
                print(f"设置桌面背景失败")
        except Exception as e:
            print(f"设置桌面背景失败: {e}")

    def execute_set_wallpaper(self, params):
        """设置桌面背景 - 支持 mpv 原理（视频/图片）和传统原理（仅图片）"""
        print(f"执行命令: 设置桌面背景, 参数: {params}")

        if sys.platform != 'win32':
            print("  仅支持 Windows 平台")
            return

        try:
            # ===== 参数解析 =====
            principle = "mpv原理"
            file_path = ""
            volume = 0
            loop = True
            lifetime = 0
            destroy_on_finish = False

            # 兼容旧格式（直接是路径）
            if "principle=" in params:
                parts = params.split(";")
                for part in parts:
                    if "=" in part:
                        key, value = part.split("=", 1)
                        key = key.strip()
                        value = value.strip()
                        if key == "principle":
                            principle = value
                        elif key == "path":
                            file_path = value
                        elif key == "volume":
                            try:
                                volume = int(value)
                            except Exception:
                                volume = 0
                        elif key == "loop":
                            loop = value.lower() == "true"
                        elif key == "lifetime":
                            try:
                                lifetime = int(value)
                            except Exception:
                                lifetime = 0
                        elif key == "destroy_on_finish":
                            destroy_on_finish = value.lower() == "true"
            else:
                # 旧格式：整个字符串作为路径，默认传统原理
                file_path = params.strip()
                if file_path.startswith('set_wallpaper:'):
                    file_path = file_path[14:].strip()
                principle = "传统原理"
                print(f"  [兼容] 检测到旧格式参数，使用传统原理")

            if not file_path:
                print("  错误: 未指定壁纸文件路径")
                return

            # 判断是否为视频文件
            video_exts = ['.mp4', '.avi', '.mov', '.mkv', '.wmv', '.flv', '.webm', '.m4v']
            ext = os.path.splitext(file_path)[1].lower()
            is_video = ext in video_exts

            # 查找实际文件
            actual_path = self.find_wallpaper_file(file_path)
            if not actual_path:
                print(f"  错误: 壁纸文件未找到: {file_path}")
                return

            print(f"  原理: {principle} | 文件: {os.path.basename(actual_path)} | "
                  f"视频: {is_video} | 音量: {volume} | 循环: {loop} | "
                  f"寿命: {lifetime}ms | 播放完成销毁: {destroy_on_finish}")

            # ===== 情况1：图片壁纸（无论什么原理，都用 SystemParametersInfo） =====
            if not is_video:
                print(f"  [图片壁纸] 使用 SystemParametersInfo 设置")
                actual_path_abs = os.path.abspath(actual_path)
                threading.Thread(target=self.set_wallpaper_thread,
                                 args=(actual_path_abs,), daemon=True).start()
                return

            # ===== 情况2：视频壁纸 =====
            if principle != "mpv原理":
                print(f"  [警告] 传统原理不支持视频壁纸，跳过")
                return

            # ===== mpv 原理视频壁纸 =====
            print(f"  [视频壁纸] 使用 mpv --wid=0 挂到桌面窗口")
            self._start_mpv_wallpaper(actual_path, volume, loop, lifetime, destroy_on_finish)

        except Exception as e:
            print(f"设置桌面背景失败: {e}")
            import traceback
            traceback.print_exc()

    def find_wallpaper_file(self, file_path):
        """查找壁纸文件（支持 img 和 video 目录）"""
        if os.path.exists(file_path):
            return file_path

        filename = os.path.basename(file_path)
        possible_paths = [
            os.path.join(os.path.dirname(__file__), "img", filename),
            os.path.join(os.path.dirname(__file__), "video", filename),
            os.path.join(os.getcwd(), "img", filename),
            os.path.join(os.getcwd(), "video", filename),
            os.path.join(os.path.dirname(__file__), filename),
            os.path.join(os.getcwd(), filename),
            filename
        ]

        for path in possible_paths:
            if os.path.exists(path):
                return path

        return None

    def _start_mpv_wallpaper(self, video_path, volume, loop, lifetime, destroy_on_finish):
        """使用 mpv --wid=0 启动视频壁纸（原理照搬 视频壁纸.py）"""
        try:
            # 先停止之前的 mpv 壁纸
            self._stop_mpv_wallpaper()

            # ===== 查找 mpv（委托给 player） =====
            mpv_path = self.player._find_mpv_exe()
            if not mpv_path:
                print("  【错了】 找不到 mpv 可执行文件")
                print("  请将 mpv 解压后放到 runCZE\\ 目录下。")
                return

            # ===== 构建 mpv 命令（完全照搬 视频壁纸.py） =====
            cmd = [
                mpv_path,
                "--wid=0",              # 关键：挂到桌面窗口
                "--no-border",
                "--no-osc",
                "--no-input-default-bindings",
                "--no-input-cursor",
                f"--volume={int(volume)}",
                "--hwdec=auto",
                "--really-quiet",
            ]

            if loop:
                cmd.append("--loop=inf")

            cmd.append(video_path)

            print(f"  [mpv壁纸] 启动命令: {' '.join(cmd)}")

            creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0

            # ===== 把进程/定时器都挂到 player 上，避免跨对象引用混乱 =====
            self.player._mpv_wallpaper_process = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )
            print(f"  [mpv壁纸] 已启动 (PID={self.player._mpv_wallpaper_process.pid})")

            # ===== 处理"壁纸寿命" =====
            if lifetime and int(lifetime) > 0:
                def _kill_after_lifetime():
                    print(f"  [mpv壁纸] 寿命 {lifetime}ms 已到，停止壁纸")
                    self._stop_mpv_wallpaper()

                self.player._mpv_wallpaper_lifetime_timer = QTimer()
                self.player._mpv_wallpaper_lifetime_timer.setSingleShot(True)
                self.player._mpv_wallpaper_lifetime_timer.timeout.connect(_kill_after_lifetime)
                self.player._mpv_wallpaper_lifetime_timer.start(int(lifetime))
                print(f"  [mpv壁纸] 已设置寿命: {lifetime}ms")

            # ===== 处理"视频播放完成就销毁" =====
            if (not loop) and destroy_on_finish:
                proc_ref = self.player._mpv_wallpaper_process

                def _check_process_finished():
                    if self.player._mpv_wallpaper_process is None:
                        return
                    if self.player._mpv_wallpaper_process is not proc_ref:
                        return
                    rc = proc_ref.poll()
                    if rc is not None:
                        print(f"  [mpv壁纸] 视频播放完成 (returncode={rc})，壁纸已销毁")
                        self.player._mpv_wallpaper_process = None
                    else:
                        QTimer.singleShot(500, _check_process_finished)

                QTimer.singleShot(500, _check_process_finished)
                print(f"  [mpv壁纸] 已开启播放完成检测（非循环）")

        except Exception as e:
            print(f"  启动 mpv 壁纸失败: {e}")
            import traceback
            traceback.print_exc()

    def _stop_mpv_wallpaper(self):
        """停止 mpv 视频壁纸（进程与定时器都挂在 player 上）"""
        # 停止寿命定时器
        timer = getattr(self.player, '_mpv_wallpaper_lifetime_timer', None)
        if timer is not None:
            try:
                timer.stop()
            except Exception:
                pass
            self.player._mpv_wallpaper_lifetime_timer = None

        proc = getattr(self.player, '_mpv_wallpaper_process', None)
        if proc is None:
            return

        if proc.poll() is None:
            try:
                print(f"  [mpv壁纸] 正在停止 (PID={proc.pid})")
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    print(f"  [mpv壁纸] 超时，强制 kill")
                    proc.kill()
                    try:
                        proc.wait(timeout=1)
                    except Exception:
                        pass
            except Exception as e:
                print(f"  [mpv壁纸] 停止失败: {e}")

        self.player._mpv_wallpaper_process = None

    def execute_custom_cmd(self, params):
        """执行自定义CMD命令"""
        print(f"执行命令: 自定义CMD, 参数: {params}")

        try:
            def cmd_thread():
                result = subprocess.run(
                    params,
                    shell=True,
                    capture_output=True,
                    text=True,
                    creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
                )
                print(f"命令输出: {result.stdout}")
                if result.stderr:
                    print(f"命令错误: {result.stderr}")

            threading.Thread(target=cmd_thread, daemon=True).start()

        except Exception as e:
            print(f"执行CMD命令失败: {e}")

    def _close_video_by_class(self, params):
        """通过 class 名称关闭视频"""
        # 解析 class 名称
        class_name = ""
        if params:
            for param in params.split(':'):
                if '=' in param:
                    key, value = param.split('=', 1)
                    if key.strip() == 'class':
                        class_name = value.strip()
                        break

        if not class_name:
            print(f"  未找到 class 参数: {params}")
            return

        print(f"  关闭视频窗口, class: {class_name}")

        # 查找 PID
        pid_to_kill = None

        # 方式1: 从 _video_window_classes 获取 PID
        video_classes = getattr(self.player, '_video_window_classes', {})
        if class_name in video_classes:
            pid_to_kill = video_classes[class_name].get('pid')
            print(f"  从 _video_window_classes 获取到 PID: {pid_to_kill}")

        # 方式2: 从 named_windows 中的占位符获取
        if pid_to_kill is None and class_name in self.player.named_windows:
            window = self.player.named_windows[class_name]
            if hasattr(window, '_pid'):
                pid_to_kill = window._pid
                print(f"  从 VideoPlaceholder 获取到 PID: {pid_to_kill}")

        # 如果有 PID，使用 taskkill 强制结束
        if pid_to_kill and sys.platform == 'win32':
            print(f"  使用 taskkill 结束进程 PID: {pid_to_kill}")
            try:
                subprocess.run(
                    ['taskkill', '/F', '/PID', str(pid_to_kill)],
                    capture_output=True,
                    timeout=3
                )
                print(f"  taskkill 已执行")
            except Exception as e:
                print(f"  taskkill 失败: {e}")
        else:
            print(f"  未找到 PID，调用 stop_video_player()")
            if self.player:
                self.player.stop_video_player()

        # 清理注册信息
        if class_name in self.player.named_windows:
            del self.player.named_windows[class_name]
        if class_name in video_classes:
            del video_classes[class_name]
        if self.player.video_player_process:
            try:
                if self.player.video_player_process.poll() is None:
                    self.player.video_player_process.terminate()
                    self.player.video_player_process.wait(timeout=1)
            except:
                pass
            self.player.video_player_process = None

        print(f"  视频窗口 {class_name} 已关闭")

    def execute_code(self, params):
        """执行 Python 代码（全局命令）"""
        print(f"执行命令: 执行代码, 参数长度: {len(params)}")

        try:
            # 解析 code 参数
            code_pattern = r'code=(.+)'
            code_match = re.search(code_pattern, params)

            if not code_match:
                print("  错误: 未找到 code 参数")
                return

            code_str = code_match.group(1)

            # 尝试解析 JSON 字符串（可能被转义）
            try:
                code_content = json.loads(code_str)
            except:
                # 如果不是 JSON，直接使用字符串
                code_content = code_str

            if not code_content or not code_content.strip():
                print("  错误: 代码内容为空")
                return

            print(f"  准备执行 Python 代码，长度: {len(code_content)} 字符")

            # 在主线程中执行代码（使用 QTimer）
            from functools import partial
            QTimer.singleShot(0, partial(self._execute_code_in_main_thread, code_content))

        except Exception as e:
            print(f"  执行代码失败: {e}")
            import traceback
            traceback.print_exc()

    def _execute_code_in_main_thread(self, code_content):
        """在主线程中执行 Python 代码"""
        try:
            print(f"  [执行代码] 开始执行...")

            # 创建执行环境
            exec_globals = {
                '__name__': '__main__',
                '__builtins__': __builtins__,
                'QApplication': QApplication,
                'QWidget': QWidget,
                'QLabel': QLabel,
                'QPushButton': QPushButton,
                'QVBoxLayout': QVBoxLayout,
                'QHBoxLayout': QHBoxLayout,
                'QTimer': QTimer,
                'QThread': QThread,
                'QPropertyAnimation': QPropertyAnimation,
                'QEasingCurve': QEasingCurve,
                'Qt': Qt,
                'QPoint': QPoint,
                'QColor': QColor,
                'QFont': QFont,
                'QPainter': QPainter,
                'QMessageBox': QMessageBox,
                'QSystemTrayIcon': QSystemTrayIcon,
                'QMenu': QMenu,
                'QAction': QAction,
                'QStyle': QStyle,
                'QSizePolicy': QSizePolicy,
                'QParallelAnimationGroup': QParallelAnimationGroup,
                'QAbstractAnimation': QAbstractAnimation,
                'QMetaObject': QMetaObject,
                'Q_ARG': Q_ARG,
                'QPixmap': QPixmap,
                'QImage': QImage,
                'QIcon': QIcon,
                'QPainterPath': QPainterPath,
                'QRegion': QRegion,
                'QMovie': QMovie,
                'QSvgRenderer': QSvgRenderer,
                'QFrame': QFrame,
                'QMainWindow': QMainWindow,
                'QApplication': QApplication,
                'app': QApplication.instance(),
                'player': self.player,
                'self': self,
                'print': print,
            }

            # 添加常用模块
            import sys
            import os
            import time
            import math
            import random
            import json
            import re
            exec_globals['sys'] = sys
            exec_globals['os'] = os
            exec_globals['time'] = time
            exec_globals['math'] = math
            exec_globals['random'] = random
            exec_globals['json'] = json
            exec_globals['re'] = re

            # 执行代码
            exec(code_content, exec_globals)

            print(f"  [执行代码] 执行完成")

        except Exception as e:
            print(f"  [执行代码] 执行失败: {e}")
            import traceback
            traceback.print_exc()

    # ==================== 阵列变换命令执行 ====================

    def execute_array_transform(self, params):
        """执行阵列变换命令

        参数格式：
            data={"group": "编组A", "array_type": "直线阵列",
                  "angle": 30, "spacing": {"value": 50, "unit": "rpx"},
                  "duration": 300, ...}
        """
        print(f"执行命令: 阵列变换, 参数: {params}")

        try:
            # 1) 解析 data JSON
            data = self._parse_array_transform_data(params)
            if data is None:
                print("  [阵列变换] 解析参数失败")
                return

            group_name = data.get('group', '')
            if not group_name:
                print("  [阵列变换] 缺少 group 字段")
                return

            # 2) 读取 duration（可配，默认 300ms）
            try:
                duration = int(data.get('duration', 300))
            except (ValueError, TypeError):
                duration = 300
            duration = max(50, min(5000, duration))

            # 3) 构建运行时阵列定义
            array_def = self._build_array_def_from_data(data)
            if array_def is None:
                print("  [阵列变换] 构建阵列定义失败")
                return

            # 4) 委托给 ArrayRuntime（在主线程中执行）
            runtime = getattr(self.player, 'array_runtime', None)
            if runtime is None:
                print("  [阵列变换] player 没有 array_runtime")
                return

            from functools import partial
            QTimer.singleShot(
                0,
                partial(runtime.apply_array_transform, array_def, duration)
            )

        except Exception as e:
            print(f"  [阵列变换] 执行失败: {e}")
            import traceback
            traceback.print_exc()

    def _parse_array_transform_data(self, params):
        """解析 array_transform 命令的 data 参数，返回 dict 或 None。"""
        try:
            m = re.search(r'data=(.+)', params, re.DOTALL)
            if not m:
                print(f"  [阵列变换] 未找到 data= 参数")
                return None

            data_str = m.group(1).strip()
            data = json.loads(data_str)

            if not isinstance(data, dict):
                print(f"  [阵列变换] data 不是字典: {type(data)}")
                return None
            return data
        except Exception as e:
            print(f"  [阵列变换] 解析 data 失败: {e}")
            return None

    def _build_array_def_from_data(self, data):
        """从解析出的 data 构建运行时阵列定义字典。"""
        try:
            arr_type = data.get('array_type', '直线阵列')
            arr_def = {
                'group': data.get('group', ''),
                'type': arr_type,
                'angle': data.get('angle', 0),
                'spacing': data.get('spacing', {'value': 50, 'unit': 'rpx'}),
                'easing': data.get('easing', 'ease_in_out'),
            }

            # ===== 关键修复：从 target_array_key 继承原始阵列的位置与形状字段 =====
            # 说明：
            #   · 位置字段在新结构里叫 bound_positions（按编组名索引的字典），
            #     旧结构里叫 position（已弃用）。两者都搬
            #   · runCZE 的 ArrayRuntime._resolve_origin 会优先读 bound_positions[编组名]，
            #     读不到才回退 position，再读不到就回退屏幕中心
            #   · 命令 data 里没显式覆盖的形状字段（anchor / offset / radius_x / ...）
            #     也一并继承，保证运行时与主编辑器预览一致
            target_key = data.get('target_array_key', '')
            if target_key and self.player is not None:
                original = self._load_original_array_by_key(target_key)
                if isinstance(original, dict):
                    # ---- 位置：优先 bound_positions（新），其次 position（旧）----
                    if 'bound_positions' in original:
                        arr_def['bound_positions'] = original['bound_positions']
                    if 'position' in original:
                        arr_def['position'] = original['position']
                    # ---- 形状相关字段：命令 data 里没显式覆盖的，从原始阵列继承 ----
                    for _k in ('anchor', 'offset', 'radius_x', 'radius_y', 'unit',
                               'fill', 'sides', 'anchors',
                               'points', 'scale', 'svg_data', 'svg_filename',
                               'debug_line'):
                        if _k not in data and _k in original:
                            arr_def[_k] = original[_k]

            if arr_type in ('直线阵列', '贝塞尔曲线阵列'):
                arr_def['anchor'] = data.get('anchor', arr_def.get('anchor', '中'))
                arr_def['offset'] = data.get('offset', arr_def.get('offset', {'value': 0, 'unit': 'rpx'}))
                if arr_type == '贝塞尔曲线阵列':
                    arr_def['anchors'] = data.get('anchors', arr_def.get('anchors', []))
            elif arr_type == '环形阵列':
                arr_def['radius_x'] = data.get('radius_x', arr_def.get('radius_x', 200))
                arr_def['radius_y'] = data.get('radius_y', arr_def.get('radius_y', 200))
                arr_def['unit'] = data.get('unit', arr_def.get('unit', 'rpx'))
                arr_def['fill'] = bool(data.get('fill', arr_def.get('fill', False)))
            elif arr_type == '多边形阵列':
                arr_def['sides'] = data.get('sides', arr_def.get('sides', 6))
                arr_def['radius_x'] = data.get('radius_x', arr_def.get('radius_x', 200))
                arr_def['radius_y'] = data.get('radius_y', arr_def.get('radius_y', 200))
                arr_def['unit'] = data.get('unit', arr_def.get('unit', 'rpx'))
                arr_def['fill'] = bool(data.get('fill', arr_def.get('fill', False)))
            elif arr_type == '极坐标阵列':
                # 极坐标阵列：挂载点列表（间距已在上面通用字段里）
                pts = data.get('points', arr_def.get('points', []))
                if not isinstance(pts, list):
                    pts = []
                arr_def['points'] = pts
            elif arr_type == 'SVG阵列':
                # SVG 阵列：base64 内容 + 文件名 + 缩放
                try:
                    arr_def['scale'] = float(
                        data.get('scale', arr_def.get('scale', 1.0))
                    )
                except (TypeError, ValueError):
                    arr_def['scale'] = 1.0
                arr_def['svg_data'] = data.get('svg_data', arr_def.get('svg_data', '')) or ''
                arr_def['svg_filename'] = data.get('svg_filename', arr_def.get('svg_filename', '')) or ''

            return arr_def
        except Exception as e:
            print(f"  [阵列变换] 构建阵列定义失败: {e}")
            return None

    def _load_original_array_by_key(self, target_key):
        """根据 target_array_key 加载原始阵列定义

        支持：
          - 'project::array_001'       → 从工程内置阵列里按 id 查找
          - 'global::<文件完整路径>'    → 从 .CZArray 文件读取
        找不到时返回 None
        """
        if not target_key or not isinstance(target_key, str):
            return None
        try:
            if target_key.startswith('project::'):
                arr_id = target_key.split('::', 1)[1]
                # 优先从 ArrayRuntime 里找
                rt = getattr(self.player, 'array_runtime', None)
                if rt is not None:
                    for a in (getattr(rt, 'arrays', None) or []):
                        if isinstance(a, dict) and a.get('id') == arr_id:
                            return a
                # 兜底：从 player.arrays 里找
                for a in (getattr(self.player, 'arrays', None) or []):
                    if isinstance(a, dict) and a.get('id') == arr_id:
                        return a
            elif target_key.startswith('global::'):
                file_path = target_key.split('::', 1)[1]
                if os.path.isfile(file_path):
                    with open(file_path, 'r', encoding='utf-8') as f:
                        loaded = json.load(f)
                    if isinstance(loaded, dict):
                        return loaded
        except Exception as e:
            print(f"  [阵列变换] 加载原始阵列失败: {e}")
        return None


# ============================================================
# ArrayRuntime - 阵列运行时管理器（弹窗按阵列绿点摆位）
# ============================================================
class ArrayRuntime:
    """运行时根据阵列定义计算弹窗位置

    工作流程：
      1. load_all_arrays(data['arrays']) 加载阵列定义
      2. 弹窗创建前 is_group_captured(group) 判断是否被接管
      3. 被接管时 allocate_slot(group, popup_id) 拿槽位 + 坐标
      4. 弹窗关闭时 release_slot(popup_id) 释放槽位
    """

    def __init__(self, player):
        self.player = player
        self.arrays = []
        self.group_to_array = {}
        self.slots = {}            # group_name -> [popup_id 或 None]
        self.popup_slot_map = {}   # popup_id -> (group_name, slot_index)

    def load_all_arrays(self, arrays_data):
        self.arrays = []
        self.group_to_array = {}
        self.slots = {}
        self.popup_slot_map = {}
        if not arrays_data:
            return
        if isinstance(arrays_data, dict):
            arrays_data = list(arrays_data.values())
        if not isinstance(arrays_data, (list, tuple)):
            return
        for arr in arrays_data:
            if not isinstance(arr, dict):
                continue
            self.arrays.append(arr)
            for g in arr.get('bound_groups', []) or []:
                if isinstance(g, str) and g:
                    self.group_to_array[g] = arr

    def is_group_captured(self, group_name):
        if not group_name:
            return False
        return group_name in self.group_to_array

    def get_array_for_group(self, group_name):
        return self.group_to_array.get(group_name)

    def _count_group_notes(self, group_name):
        count = 0
        for note in getattr(self.player, 'notes', []) or []:
            if not isinstance(note, dict):
                continue
            cze = note.get('cze_makers')
            if isinstance(cze, dict) and cze.get('window_group') == group_name:
                count += 1
        return count

    def allocate_slot(self, group_name, popup_id):
        arr = self.group_to_array.get(group_name)
        if not arr:
            return None, None
        N = self._count_group_notes(group_name)
        if N <= 0:
            return None, None
        if group_name not in self.slots:
            self.slots[group_name] = [None] * N
        slots = self.slots[group_name]

        idx = None
        for i in range(len(slots)):
            if slots[i] is None:
                idx = i
                break

        is_closed = arr.get('type') in ('环形阵列', '多边形阵列')
        if idx is None:
            if is_closed:
                idx = 0                 # 闭合图形：回绕
            else:
                idx = len(slots)
                slots.append(None)      # 非闭合：延伸

        slots[idx] = popup_id
        self.popup_slot_map[popup_id] = (group_name, idx)

        point = self._get_point_at(arr, idx, N, group_name)
        return idx, point

    def release_slot(self, popup_id):
        info = self.popup_slot_map.pop(popup_id, None)
        if not info:
            return
        group_name, idx = info
        slots = self.slots.get(group_name)
        if slots and 0 <= idx < len(slots) and slots[idx] == popup_id:
            slots[idx] = None

    def _get_point_at(self, arr, idx, N, group_name=None):
        points = self._compute_points(arr, N, group_name)
        if not points:
            return None
        if idx < len(points):
            return points[idx]
        arr_type = arr.get('type', '')
        if arr_type in ('直线阵列', '贝塞尔曲线阵列') and len(points) >= 2:
            last = points[-1]
            prev = points[-2]
            dx = last[0] - prev[0]
            dy = last[1] - prev[1]
            extra = idx - (len(points) - 1)
            return (last[0] + dx * extra, last[1] + dy * extra)
        return points[idx % len(points)]

    # ==================== 阵列变换运行时支持 ====================

    def apply_array_transform(self, array_def, duration_ms=300):
        """应用阵列变换：更新编组的阵列定义，并重排其当前弹窗

        参数：
            array_def: 完整的阵列定义字典，必须含 'group' 字段
            duration_ms: 重排动画时长（毫秒），默认 300
        """
        if not isinstance(array_def, dict):
            print(f"[阵列变换] 无效的阵列定义: {array_def}")
            return False

        group_name = array_def.get('group', '')
        if not group_name:
            print(f"[阵列变换] 阵列定义缺少 'group' 字段")
            return False

        arr_type = array_def.get('type', array_def.get('array_type', '直线阵列'))
        array_def['type'] = arr_type

        try:
            duration_ms = int(duration_ms)
        except (ValueError, TypeError):
            duration_ms = 300
        duration_ms = max(50, min(5000, duration_ms))

        # 从阵列定义里读缓动（编辑器保存的 easing 字段）
        easing_code = array_def.get('easing', 'ease_in_out')
        if easing_code not in ('linear', 'ease_in', 'ease_out', 'ease_in_out'):
            easing_code = 'ease_in_out'

        print(f"[阵列变换] ==============================================")
        print(f"[阵列变换] 应用阵列变换: group='{group_name}', type='{arr_type}', duration={duration_ms}ms, easing={easing_code}")

        # ===== 关键修复：先保存旧阵列，供 rearrange 对比角度 =====
        # 说明：
        #   rearrange_group_popups 内部要对比"旧角度 → 新角度"来决定走
        #   "逐帧旋转"还是"直线插值"。但 apply_array_transform 在调用它之前
        #   就把 self.group_to_array[group_name] 覆盖成了新阵列，导致
        #   rearrange 里 arr_new 和 arr_old 拿到的是同一个对象，
        #   角度对比结果永远是"无变化"，永远走直线插值
        #   这里提前把旧阵列存进 _prev_group_arrays，让 rearrange 能正确对比
        if not hasattr(self, '_prev_group_arrays'):
            self._prev_group_arrays = {}
        _old_arr = self.group_to_array.get(group_name)
        if _old_arr is not None:
            self._prev_group_arrays[group_name] = _old_arr
            try:
                _old_ang = _old_arr.get('angle', 0.0)
            except Exception:
                _old_ang = 0.0
            try:
                _new_ang = array_def.get('angle', 0.0)
            except Exception:
                _new_ang = 0.0
            print(f"[阵列变换] 已记录旧阵列: angle={_old_ang}° → 新 angle={_new_ang}°")

        # 1) 覆盖编组 -> 阵列的映射（slots 保留不动）
        self.group_to_array[group_name] = array_def
        print(f"[阵列变换] 已更新编组 '{group_name}' 的阵列定义")

        # 2) 重排该编组当前所有可见弹窗
        self.rearrange_group_popups(group_name, duration_ms, easing_code)

        print(f"[阵列变换] ==============================================")
        return True

    def _get_group_popups_sorted(self, group_name):
        """返回编组里所有弹窗，按 slot_index 排序
        只包含可见且未在关闭中的弹窗，并去重
        """
        popups = []
        seen_ids = set()

        def _maybe_add(w):
            if w is None:
                return
            wid = id(w)
            if wid in seen_ids:
                return
            if getattr(w, '_array_group_name', None) != group_name:
                return
            # 过滤正在关闭的
            if getattr(w, '_is_closing', False):
                return
            # 过滤不可见的
            try:
                if hasattr(w, 'isVisible') and not w.isVisible():
                    return
            except Exception:
                pass
            popups.append(w)
            seen_ids.add(wid)

        # 遍历 player.current_windows
        try:
            for w in getattr(self.player, 'current_windows', []) or []:
                _maybe_add(w)
        except Exception:
            pass

        # 遍历 player.named_windows
        try:
            named = getattr(self.player, 'named_windows', {}) or {}
            for _name, w in list(named.items()):
                _maybe_add(w)
        except Exception:
            pass

        # 按 slot_index 排序
        popups.sort(key=lambda w: getattr(w, '_array_slot_index', 0))
        return popups

    def _compute_group_anchor_point(self, arr, popups):
        """计算编组当前的对齐基准点

        规则：
          - 闭合图形（环形/多边形）→ 所有弹窗的平均中心
          - 非闭合图形（直线/贝塞尔）→ 按锚点选取对应弹窗的中心
        """
        if not popups:
            return None

        def _center_of(popup):
            try:
                x = popup.x()
                y = popup.y()
                w = popup.width() if hasattr(popup, 'width') else 0
                h = popup.height() if hasattr(popup, 'height') else 0
                return (x + w / 2.0, y + h / 2.0)
            except Exception:
                return None

        arr_type = arr.get('type', '直线阵列')
        is_closed = arr_type in ('环形阵列', '多边形阵列')

        if is_closed:
            total_x = 0.0
            total_y = 0.0
            count = 0
            for p in popups:
                c = _center_of(p)
                if c is not None:
                    total_x += c[0]
                    total_y += c[1]
                    count += 1
            if count == 0:
                return None
            return (total_x / count, total_y / count)

        # 非闭合：按锚点选取
        anchor = arr.get('anchor', '中')
        n = len(popups)
        if anchor == '左':
            idx = 0
        elif anchor == '右':
            idx = n - 1
        else:
            idx = n // 2
        return _center_of(popups[idx])

    def _compute_array_anchor_point(self, arr, points):
        """计算新阵列绿点的对齐基准点

        规则：
          - 闭合图形 → 所有绿点的平均中心
          - 非闭合图形 → 按锚点选取对应绿点
        """
        if not points:
            return None

        arr_type = arr.get('type', '直线阵列')
        is_closed = arr_type in ('环形阵列', '多边形阵列')

        if is_closed:
            total_x = 0.0
            total_y = 0.0
            for pt in points:
                total_x += pt[0]
                total_y += pt[1]
            return (total_x / len(points), total_y / len(points))

        anchor = arr.get('anchor', '中')
        n = len(points)
        if anchor == '左':
            idx = 0
        elif anchor == '右':
            idx = n - 1
        else:
            idx = n // 2
        return points[idx]

    def rearrange_group_popups(self, group_name, duration_ms=300, easing_code='ease_in_out'):
        """重排编组内所有当前可见弹窗

        语义（与主编辑器 Array.py 的预览完全一致）：
          - 如果新旧阵列角度不同 → 走"逐帧旋转"动画，
            每一帧重算阵列，弹窗跟着阵列走，模拟设计器拖角度滑块的效果
          - 如果角度没变但其他参数变了 → 走"直线插值"动画，
            直接算最终位置，弹窗直线过去
        """
        arr_new = self.group_to_array.get(group_name)
        if not arr_new:
            print(f"[阵列变换] 编组 '{group_name}' 没有阵列定义")
            return

        # 拿旧阵列（用于对比角度）
        arr_old = getattr(self, '_prev_group_arrays', {}).get(group_name, arr_new)
        # 记录本轮新阵列，供下次对比
        if not hasattr(self, '_prev_group_arrays'):
            self._prev_group_arrays = {}
        self._prev_group_arrays[group_name] = arr_new

        popups = self._get_group_popups_sorted(group_name)
        print(f"[阵列变换] 编组 '{group_name}' 当前有 {len(popups)} 个可见弹窗")

        if not popups:
            print(f"[阵列变换] 编组 '{group_name}' 没有可见弹窗，只更新配置")
            return

        N = len(popups)

        # ===== 角度对比（直接信任用户输入） =====
        # 说明：
        #   · 用户在命令里填多少角度，就转多少
        #   · 不做"最短路径"归一化，因为用户填的是"旋转量"而不是"最终角度值"
        #     填 40  → 转 40°
        #     填 360 → 转一圈
        #     填 760 → 转两圈零 40°
        #     填 -180 → 反向转 180°
        try:
            old_angle = float(arr_old.get('angle', 0.0))
        except (TypeError, ValueError):
            old_angle = 0.0
        try:
            new_angle = float(arr_new.get('angle', 0.0))
        except (TypeError, ValueError):
            new_angle = 0.0

        delta = new_angle - old_angle

        # ===== 判断走向 =====
        if abs(delta) > 1e-6:
            # ---- 走逐帧旋转 ----
            print(f"[阵列变换] 检测到角度变化: {old_angle}° → {new_angle}° "
                  f"(delta={delta}°)，走逐帧旋转动画")
            self._animate_array_rotation(
                popups, arr_old, arr_new, group_name,
                duration_ms, easing_code
            )
        else:
            # ---- 角度没变，走直线插值（可能其他参数变了，比如 radius）----
            print(f"[阵列变换] 角度无变化，走直线插值动画")
            points = self._compute_points(arr_new, N, group_name)
            if not points:
                print(f"[阵列变换] 编组 '{group_name}' 计算阵列点失败")
                return

            targets = []
            for i, popup in enumerate(popups):
                if i < len(points):
                    pt = points[i]
                else:
                    pt = self._get_point_at(arr_new, i, N, group_name)
                    if pt is None:
                        continue
                try:
                    w = popup.width() if hasattr(popup, 'width') else 0
                    h = popup.height() if hasattr(popup, 'height') else 0
                except Exception:
                    continue
                tx = int(round(pt[0] - w / 2.0))
                ty = int(round(pt[1] - h / 2.0))
                # 标题栏补偿
                try:
                    is_hollow = bool(getattr(popup, 'hollow_enabled', False))
                except Exception:
                    is_hollow = False
                if not is_hollow:
                    try:
                        _style = popup.style()
                        _tb = _style.pixelMetric(_style.PM_TitleBarHeight) if _style else 30
                        if _tb <= 0:
                            _tb = 30
                        ty += _tb
                    except Exception:
                        ty += 30
                targets.append((popup, tx, ty))

            self._animate_popups_to_targets(targets, duration_ms, easing_code)

    def _animate_popups_to_targets(self, targets, duration_ms, easing_code='ease_in_out'):
        """为一批弹窗启动位置动画（直线插值版）

        说明：
          - 这个方法是"起点 → 终点"直线插值，不重算阵列
          - 如果要做"绕着阵列原点转一圈"的效果，请用 _animate_array_rotation
          - 当前方法保留给不需要中途重算阵列的场景
        """
        if not targets:
            return

        try:
            from PyQt5.QtCore import (
                QPropertyAnimation, QEasingCurve, QPoint, QParallelAnimationGroup
            )
        except Exception as e:
            print(f"[阵列变换] 导入动画模块失败: {e}")
            return

        try:
            duration_ms = int(duration_ms)
        except (ValueError, TypeError):
            duration_ms = 300
        duration_ms = max(50, min(5000, duration_ms))

        # ===== 缓动曲线映射（与窗口位移动画保持一致） =====
        easing_map = {
            'linear': QEasingCurve.Linear,
            'ease_in': QEasingCurve.InQuad,
            'ease_out': QEasingCurve.OutQuad,
            'ease_in_out': QEasingCurve.InOutQuad,
        }
        easing_type = easing_map.get(easing_code, QEasingCurve.InOutQuad)

        # ===== 打断每个弹窗已有的阵列重排动画 =====
        for popup, _, _ in targets:
            try:
                anim = getattr(popup, '_array_anim', None)
                if anim is not None:
                    try:
                        anim.stop()
                    except Exception:
                        pass
                    popup._array_anim = None
                grp = getattr(popup, '_array_anim_group', None)
                if grp is not None:
                    try:
                        grp.stop()
                    except Exception:
                        pass
                    popup._array_anim_group = None
            except Exception:
                pass

        # ===== 创建并行动画组 =====
        group = QParallelAnimationGroup()

        # 判断弹窗是不是 Qt 窗口（视频框的占位符不是 QWidget，不能用 QPropertyAnimation）
        from PyQt5.QtWidgets import QWidget as _QW

        for popup, tx, ty in targets:
            try:
                cx = popup.x()
                cy = popup.y()
                if cx == tx and cy == ty:
                    continue

                # ===== 视频框占位符：不走 QPropertyAnimation，直接跳位置 =====
                if not isinstance(popup, _QW):
                    try:
                        popup.move(int(tx), int(ty))
                        popup._array_target_x = int(tx)
                        popup._array_target_y = int(ty)
                        popup._target_x = int(tx)
                        popup._target_y = int(ty)
                        print(f"  [阵列变换] 视频框直接移动到 ({tx}, {ty})")
                    except Exception as _e:
                        print(f"  [阵列变换] 视频框直接移动失败: {_e}")
                    continue

                anim = QPropertyAnimation(popup, b"pos")
                anim.setDuration(duration_ms)
                anim.setStartValue(QPoint(cx, cy))
                anim.setEndValue(QPoint(int(tx), int(ty)))
                anim.setEasingCurve(easing_type)

                group.addAnimation(anim)
                popup._array_anim = anim
                popup._array_anim_group = group

                popup._array_target_x = int(tx)
                popup._array_target_y = int(ty)
                popup._target_x = int(tx)
                popup._target_y = int(ty)
            except Exception as e:
                print(f"[阵列变换] 创建弹窗动画失败: {e}")

        if group.animationCount() == 0:
            print(f"[阵列变换] 所有弹窗已在目标位置，无需动画")
            return

        def _on_finished():
            for popup, _, _ in targets:
                try:
                    popup._array_anim = None
                    popup._array_anim_group = None
                except Exception:
                    pass

        try:
            group.finished.connect(_on_finished)
        except Exception:
            pass

        try:
            group.start()
            print(f"[阵列变换] 启动 {group.animationCount()} 个弹窗的重排动画 "
                  f"({duration_ms}ms, easing={easing_code})")
        except Exception as e:
            print(f"[阵列变换] 启动动画失败: {e}")

    def _animate_array_rotation(self, popups, arr_old, arr_new, group_name,
                                duration_ms=300, easing_code='ease_in_out'):
        """为一批弹窗做"沿阵列原点旋转"的逐帧动画（刚体旋转）

        起点策略（关键）：
          · 优先：读每个弹窗的**当前位置**作为起点 → 保证连续旋转无缝衔接
          · 兜底：如果弹窗数量和 arr_old 计算的点数不一致（新增/删除弹窗），
                  退回 _compute_points(arr_old) 重算起点
        """
        if not popups:
            return

        try:
            from PyQt5.QtCore import QTimer, QElapsedTimer
        except Exception as e:
            print(f"[阵列变换] 导入 QTimer 失败: {e}")
            return

        try:
            duration_ms = int(duration_ms)
        except (ValueError, TypeError):
            duration_ms = 300
        duration_ms = max(50, min(5000, duration_ms))

        try:
            old_angle = float(arr_old.get('angle', 0.0))
        except (TypeError, ValueError):
            old_angle = 0.0
        try:
            new_angle = float(arr_new.get('angle', 0.0))
        except (TypeError, ValueError):
            new_angle = 0.0

        delta = new_angle - old_angle

        print(f"[阵列变换][旋转] ============== 启动 ==============")
        print(f"[阵列变换][旋转] old={old_angle}°, new={new_angle}°, delta={delta}°")
        print(f"[阵列变换][旋转] duration_ms={duration_ms}, easing_code={easing_code}")

        # 特殊情况：角度没变 → 直线插值
        if abs(delta) < 1e-9:
            targets = []
            N = len(popups)
            points = self._compute_points(arr_new, N, group_name)
            for i, popup in enumerate(popups):
                if i < len(points):
                    pt = points[i]
                else:
                    pt = self._get_point_at(arr_new, i, N, group_name)
                    if pt is None:
                        continue
                try:
                    w = popup.width() if hasattr(popup, 'width') else 0
                    h = popup.height() if hasattr(popup, 'height') else 0
                except Exception:
                    continue
                tx = int(round(pt[0] - w / 2.0))
                ty = int(round(pt[1] - h / 2.0))
                try:
                    is_hollow = bool(getattr(popup, 'hollow_enabled', False))
                except Exception:
                    is_hollow = False
                if not is_hollow:
                    try:
                        _style = popup.style()
                        _tb = _style.pixelMetric(_style.PM_TitleBarHeight) if _style else 30
                        if _tb <= 0:
                            _tb = 30
                        ty += _tb
                    except Exception:
                        ty += 30
                targets.append((popup, tx, ty))
            self._animate_popups_to_targets(targets, duration_ms, easing_code)
            return

        for popup in popups:
            self._stop_all_popup_animations(popup)

        def _apply_easing(t):
            if t <= 0.0:
                return 0.0
            if t >= 1.0:
                return 1.0
            if easing_code == 'ease_in':
                return t * t
            elif easing_code == 'ease_out':
                return 1 - (1 - t) * (1 - t)
            elif easing_code == 'ease_in_out':
                if t < 0.5:
                    return 2 * t * t
                else:
                    return 1 - (-2 * t + 2) ** 2 / 2
            else:
                return t

        popup_meta = []
        for popup in popups:
            try:
                w = popup.width() if hasattr(popup, 'width') else 0
                h = popup.height() if hasattr(popup, 'height') else 0
            except Exception:
                w, h = 0, 0
            try:
                is_hollow = bool(getattr(popup, 'hollow_enabled', False))
            except Exception:
                is_hollow = False
            tb = 0
            if not is_hollow:
                try:
                    _style = popup.style()
                    tb = _style.pixelMetric(_style.PM_TitleBarHeight) if _style else 30
                    if tb <= 0:
                        tb = 30
                except Exception:
                    tb = 30
            popup_meta.append({
                'popup': popup,
                'w': w,
                'h': h,
                'tb': tb,
            })

        N = len(popup_meta)

        # ===== 起点策略：优先读弹窗当前位置，兜底走重算 =====
        start_points = None
        try:
            # 试着从每个弹窗的当前位置反推"中心点"
            current_centers = []
            for meta in popup_meta:
                popup = meta['popup']
                px = popup.x() + meta['w'] / 2.0
                py = popup.y() + meta['h'] / 2.0 - meta['tb']
                current_centers.append((px, py))
            if len(current_centers) == N and N > 0:
                start_points = current_centers
                print(f"[阵列变换][旋转] 起点来源：弹窗当前位置（{N} 个）")
        except Exception as e:
            print(f"[阵列变换][旋转] 读弹窗当前位置失败，退回重算: {e}")
            start_points = None

        # 兜底：走 _compute_points 重算起点
        if start_points is None:
            start_points = self._compute_points(arr_old, N, group_name)
            print(f"[阵列变换][旋转] 起点来源：_compute_points(arr_old)（{len(start_points) if start_points else 0} 个）")

        if not start_points:
            print(f"[阵列变换][旋转] 起点位置为空，退出")
            return

        # 拿阵列原点（中心），用于绕中心旋转
        try:
            cx, cy = self._resolve_origin(arr_old, group_name)
        except Exception as e:
            print(f"[阵列变换][旋转] 计算阵列原点失败: {e}")
            return

        print(f"[阵列变换][旋转] 中心=({cx:.1f}, {cy:.1f})")

        frame_interval = 16
        total_frames = max(1, int(duration_ms / frame_interval))
        state = {'frame': 0}

        for popup in popups:
            old_timer = getattr(popup, '_array_rotation_timer', None)
            if old_timer is not None:
                try:
                    old_timer.stop()
                except Exception:
                    pass
                try:
                    popup._array_rotation_timer = None
                except Exception:
                    pass

        driver = popups[0]
        timer = QTimer()
        timer.setInterval(frame_interval)
        driver._array_rotation_timer = timer

        elapsed_timer = QElapsedTimer()
        elapsed_timer.start()

        state['last_points'] = None

        def _rotate_point(px, py, angle_deg):
            rad = math.radians(angle_deg)
            cos_r = math.cos(rad)
            sin_r = math.sin(rad)
            dx = px - cx
            dy = py - cy
            return (cx + dx * cos_r - dy * sin_r,
                    cy + dx * sin_r + dy * cos_r)

        def _should_print(f):
            return (f < 10 or f % 5 == 0 or f >= total_frames - 3)

        def _on_frame():
            f = state['frame']
            elapsed_ms = elapsed_timer.elapsed()
            t = elapsed_ms / duration_ms if duration_ms > 0 else 1.0
            if t > 1.0:
                t = 1.0
            if t < 0.0:
                t = 0.0
            eased = _apply_easing(t)
            cur_angle = old_angle + delta * eased

            rotate_deg = cur_angle - old_angle
            cur_points = [_rotate_point(px, py, rotate_deg)
                          for (px, py) in start_points]

            if _should_print(f):
                max_green_delta = 0.0
                if state['last_points'] is not None and cur_points:
                    n_cmp = min(len(state['last_points']), len(cur_points))
                    for i in range(n_cmp):
                        px0, py0 = state['last_points'][i]
                        px1, py1 = cur_points[i]
                        d = ((px1 - px0) ** 2 + (py1 - py0) ** 2) ** 0.5
                        if d > max_green_delta:
                            max_green_delta = d
                print(f"[阵列变换][旋转][帧 {f:>3}/{total_frames}] "
                      f"elapsed={elapsed_ms:>5}ms "
                      f"t={t:.4f} "
                      f"cur_angle={cur_angle:8.3f}° "
                      f"旋转量={rotate_deg:8.3f}° "
                      f"绿点最大位移={max_green_delta:6.2f}px")

            state['last_points'] = list(cur_points)

            for i, meta in enumerate(popup_meta):
                popup = meta['popup']
                if popup is None:
                    continue
                try:
                    if hasattr(popup, '_is_closing') and popup._is_closing:
                        continue
                    if hasattr(popup, 'isVisible') and not popup.isVisible():
                        continue
                except Exception:
                    pass

                if i < len(cur_points):
                    pt = cur_points[i]
                else:
                    continue

                tx = int(round(pt[0] - meta['w'] / 2.0))
                ty = int(round(pt[1] - meta['h'] / 2.0))
                ty += meta['tb']
                try:
                    popup.move(tx, ty)
                    popup._array_target_x = tx
                    popup._array_target_y = ty
                    popup._target_x = tx
                    popup._target_y = ty
                except Exception:
                    pass

            state['frame'] += 1
            if state['frame'] > total_frames or t >= 1.0:
                timer.stop()
                try:
                    driver._array_rotation_timer = None
                except Exception:
                    pass
                actual_elapsed = elapsed_timer.elapsed()
                print(f"[阵列变换][旋转] ============== 完成 ==============")
                print(f"[阵列变换][旋转] 实际帧数={state['frame']}, "
                      f"预期帧数={total_frames}, "
                      f"实际耗时={actual_elapsed}ms, "
                      f"预期耗时={duration_ms}ms, "
                      f"old={old_angle}°, new={new_angle}°")

        timer.timeout.connect(_on_frame)
        timer.start()
        print(f"[阵列变换][旋转] 启动逐帧旋转动画: "
              f"{old_angle}° → {new_angle}° (delta={delta}°), "
              f"{total_frames} 帧, 间隔 {frame_interval}ms, easing={easing_code}")

    def _stop_all_popup_animations(self, popup):
        if popup is None:
            return
        try:
            # 弹跳入场动画（QTimer）
            _bt = getattr(popup, '_bounce_timer', None)
            if _bt is not None:
                try:
                    _bt.stop()
                except Exception:
                    pass
                try:
                    popup._bounce_timer = None
                except Exception:
                    pass

            # 其他所有 QAbstractAnimation 家族（有 stop() 方法的）
            for _attr in ('_bounce_seq_anim', '_slide_anim', '_micro_slide_anim',
                          '_elastic_anim',
                          '_elastic_parallel_anim', '_expand_anim',
                          '_expand_out_anim', '_fade_anim',
                          '_array_anim', '_array_anim_group'):
                _a = getattr(popup, _attr, None)
                if _a is not None:
                    try:
                        _a.stop()
                    except Exception:
                        pass
                    try:
                        setattr(popup, _attr, None)
                    except Exception:
                        pass

            # 重置状态标记，让后续逻辑知道动画已经停了
            try:
                popup._animating = False
            except Exception:
                pass
            try:
                popup._anim_playing = False
            except Exception:
                pass
        except Exception:
            pass

    # ===== 阵列原点（复刻 CZEmakers 的位置系统） =====
    def _resolve_origin(self, arr, group_name=None):
        """根据 bound_positions[group_name] 计算阵列原点（屏幕像素坐标）
        位置现在存放在阵列的 bound_positions[编组名] 字段里；
        取不到时回退到 arr['position']（兼容旧数据），再取不到就退回屏幕中心
        """
        sw = getattr(self.player, 'screen_width', 1920)
        sh = getattr(self.player, 'screen_height', 1080)
        default_origin = (sw / 2.0, sh / 2.0)

        # ===== 优先从 bound_positions[编组名] 取位置 =====
        position = {}
        if group_name:
            bound_positions = arr.get('bound_positions', {})
            if isinstance(bound_positions, dict):
                p = bound_positions.get(group_name, {})
                if isinstance(p, dict):
                    position = p
        # 回退：bound_positions 里没该编组的记录时，用 arr 自带的 position（兼容旧数据）
        if not position:
            p = arr.get('position', {})
            if isinstance(p, dict):
                position = p

        if not position:
            return default_origin
        ptype = position.get('type', 'align')

        def _f(v):
            """把任意值解析成 float，失败返回 None"""
            if v is None:
                return None
            if isinstance(v, (int, float)):
                return float(v)
            s = str(v).strip()
            if not s:
                return None
            try:
                return float(s)
            except ValueError:
                return None

        # ============ 屏幕坐标系 ============
        if ptype == 'screen':
            sc = position.get('screen', {})
            if not isinstance(sc, dict):
                return default_origin
            coord_type = sc.get('coord_type', 'rel')
            if coord_type == 'abs':
                x = _f(sc.get('x_abs'))
                y = _f(sc.get('y_abs'))
                if x is None:
                    x = sw / 2.0
                if y is None:
                    y = sh / 2.0
            else:  # rel
                xr = _f(sc.get('x_rel'))
                yr = _f(sc.get('y_rel'))
                if xr is None:
                    xr = 50.0
                if yr is None:
                    yr = 50.0
                x = sw * xr / 100.0
                y = sh * yr / 100.0
            return (x, y)

        # ============ 屏幕对齐 ============
        elif ptype == 'align':
            al = position.get('align', {})
            if not isinstance(al, dict):
                return default_origin
            direction = al.get('direction', '•') or '•'
            coord_type = al.get('coord_type', 'rel')
            if coord_type == 'abs':
                ox = _f(al.get('x_abs')) or 0.0
                oy = _f(al.get('y_abs')) or 0.0
            else:
                ox = _f(al.get('x_rel')) or 0.0
                oy = _f(al.get('y_rel')) or 0.0

            dir_map = {
                '↖': (0.0, 0.0), '←': (0.0, 0.5), '↙': (0.0, 1.0),
                '↑': (0.5, 0.0), '•': (0.5, 0.5), '→': (1.0, 0.5),
                '↗': (1.0, 0.0), '↓': (0.5, 1.0), '↘': (1.0, 1.0),
            }
            fx, fy = dir_map.get(direction, (0.5, 0.5))
            x = sw * fx + ox
            y = sh * fy + oy
            return (x, y)

        # ============ 与窗口链接 ============
        elif ptype == 'link':
            lk = position.get('link', {})
            if not isinstance(lk, dict):
                return default_origin
            window_key = lk.get('window', '') or ''
            link_type = lk.get('type', 'sys')
            if link_type == 'sys':
                _off = getattr(self.player, 'windows_default_offset', 40)
                offset_x = offset_y = _off
            else:
                offset_val = _f(lk.get('add_value'))
                if offset_val is None:
                    offset_val = 20.0
                add_unit = lk.get('add_unit', 'px')
                if add_unit == '%':
                    offset_x = sw * offset_val / 100.0
                    offset_y = sh * offset_val / 100.0
                else:
                    offset_x = offset_y = offset_val

            target_win = None
            if window_key:
                target_win = self.player.named_windows.get(window_key)
                if target_win is None:
                    cache = getattr(self.player, '_class_geometry_cache', {})
                    if window_key in cache:
                        c = cache[window_key]
                        return (c['x'] + offset_x, c['y'] + offset_y)
            if target_win is not None and hasattr(target_win, 'x') and hasattr(target_win, 'y'):
                try:
                    return (target_win.x() + offset_x, target_win.y() + offset_y)
                except Exception:
                    pass
            return default_origin

        # ============ 屏幕随机 ============
        elif ptype == 'random':
            import random
            margin = 100
            x = random.uniform(margin, max(margin + 1, sw - margin))
            y = random.uniform(margin, max(margin + 1, sh - margin))
            return (x, y)

        return default_origin

    # ===== 单位换算 =====
    def _unit_to_px(self, value, unit, is_x=True):
        try:
            v = float(value)
        except (TypeError, ValueError):
            return 0.0
        if unit == '%':
            sw = getattr(self.player, 'screen_width', 1920)
            sh = getattr(self.player, 'screen_height', 1080)
            return (sw if is_x else sh) * v / 100.0
        return v  # px / rpx 均按像素处理

    def _get_spacing_px(self, arr):
        sp = arr.get('spacing', {})
        if isinstance(sp, dict):
            return self._unit_to_px(sp.get('value', 50), sp.get('unit', 'px'), True)
        try:
            return float(sp)
        except (TypeError, ValueError):
            return 50.0

    def _get_offset_px(self, arr):
        off = arr.get('offset', {})
        if isinstance(off, dict):
            return self._unit_to_px(off.get('value', 0), off.get('unit', 'px'), True)
        try:
            return float(off)
        except (TypeError, ValueError):
            return 0.0

    def _get_radius_px(self, arr, key, default=200):
        v = arr.get(key, default)
        unit = arr.get('unit', 'px')
        return self._unit_to_px(v, unit, is_x=(key == 'radius_x')) / 2.0

    # ===== 核心：计算 N 个绿点 =====
    def _compute_points(self, arr, N, group_name=None):
        arr_type = arr.get('type', '直线阵列')
        try:
            if arr_type == '直线阵列':
                return self._compute_linear(arr, N, group_name)
            if arr_type == '环形阵列':
                return self._compute_circular(arr, N, group_name)
            if arr_type == '多边形阵列':
                return self._compute_polygon(arr, N, group_name)
            if arr_type == '贝塞尔曲线阵列':
                return self._compute_bezier(arr, N, group_name)
            if arr_type == '极坐标阵列':
                return self._compute_polar(arr, N, group_name)
            if arr_type == 'SVG阵列':
                return self._compute_svg(arr, N, group_name)
        except Exception as e:
            print(f"[ArrayRuntime] 计算阵列点失败: {e}")
            import traceback
            traceback.print_exc()
        return []

    # ---- 直线阵列 ----
    def _compute_linear(self, arr, N, group_name=None):
        if N <= 0:
            return []
        cx, cy = self._resolve_origin(arr, group_name)
        angle = float(arr.get('angle', 0))
        spacing = self._get_spacing_px(arr)
        anchor = arr.get('anchor', '中')
        offset_px = self._get_offset_px(arr)

        rad = math.radians(angle)
        dx = math.cos(rad)
        dy = -math.sin(rad)

        if anchor == '左':
            anchor_pos = -3 * spacing
        elif anchor == '右':
            anchor_pos = 3 * spacing
        else:
            anchor_pos = 0.0

        ax = cx + anchor_pos * dx
        ay = cy + anchor_pos * dy

        if anchor == '右':
            off_dx, off_dy = -dx * offset_px, -dy * offset_px
        else:
            off_dx, off_dy = dx * offset_px, dy * offset_px

        ray_len = spacing * 6
        t_list = self._binding_params(N, anchor)

        positions = []
        if anchor == '中':
            if N == 1:
                positions.append((ax + off_dx, ay + off_dy))
            else:
                for t in t_list:
                    px_ = ax + (t - 0.5) * 2 * ray_len * dx + off_dx
                    py_ = ay + (t - 0.5) * 2 * ray_len * dy + off_dy
                    positions.append((px_, py_))
        else:
            sign = 1 if anchor == '左' else -1
            for t in t_list:
                px_ = ax + t * ray_len * sign * dx + off_dx
                py_ = ay + t * ray_len * sign * dy + off_dy
                positions.append((px_, py_))
        return positions

    def _binding_params(self, N, anchor):
        if N <= 0:
            return []
        t_list = []
        if anchor == '左':
            for i in range(N):
                t_list.append(i / (N - 1) if N > 1 else 0.0)
        elif anchor == '右':
            for i in range(N):
                t_list.append(1.0 - i / (N - 1) if N > 1 else 1.0)
        else:
            if N == 1:
                t_list = [0.5]
            elif N % 2 == 1:
                half = N // 2
                for i in range(half):
                    t_list.append((i + 1) / (half + 1) * 0.5)
                t_list.append(0.5)
                for i in range(half):
                    t_list.append(0.5 + (i + 1) / (half + 1) * 0.5)
            else:
                half = N // 2
                for i in range(half):
                    t_list.append((i + 0.5) / half * 0.5)
                for i in range(half):
                    t_list.append(0.5 + (i + 0.5) / half * 0.5)
        return t_list

    # ---- 环形阵列 ----
    def _compute_circular(self, arr, N, group_name=None):
        if N <= 0:
            return []
        cx, cy = self._resolve_origin(arr, group_name)
        rx = self._get_radius_px(arr, 'radius_x', 200)
        ry = self._get_radius_px(arr, 'radius_y', 200)
        rad = math.radians(float(arr.get('angle', 0)))
        spacing = self._get_spacing_px(arr)
        fill_mode = bool(arr.get('fill', False))

        positions = []
        if fill_mode:
            positions.append((cx, cy))
            if N == 1:
                return positions
            step = float(spacing) if spacing > 1 else 1.0
            if abs(rx) <= 1e-6 or abs(ry) <= 1e-6:
                aspect_x = aspect_y = 1.0
            else:
                ref = max(abs(rx), abs(ry))
                aspect_x = abs(rx) / ref
                aspect_y = abs(ry) / ref
            placed = 1
            layer = 1
            while placed < N and layer <= 500:
                layer_rx = layer * step * aspect_x
                layer_ry = layer * step * aspect_y
                avg_r = (layer_rx + layer_ry) / 2.0
                circumference = 2.0 * math.pi * avg_r
                cnt = int(round(circumference / step))
                if cnt < 1:
                    cnt = 1
                remaining = N - placed
                if cnt > remaining:
                    cnt = remaining
                start_angle = -math.pi / 2 + rad
                for i in range(cnt):
                    a = start_angle + 2.0 * math.pi * i / cnt
                    positions.append((cx + layer_rx * math.cos(a),
                                      cy + layer_ry * math.sin(a)))
                placed += cnt
                layer += 1
        else:
            for i in range(N):
                a = -math.pi / 2 + 2 * math.pi * i / N + rad
                positions.append((cx + rx * math.cos(a),
                                  cy + ry * math.sin(a)))
        return positions

    # ---- 多边形阵列 ----
    def _compute_polygon(self, arr, N, group_name=None):
        if N <= 0:
            return []
        cx, cy = self._resolve_origin(arr, group_name)
        rx = self._get_radius_px(arr, 'radius_x', 200)
        ry = self._get_radius_px(arr, 'radius_y', 200)
        rad = math.radians(float(arr.get('angle', 0)))

        spacing = self._get_spacing_px(arr)
        fill_mode = bool(arr.get('fill', False))
        try:
            sides = int(arr.get('sides', 6))
        except (TypeError, ValueError):
            sides = 6
        if sides < 3:
            sides = 3
        if sides > 30:
            sides = 30
        if fill_mode:
            return self._polygon_fill(cx, cy, rx, ry, rad, sides, N, spacing)
        return self._polygon_perimeter(cx, cy, rx, ry, rad, sides, N)

    def _polygon_perimeter(self, cx, cy, rx, ry, rad, sides, N):
        verts = []
        for i in range(sides):
            a = i * 2 * math.pi / sides - math.pi / 2 + rad
            verts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
        edge_lengths = []
        total_len = 0.0
        for i in range(sides):
            x0, y0 = verts[i]
            x1, y1 = verts[(i + 1) % sides]
            L = math.hypot(x1 - x0, y1 - y0)
            edge_lengths.append(L)
            total_len += L
        if total_len <= 0:
            return []
        positions = []
        for k in range(N):
            d = (k * total_len) / N
            acc = 0.0
            for i in range(sides):
                if acc + edge_lengths[i] >= d or i == sides - 1:
                    ratio = (d - acc) / edge_lengths[i] if edge_lengths[i] > 0 else 0
                    x0, y0 = verts[i]
                    x1, y1 = verts[(i + 1) % sides]
                    positions.append((x0 + ratio * (x1 - x0),
                                      y0 + ratio * (y1 - y0)))
                    break
                acc += edge_lengths[i]
        return positions

    def _polygon_fill(self, cx, cy, rx, ry, rad, sides, N, spacing):
        positions = [(cx, cy)]
        if N == 1:
            return positions
        step = float(spacing) if spacing > 1 else 1.0
        if abs(rx) <= 1e-6 or abs(ry) <= 1e-6:
            aspect_x = aspect_y = 1.0
        else:
            ref = max(abs(rx), abs(ry))
            aspect_x = abs(rx) / ref
            aspect_y = abs(ry) / ref
        placed = 1
        layer = 1
        while placed < N and layer <= 500:
            layer_rx = layer * step * aspect_x
            layer_ry = layer * step * aspect_y
            pts = []
            for i in range(sides):
                a = i * 2 * math.pi / sides - math.pi / 2 + rad
                pts.append((cx + layer_rx * math.cos(a),
                            cy + layer_ry * math.sin(a)))
            edge_lengths = []
            total_len = 0.0
            for i in range(sides):
                x0, y0 = pts[i]
                x1, y1 = pts[(i + 1) % sides]
                L = math.hypot(x1 - x0, y1 - y0)
                edge_lengths.append(L)
                total_len += L
            if total_len <= 0:
                break
            cnt = int(round(total_len / step))
            if cnt < 1:
                cnt = 1
            remaining = N - placed
            if cnt > remaining:
                cnt = remaining
            for k in range(cnt):
                d = (k * total_len) / cnt
                acc = 0.0
                for i in range(sides):
                    if acc + edge_lengths[i] >= d or i == sides - 1:
                        ratio = (d - acc) / edge_lengths[i] if edge_lengths[i] > 0 else 0
                        x0, y0 = pts[i]
                        x1, y1 = pts[(i + 1) % sides]
                        positions.append((x0 + ratio * (x1 - x0),
                                          y0 + ratio * (y1 - y0)))
                        break
                    acc += edge_lengths[i]
            placed += cnt
            layer += 1
        return positions

    # ---- 贝塞尔曲线阵列 ----
    def _compute_bezier(self, arr, N, group_name=None):
        if N <= 0:
            return []
        cx, cy = self._resolve_origin(arr, group_name)
        anchors_raw = arr.get('anchors', [])
        if not isinstance(anchors_raw, list) or len(anchors_raw) < 3:
            return []
        angle = float(arr.get('angle', 0))
        spacing_px = self._get_spacing_px(arr)
        offset_px = self._get_offset_px(arr)

        rad = math.radians(angle)
        cos_r = math.cos(rad)
        sin_r = math.sin(rad)
        scale = spacing_px / 50.0 if spacing_px > 0 else 1.0

        def transform(px, py):
            rx = px * cos_r - py * sin_r
            ry = px * sin_r + py * cos_r
            return (cx + rx * scale, cy + ry * scale)

        transformed = []
        for a in anchors_raw:
            if not isinstance(a, dict):
                continue
            try:
                ax_ = float(a.get('x', 0))
                ay_ = float(a.get('y', 0))
                hl_ = a.get('hl', (-40, 0))
                hr_ = a.get('hr', (40, 0))
                hl_x, hl_y = float(hl_[0]), float(hl_[1])
                hr_x, hr_y = float(hr_[0]), float(hr_[1])
            except (TypeError, ValueError, IndexError):
                continue
            transformed.append({
                'pos': transform(ax_, ay_),
                'hl': transform(ax_ + hl_x, ay_ + hl_y),
                'hr': transform(ax_ + hr_x, ay_ + hr_y),
            })

        if len(transformed) < 3:
            return []

        all_segments = []
        for i in range(len(transformed) - 1):
            p0 = transformed[i]['pos']
            p1 = transformed[i]['hr']
            p2 = transformed[i + 1]['hl']
            p3 = transformed[i + 1]['pos']
            seg_pts = []
            samples = 40
            for j in range(samples + 1):
                t = j / samples
                mt = 1 - t
                mt2 = mt * mt
                mt3 = mt2 * mt
                t2 = t * t
                t3 = t2 * t
                x = mt3 * p0[0] + 3 * mt2 * t * p1[0] + 3 * mt * t2 * p2[0] + t3 * p3[0]
                y = mt3 * p0[1] + 3 * mt2 * t * p1[1] + 3 * mt * t2 * p2[1] + t3 * p3[1]
                seg_pts.append((x, y))
            all_segments.append(seg_pts)

        flat_curve = []
        for seg in all_segments:
            for pt in seg:
                flat_curve.append(pt)
        if len(flat_curve) < 2:
            return []

        def dir_at_start(pts):
            base = pts[0]
            for p in pts[1:]:
                if math.hypot(p[0] - base[0], p[1] - base[1]) > 0.5:
                    vx, vy = p[0] - base[0], p[1] - base[1]
                    L = math.hypot(vx, vy)
                    return (vx / L, vy / L)
            return (1.0, 0.0)

        def dir_at_end(pts):
            base = pts[-1]
            for p in reversed(pts[:-1]):
                if math.hypot(base[0] - p[0], base[1] - p[1]) > 0.5:
                    vx, vy = base[0] - p[0], base[1] - p[1]
                    L = math.hypot(vx, vy)
                    return (vx / L, vy / L)
            return (1.0, 0.0)

        dir_start_inward = dir_at_start(flat_curve)
        dir_end_outward = dir_at_end(flat_curve)

        sw = getattr(self.player, 'screen_width', 1920)
        sh = getattr(self.player, 'screen_height', 1080)

        def clip_len(ox, oy, dx_, dy_):
            max_len = int(math.hypot(sw, sh)) * 2
            cands = []
            if dx_ > 1e-9:
                cands.append((sw - 20 - ox) / dx_)
            elif dx_ < -1e-9:
                cands.append((20 - ox) / dx_)
            if dy_ > 1e-9:
                cands.append((sh - 20 - oy) / dy_)
            elif dy_ < -1e-9:
                cands.append((20 - oy) / dy_)
            cands = [c for c in cands if c > 0]
            if not cands:
                return max_len
            return min(min(cands), max_len)

        sp_x, sp_y = flat_curve[0]
        sdx, sdy = -dir_start_inward[0], -dir_start_inward[1]
        pre_len = clip_len(sp_x, sp_y, sdx, sdy)
        pre_points = []
        if pre_len > 1:
            steps = max(10, int(pre_len / 5))
            for i in range(steps, 0, -1):
                t = i / steps
                pre_points.append((sp_x + t * pre_len * sdx,
                                   sp_y + t * pre_len * sdy))

        ep_x, ep_y = flat_curve[-1]
        edx, edy = dir_end_outward[0], dir_end_outward[1]
        post_len = clip_len(ep_x, ep_y, edx, edy)
        post_points = []
        if post_len > 1:
            steps = max(10, int(post_len / 5))
            for i in range(1, steps + 1):
                t = i / steps
                post_points.append((ep_x + t * post_len * edx,
                                    ep_y + t * post_len * edy))

        flat_points = pre_points + flat_curve + post_points
        if len(flat_points) < 2:
            return []
        cum_len = [0.0]
        for i in range(1, len(flat_points)):
            x0, y0 = flat_points[i - 1]
            x1, y1 = flat_points[i]
            cum_len.append(cum_len[-1] + math.hypot(x1 - x0, y1 - y0))
        total_arc_len = cum_len[-1]

        def point_at_arc(arc_pos):
            if total_arc_len <= 0 or len(flat_points) < 2:
                return (cx, cy)
            if 0.0 <= arc_pos <= total_arc_len:
                lo, hi = 0, len(cum_len) - 1
                while lo < hi:
                    mid = (lo + hi) // 2
                    if cum_len[mid] < arc_pos:
                        lo = mid + 1
                    else:
                        hi = mid
                if lo <= 0:
                    return flat_points[0]
                px0, py0 = flat_points[lo - 1]
                px1, py1 = flat_points[lo]
                seg = cum_len[lo] - cum_len[lo - 1]
                if seg <= 0:
                    return flat_points[lo]
                frac = (arc_pos - cum_len[lo - 1]) / seg
                return (px0 + frac * (px1 - px0), py0 + frac * (py1 - py0))
            if arc_pos < 0.0:
                start_pt = flat_points[0]
                tx, ty = dir_start_inward[0], dir_start_inward[1]
                out_len = -arc_pos
                return (start_pt[0] - tx * out_len, start_pt[1] - ty * out_len)
            end_pt = flat_points[-1]
            tx, ty = dir_end_outward[0], dir_end_outward[1]
            out_len = arc_pos - total_arc_len
            return (end_pt[0] + tx * out_len, end_pt[1] + ty * out_len)

        curve_start_arc = cum_len[len(pre_points)] if len(pre_points) < len(cum_len) else 0.0
        curve_end_idx = len(pre_points) + len(flat_curve) - 1
        curve_end_arc = cum_len[curve_end_idx] if 0 <= curve_end_idx < len(cum_len) else total_arc_len
        curve_arc_len = max(0.0, curve_end_arc - curve_start_arc)

        anchor = arr.get('anchor', '中')
        t_list = self._binding_params(N, anchor)
        if anchor == '右':
            offset_px = -offset_px

        positions = []
        for t in t_list:
            if curve_arc_len > 0:
                arc_pos = curve_start_arc + t * curve_arc_len
            else:
                arc_pos = curve_start_arc
            arc_pos += offset_px
            positions.append(point_at_arc(arc_pos))
        return positions

    # ---- 极坐标阵列 ----
    def _compute_polar(self, arr, N, group_name=None):
        if N <= 0:
            return []
        cx, cy = self._resolve_origin(arr, group_name)
        points_raw = arr.get('points', [])
        if not isinstance(points_raw, list):
            points_raw = []

        angle = float(arr.get('angle', 0))
        spacing = self._get_spacing_px(arr)
        scale_sp = spacing / 50.0

        rad_g = math.radians(angle)
        cos_g = math.cos(rad_g)
        sin_g = math.sin(rad_g)

        positions = []
        for p in points_raw:
            if not isinstance(p, dict):
                continue
            try:
                dx = float(p.get('dx', 0.0)) * scale_sp
                dy = float(p.get('dy', 0.0)) * scale_sp
            except (TypeError, ValueError):
                continue
            rot_dx = dx * cos_g - dy * sin_g
            rot_dy = dx * sin_g + dy * cos_g
            positions.append((cx + rot_dx, cy + rot_dy))

        # ===== 方案 B：挂载点不足 N 时，多出来的弹窗甩到锚点 =====
        if len(positions) < N:
            need = N - len(positions)
            positions.extend([(cx, cy)] * need)

        # 只返回前 N 个
        return positions[:N]

    # ---- SVG 阵列 ----
    def _compute_svg(self, arr, N, group_name=None):
        if N <= 0:
            return []
        cx, cy = self._resolve_origin(arr, group_name)

        # ===== 1. 拿缓存的路径 + SVG 中心 =====
        cache_paths = arr.get('_svg_paths_cache')
        cache_cx = arr.get('_svg_center_x_cache')
        cache_cy = arr.get('_svg_center_y_cache')

        if cache_paths is None:
            # 首次解析
            svg_b64 = arr.get('svg_data', '')
            if not svg_b64:
                print("[ArrayRuntime][SVG] svg_data 为空，所有弹窗甩锚点")
                return [(cx, cy)] * N
            try:
                import base64 as _b64
                import tempfile
                svg_bytes = _b64.b64decode(svg_b64)
                with tempfile.NamedTemporaryFile(
                    mode='wb', suffix='.svg', delete=False
                ) as f:
                    f.write(svg_bytes)
                    tmp_path = f.name
                try:
                    paths, scx, scy = self._parse_svg_paths(tmp_path)
                finally:
                    try:
                        os.remove(tmp_path)
                    except Exception:
                        pass
                cache_paths = paths
                cache_cx = scx
                cache_cy = scy
                arr['_svg_paths_cache'] = paths
                arr['_svg_center_x_cache'] = scx
                arr['_svg_center_y_cache'] = scy
                print(f"[ArrayRuntime][SVG] 首次解析完成: "
                      f"路径数={len(paths)}, 中心=({scx:.1f}, {scy:.1f})")
            except Exception as e:
                print(f"[ArrayRuntime][SVG] 解析失败: {e}")
                cache_paths = []
                cache_cx = 0.0
                cache_cy = 0.0
                arr['_svg_paths_cache'] = []
                arr['_svg_center_x_cache'] = 0.0
                arr['_svg_center_y_cache'] = 0.0

        if not cache_paths:
            print("[ArrayRuntime][SVG] 无可用路径，所有弹窗甩锚点")
            return [(cx, cy)] * N

        # ===== 2. 缩放 + 角度 =====
        try:
            svg_scale = float(arr.get('scale', 1.0))
        except (TypeError, ValueError):
            svg_scale = 1.0
        if svg_scale <= 0:
            svg_scale = 1.0

        angle = float(arr.get('angle', 0))
        rad_g = math.radians(angle)
        cos_g = math.cos(rad_g)
        sin_g = math.sin(rad_g)

        M = len(cache_paths)
        base = N // M
        extra = N % M

        positions = []

        def _transform(raw_x, raw_y):
            lx = raw_x - cache_cx
            ly = raw_y - cache_cy
            sx = lx * svg_scale
            sy = ly * svg_scale
            return (cx + sx * cos_g - sy * sin_g,
                    cy + sx * sin_g + sy * cos_g)

        for i, pts in enumerate(cache_paths):
            k = base + (1 if i < extra else 0)
            if k <= 0 or len(pts) < 2:
                continue

            # 累计弧长
            cum = [0.0]
            for j in range(1, len(pts)):
                ddx = pts[j][0] - pts[j - 1][0]
                ddy = pts[j][1] - pts[j - 1][1]
                cum.append(cum[-1] + math.hypot(ddx, ddy))
            total = cum[-1]

            if total <= 1e-6:
                positions.append(_transform(pts[0][0], pts[0][1]))
                continue

            # 沿弧长均匀取 k 个点
            for jj in range(k):
                target_len = (jj + 0.5) / k * total
                lo, hi = 0, len(cum) - 1
                while lo < hi:
                    mid = (lo + hi) // 2
                    if cum[mid] < target_len:
                        lo = mid + 1
                    else:
                        hi = mid
                if lo <= 0:
                    rx, ry = pts[0]
                else:
                    seg_len = cum[lo] - cum[lo - 1]
                    if seg_len <= 0:
                        rx, ry = pts[lo]
                    else:
                        frac = (target_len - cum[lo - 1]) / seg_len
                        rx = pts[lo - 1][0] + frac * (pts[lo][0] - pts[lo - 1][0])
                        ry = pts[lo - 1][1] + frac * (pts[lo][1] - pts[lo - 1][1])
                positions.append(_transform(rx, ry))

        # 兜底：如果一条路径都没采到，全甩锚点
        if not positions:
            return [(cx, cy)] * N

        # 补齐 / 截断到 N 个
        while len(positions) < N:
            positions.append((cx, cy))
        return positions[:N]

    def _parse_svg_paths(self, svg_path):
        """纯 Python 解析 SVG 路径（与 Array.py 一致），返回 (paths, center_x, center_y)"""
        import xml.etree.ElementTree as ET
        import re as _re

        try:
            tree = ET.parse(svg_path)
            root = tree.getroot()
        except Exception as e:
            print(f"[ArrayRuntime][SVG] XML 解析失败: {e}")
            return [], 0.0, 0.0

        def _strip_ns(tag):
            return tag.split('}')[-1] if '}' in tag else tag

        def _parse_len(s):
            if not s:
                return None
            s = str(s).strip()
            m = _re.match(r'^(-?\d*\.?\d+)\s*(px|pt|mm|cm|in|%)?$', s)
            if not m:
                return None
            try:
                return float(m.group(1))
            except Exception:
                return None

        # 中心
        center_x = 0.0
        center_y = 0.0
        got_vb = False
        viewBox = root.get('viewBox')
        if viewBox:
            parts = [float(x) for x in _re.split(r'[\s,]+', viewBox.strip()) if x]
            if len(parts) == 4:
                vx, vy, vw, vh = parts
                center_x = vx + vw / 2.0
                center_y = vy + vh / 2.0
                got_vb = True
        if not got_vb:
            w_ = _parse_len(root.get('width'))
            h_ = _parse_len(root.get('height'))
            if w_ and h_:
                center_x = w_ / 2.0
                center_y = h_ / 2.0

        def _sample_bezier(p0, p1, p2, p3, n=20):
            pts = []
            for i in range(n + 1):
                t = i / n
                mt = 1 - t
                x = (mt*mt*mt*p0[0] + 3*mt*mt*t*p1[0] + 3*mt*t*t*p2[0] + t*t*t*p3[0])
                y = (mt*mt*mt*p0[1] + 3*mt*mt*t*p1[1] + 3*mt*t*t*p2[1] + t*t*t*p3[1])
                pts.append((x, y))
            return pts

        def _sample_quad(p0, p1, p2, n=20):
            pts = []
            for i in range(n + 1):
                t = i / n
                mt = 1 - t
                x = mt*mt*p0[0] + 2*mt*t*p1[0] + t*t*p2[0]
                y = mt*mt*p0[1] + 2*mt*t*p1[1] + t*t*p2[1]
                pts.append((x, y))
            return pts

        def _sample_arc(p0, rx, ry, x_rot, large_arc, sweep, p1, n=24):
            x1, y1 = p0
            x2, y2 = p1
            if rx == 0 or ry == 0:
                return [p0, p1]
            rx, ry = abs(rx), abs(ry)
            phi = math.radians(x_rot)
            cos_phi = math.cos(phi)
            sin_phi = math.sin(phi)
            dx2 = (x1 - x2) / 2.0
            dy2 = (y1 - y2) / 2.0
            x1p = cos_phi * dx2 + sin_phi * dy2
            y1p = -sin_phi * dx2 + cos_phi * dy2
            lambda_ = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
            if lambda_ > 1:
                s = math.sqrt(lambda_)
                rx *= s
                ry *= s
            sign = -1 if large_arc == sweep else 1
            num = rx*rx*ry*ry - rx*rx*y1p*y1p - ry*ry*x1p*x1p
            den = rx*rx*y1p*y1p + ry*ry*x1p*x1p
            if den == 0:
                return [p0, p1]
            coef = sign * math.sqrt(max(0.0, num / den))
            cxp = coef * (rx * y1p / ry)
            cyp = coef * (-ry * x1p / rx)
            cx_arc = cos_phi * cxp - sin_phi * cyp + (x1 + x2) / 2.0
            cy_arc = sin_phi * cxp + cos_phi * cyp + (y1 + y2) / 2.0

            def _angle(ux, uy, vx, vy):
                dot = ux*vx + uy*vy
                L = math.hypot(ux, uy) * math.hypot(vx, vy)
                if L == 0:
                    return 0
                a = math.acos(max(-1.0, min(1.0, dot / L)))
                if ux*vy - uy*vx < 0:
                    a = -a
                return a

            theta1 = _angle(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
            dtheta = _angle((x1p - cxp) / rx, (y1p - cyp) / ry,
                            (-x1p - cxp) / rx, (-y1p - cyp) / ry)
            if sweep == 0 and dtheta > 0:
                dtheta -= 2 * math.pi
            elif sweep == 1 and dtheta < 0:
                dtheta += 2 * math.pi
            pts = []
            for i in range(n + 1):
                t = theta1 + dtheta * i / n
                x = cx_arc + rx * math.cos(t) * cos_phi - ry * math.sin(t) * sin_phi
                y = cy_arc + rx * math.cos(t) * sin_phi + ry * math.sin(t) * cos_phi
                pts.append((x, y))
            return pts

        def _parse_path_d(d):
            tokens = _re.findall(
                r'[MmLlHhVvCcSsQqTtAaZz]|-?\d*\.?\d+(?:[eE][+-]?\d+)?',
                d
            )
            if not tokens:
                return []
            pts = []
            i = 0
            cur_x = cur_y = 0.0
            start_x = start_y = 0.0
            prev_cmd = None

            def _num():
                nonlocal i
                if i >= len(tokens):
                    return 0.0
                try:
                    v = float(tokens[i])
                except Exception:
                    v = 0.0
                i += 1
                return v

            while i < len(tokens):
                tk = tokens[i]
                if _re.match(r'[A-Za-z]', tk):
                    cmd = tk
                    i += 1
                else:
                    cmd = prev_cmd
                    if cmd is None:
                        break

                if cmd in ('M', 'm'):
                    x = _num(); y = _num()
                    if cmd == 'm':
                        x += cur_x; y += cur_y
                    cur_x, cur_y = x, y
                    start_x, start_y = x, y
                    pts.append((x, y))
                    prev_cmd = 'L' if cmd == 'M' else 'l'
                elif cmd in ('L', 'l'):
                    x = _num(); y = _num()
                    if cmd == 'l':
                        x += cur_x; y += cur_y
                    cur_x, cur_y = x, y
                    pts.append((x, y))
                    prev_cmd = cmd
                elif cmd in ('H', 'h'):
                    x = _num()
                    if cmd == 'h':
                        x += cur_x
                    cur_x = x
                    pts.append((cur_x, cur_y))
                    prev_cmd = cmd
                elif cmd in ('V', 'v'):
                    y = _num()
                    if cmd == 'v':
                        y += cur_y
                    cur_y = y
                    pts.append((cur_x, cur_y))
                    prev_cmd = cmd
                elif cmd in ('C', 'c'):
                    x1 = _num(); y1 = _num()
                    x2 = _num(); y2 = _num()
                    x = _num(); y = _num()
                    if cmd == 'c':
                        x1 += cur_x; y1 += cur_y
                        x2 += cur_x; y2 += cur_y
                        x += cur_x; y += cur_y
                    sub = _sample_bezier((cur_x, cur_y), (x1, y1), (x2, y2), (x, y))
                    pts.extend(sub[1:])
                    cur_x, cur_y = x, y
                    prev_cmd = cmd
                elif cmd in ('S', 's'):
                    x2 = _num(); y2 = _num()
                    x = _num(); y = _num()
                    if cmd == 's':
                        x2 += cur_x; y2 += cur_y
                        x += cur_x; y += cur_y
                    x1 = cur_x
                    y1 = cur_y
                    sub = _sample_bezier((cur_x, cur_y), (x1, y1), (x2, y2), (x, y))
                    pts.extend(sub[1:])
                    cur_x, cur_y = x, y
                    prev_cmd = cmd
                elif cmd in ('Q', 'q'):
                    x1 = _num(); y1 = _num()
                    x = _num(); y = _num()
                    if cmd == 'q':
                        x1 += cur_x; y1 += cur_y
                        x += cur_x; y += cur_y
                    sub = _sample_quad((cur_x, cur_y), (x1, y1), (x, y))
                    pts.extend(sub[1:])
                    cur_x, cur_y = x, y
                    prev_cmd = cmd
                elif cmd in ('T', 't'):
                    x = _num(); y = _num()
                    if cmd == 't':
                        x += cur_x; y += cur_y
                    x1 = cur_x; y1 = cur_y
                    sub = _sample_quad((cur_x, cur_y), (x1, y1), (x, y))
                    pts.extend(sub[1:])
                    cur_x, cur_y = x, y
                    prev_cmd = cmd
                elif cmd in ('A', 'a'):
                    rx = _num(); ry = _num(); xr = _num()
                    la = _num(); sw = _num()
                    x = _num(); y = _num()
                    if cmd == 'a':
                        x += cur_x; y += cur_y
                    try:
                        sub = _sample_arc((cur_x, cur_y), rx, ry, xr,
                                          int(la), int(sw), (x, y))
                        pts.extend(sub[1:])
                    except Exception:
                        pts.append((x, y))
                    cur_x, cur_y = x, y
                    prev_cmd = cmd
                elif cmd in ('Z', 'z'):
                    if (cur_x, cur_y) != (start_x, start_y):
                        pts.append((start_x, start_y))
                    cur_x, cur_y = start_x, start_y
                    prev_cmd = cmd
                else:
                    break

            return pts

        def _parse_points_str(s):
            nums = [float(x) for x in _re.findall(r'-?\d*\.?\d+(?:[eE][+-]?\d+)?', s)]
            pts = []
            for i in range(0, len(nums) - 1, 2):
                pts.append((nums[i], nums[i + 1]))
            return pts

        paths_points = []
        for elem in root.iter():
            tag = _strip_ns(elem.tag)
            try:
                if tag == 'path':
                    d = elem.get('d', '')
                    if d:
                        pts = _parse_path_d(d)
                        if len(pts) >= 2:
                            paths_points.append(pts)
                elif tag == 'circle':
                    cx_ = float(elem.get('cx', 0))
                    cy_ = float(elem.get('cy', 0))
                    r = float(elem.get('r', 0))
                    if r > 0:
                        pts = _sample_arc((cx_ + r, cy_), r, r, 0, 1, 1, (cx_ - r, cy_))
                        pts2 = _sample_arc((cx_ - r, cy_), r, r, 0, 1, 1, (cx_ + r, cy_))
                        paths_points.append(pts + pts2[1:])
                elif tag == 'ellipse':
                    cx_ = float(elem.get('cx', 0))
                    cy_ = float(elem.get('cy', 0))
                    rx_ = float(elem.get('rx', 0))
                    ry_ = float(elem.get('ry', 0))
                    if rx_ > 0 and ry_ > 0:
                        pts = _sample_arc((cx_ + rx_, cy_), rx_, ry_, 0, 1, 1, (cx_ - rx_, cy_))
                        pts2 = _sample_arc((cx_ - rx_, cy_), rx_, ry_, 0, 1, 1, (cx_ + rx_, cy_))
                        paths_points.append(pts + pts2[1:])
                elif tag == 'rect':
                    x = float(elem.get('x', 0))
                    y = float(elem.get('y', 0))
                    w_ = float(elem.get('width', 0))
                    h_ = float(elem.get('height', 0))
                    if w_ > 0 and h_ > 0:
                        paths_points.append([
                            (x, y), (x + w_, y), (x + w_, y + h_),
                            (x, y + h_), (x, y)
                        ])
                elif tag == 'line':
                    x1 = float(elem.get('x1', 0))
                    y1 = float(elem.get('y1', 0))
                    x2 = float(elem.get('x2', 0))
                    y2 = float(elem.get('y2', 0))
                    paths_points.append([(x1, y1), (x2, y2)])
                elif tag == 'polyline':
                    pts = _parse_points_str(elem.get('points', ''))
                    if len(pts) >= 2:
                        paths_points.append(pts)
                elif tag == 'polygon':
                    pts = _parse_points_str(elem.get('points', ''))
                    if len(pts) >= 2:
                        pts = pts + [pts[0]]
                        paths_points.append(pts)
            except Exception as _e:
                print(f"[ArrayRuntime][SVG] 处理元素 {tag} 失败: {_e}")
                continue

        if not got_vb and paths_points:
            all_x = []
            all_y = []
            for pts in paths_points:
                for (px, py) in pts:
                    all_x.append(px)
                    all_y.append(py)
            if all_x:
                center_x = (min(all_x) + max(all_x)) / 2.0
                center_y = (min(all_y) + max(all_y)) / 2.0

        total_pts = sum(len(p) for p in paths_points)
        print(f"[ArrayRuntime][SVG] 解析到 {len(paths_points)} 条路径，"
              f"共 {total_pts} 个采样点，中心=({center_x:.1f}, {center_y:.1f})")
        return paths_points, center_x, center_y


# ============================================================
# AnimationTrack - 位置轨道（PR 剪辑思维）
# ============================================================
class AnimationTrack:
    """
    一条位置轨道。命令触发时立刻创建，按全局时间推进，独立于窗口存在
    窗口只是这条轨道上的"观察者"：什么时候出现，就看到当时轨道走到了哪
    """

    def __init__(self, track_id, target_code, target_name, animations, player):
        self.track_id = track_id
        self.target_code = target_code   # 'class' / 'group'
        self.target_name = target_name
        self.animations = animations
        self.player = player

        # ===== 全局时间起点 =====
        self.start_time = time.time()
        self.duration = 1.0  # 秒

        # ===== 解析第一条动画的参数 =====
        first_anim = animations[0] if animations else {}
        try:
            self.duration = max(0.05, int(first_anim.get('duration', 1000)) / 1000.0)
        except Exception:
            self.duration = 1.0
        self.easing = first_anim.get('easing', 'ease_in_out')
        self.position = first_anim.get('position', '0,0')
        self.position_type = first_anim.get('position_type', '绝对位置')
        self.move_mode = first_anim.get('move_mode', '相对静止')
        self.boundary_restrict = first_anim.get('boundary_restrict', False)
        self.origin = first_anim.get('origin', 'screen')
        self.target_class = first_anim.get('target_class', '')
        self.target_handle = first_anim.get('target_handle', '')
        self.target_title = first_anim.get('target_title', '')

        # ===== 如果 origin 是 target，提前解析一次基准位置 =====
        self._target_base_x = 0
        self._target_base_y = 0
        if self.origin == 'target':
            try:
                _ae = player.command_executor.animation_executor
                _resolved = _ae._resolve_target_base_pos(
                    self.target_class, self.target_handle, self.target_title
                )
                if _resolved is not None:
                    self._target_base_x, self._target_base_y = _resolved
            except Exception:
                pass

        # ===== 订阅者 =====
        self.subscribers = {}

        # ===== 相对静止模式的整体平移量（由第一个订阅者定义） =====
        self.delta_x = None
        self.delta_y = None

        self.finished = False
        self.finalized = False

    # ---------------- 位置计算 ----------------

    def _apply_easing(self, t):
        if t <= 0.0:
            return 0.0
        if t >= 1.0:
            return 1.0
        if self.easing == 'ease_in':
            return t * t
        elif self.easing == 'ease_out':
            return 1 - (1 - t) * (1 - t)
        elif self.easing == 'ease_in_out':
            if t < 0.5:
                return 2 * t * t
            else:
                return 1 - (-2 * t + 2) ** 2 / 2
        else:
            return t

    def _parse_target_position(self):
        """解析命令里配的 position（像素坐标）"""
        tx = None
        ty = None
        parts = self.position.split(',')
        if len(parts) >= 1 and parts[0].strip():
            try:
                tx = float(parts[0].strip())
            except ValueError:
                pass
        if len(parts) >= 2 and parts[1].strip():
            try:
                ty = float(parts[1].strip())
            except ValueError:
                pass

        if tx is None and ty is None:
            return (None, None)

        if self.position_type == '相对位置':
            sw = getattr(self.player, 'screen_width', 1920)
            sh = getattr(self.player, 'screen_height', 1080)
            px = int((tx / 100.0) * sw) if tx is not None else None
            py = int((ty / 100.0) * sh) if ty is not None else None
        else:
            px = int(tx) if tx is not None else None
            py = int(ty) if ty is not None else None
        return (px, py)

    def _calc_delta(self, ref_x, ref_y, ref_w, ref_h):
        """相对静止模式：用第一个订阅者的锚点作为编组代表，算平移量。"""
        ref_cx = ref_x + ref_w // 2
        ref_cy = ref_y + ref_h // 2
        tx, ty = self._parse_target_position()
        if tx is None or ty is None:
            self.delta_x = 0
            self.delta_y = 0
            return
        self.delta_x = tx - ref_cx
        self.delta_y = ty - ref_cy

    def peek_position(self, anchor_x, anchor_y, width, height):
        """不订阅，只预测：给定初始位置，当前进度下应该在的位置。"""
        elapsed = time.time() - self.start_time
        t = elapsed / self.duration if self.duration > 0 else 1.0
        if t < 0:
            t = 0.0
        if t > 1.0:
            t = 1.0
        eased = self._apply_easing(t)

        if self.origin == 'self' or self.origin == 'target':
            tx, ty = self._parse_target_position()
            ox = (tx if tx is not None else 0)
            oy = (ty if ty is not None else 0)
            end_x = anchor_x + ox
            end_y = anchor_y + oy
        else:
            if self.move_mode == '集中目标':
                tx, ty = self._parse_target_position()
                if tx is None or ty is None:
                    return (int(anchor_x), int(anchor_y))
                end_x = tx - width // 2
                end_y = ty - height // 2
            else:
                if self.delta_x is None:
                    ref_cx = anchor_x + width // 2
                    ref_cy = anchor_y + height // 2
                    tx, ty = self._parse_target_position()
                    if tx is None or ty is None:
                        return (int(anchor_x), int(anchor_y))
                    dx = tx - ref_cx
                    dy = ty - ref_cy
                else:
                    dx = self.delta_x
                    dy = self.delta_y
                end_x = anchor_x + dx
                end_y = anchor_y + dy

        new_x = anchor_x + (end_x - anchor_x) * eased
        new_y = anchor_y + (end_y - anchor_y) * eased

        if self.boundary_restrict:
            try:
                screen = QApplication.primaryScreen()
                if screen:
                    sr = screen.availableGeometry()
                    new_x = max(0, min(int(new_x), sr.width() - width))
                    new_y = max(0, min(int(new_y), sr.height() - height))
            except Exception:
                pass

        return (int(new_x), int(new_y))

    def get_position_at(self, wid, t):
        """给定时刻 t（0~1），返回该窗口应处的位置（左上角像素）"""
        sub = self.subscribers.get(wid)
        if sub is None:
            return None

        ax = sub['anchor_x']
        ay = sub['anchor_y']
        ww = sub['width']
        hh = sub['height']
        reverse_h = sub.get('reverse_h', False)
        reverse_v = sub.get('reverse_v', False)

        eased = self._apply_easing(t)

        # ===== 根据 origin 模式算终点 =====
        if self.origin == 'self':
            tx, ty = self._parse_target_position()
            ox = (tx if tx is not None else 0)
            oy = (ty if ty is not None else 0)
            if reverse_h:
                ox = -ox
            if reverse_v:
                oy = -oy
            end_x = ax + ox
            end_y = ay + oy
        elif self.origin == 'target':
            tx, ty = self._parse_target_position()
            ox = (tx if tx is not None else 0)
            oy = (ty if ty is not None else 0)
            if reverse_h:
                ox = -ox
            if reverse_v:
                oy = -oy
            end_x = self._target_base_x + ox
            end_y = self._target_base_y + oy
        else:
            if self.move_mode == '集中目标':
                tx, ty = self._parse_target_position()
                if tx is None or ty is None:
                    return (int(ax), int(ay))
                end_x = tx - ww // 2
                end_y = ty - hh // 2
                # 集中目标 + 反转：镜像到屏幕另一侧
                if reverse_h or reverse_v:
                    try:
                        _scr = QApplication.primaryScreen()
                        if _scr:
                            _sr = _scr.availableGeometry()
                            if reverse_h:
                                end_x = _sr.width() - end_x - ww
                            if reverse_v:
                                end_y = _sr.height() - end_y - hh
                    except Exception:
                        pass
            else:
                if self.delta_x is None:
                    return (int(ax), int(ay))
                dx = self.delta_x
                dy = self.delta_y
                if reverse_h:
                    dx = -dx
                if reverse_v:
                    dy = -dy
                end_x = ax + dx
                end_y = ay + dy

        new_x = ax + (end_x - ax) * eased
        new_y = ay + (end_y - ay) * eased

        # ===== 边界限制 =====
        if self.boundary_restrict:
            try:
                screen = QApplication.primaryScreen()
                if screen:
                    sr = screen.availableGeometry()
                    new_x = max(0, min(int(new_x), sr.width() - ww))
                    new_y = max(0, min(int(new_y), sr.height() - hh))
            except Exception:
                pass

        return (int(new_x), int(new_y))

    # ---------------- 订阅管理 ----------------

    def add_subscriber(self, window, anchor_x, anchor_y, width, height,
                       reverse_h=False, reverse_v=False):
        wid = id(window)
        if wid in self.subscribers:
            return
        self.subscribers[wid] = {
            'window': window,
            'anchor_x': anchor_x,
            'anchor_y': anchor_y,
            'width': width,
            'height': height,
            'reverse_h': bool(reverse_h),
            'reverse_v': bool(reverse_v),
        }
        if self.move_mode == '相对静止' and self.origin == 'screen' and self.delta_x is None:
            self._calc_delta(anchor_x, anchor_y, width, height)
        self._sync_window(wid)

    def remove_subscriber(self, window):
        wid = id(window)
        self.subscribers.pop(wid, None)

    def has_subscriber(self, window):
        return id(window) in self.subscribers

    # ---------------- 每帧更新 ----------------

    def is_finished(self):
        return time.time() - self.start_time >= self.duration

    def tick(self):
        if self.finished:
            return
        elapsed = time.time() - self.start_time
        t = elapsed / self.duration if self.duration > 0 else 1.0
        if t >= 1.0:
            t = 1.0
        for wid in list(self.subscribers.keys()):
            self._sync_window(wid, t=t)
        if t >= 1.0:
            self.finished = True

    def _sync_window(self, wid, t=None):
        sub = self.subscribers.get(wid)
        if sub is None:
            return
        window = sub['window']
        if window is None:
            return
        if t is None:
            elapsed = time.time() - self.start_time
            t = elapsed / self.duration if self.duration > 0 else 1.0
            if t < 0:
                t = 0.0
            if t > 1.0:
                t = 1.0
        pos = self.get_position_at(wid, t)
        if pos is None:
            return
        try:
            window.move(pos[0], pos[1])
        except Exception:
            pass


# ============================================================
# AnimationTrackRuntime - 动画轨道运行时（全局心跳）
# ============================================================
class AnimationTrackRuntime:
    """全局动画轨道管理器：创建轨道、心跳更新、窗口订阅/退订。"""

    KEEP_FINISHED_SECONDS = 5.0  # 轨道结束后保留多久，供晚到的窗口查询

    def __init__(self, player):
        self.player = player
        self.tracks = {}            # track_id -> AnimationTrack
        self.tracks_by_target = {}  # (code, name) -> track_id
        self.track_counter = 0

        # ===== 全局心跳：16ms 一帧（≈60fps） =====
        self.heartbeat = QTimer()
        self.heartbeat.setInterval(16)
        self.heartbeat.timeout.connect(self._on_heartbeat)
        self.heartbeat.start()
        print("[动画轨道] 全局心跳已启动 (16ms/帧)")

    # ---------------- 轨道创建 ----------------

    def create_track(self, target_code, target_name, animations):
        """创建一条新轨道。同一 target 上的旧轨道被打断，旧订阅者迁移到新轨道。"""
        key = (target_code, target_name)

        # ===== 收集旧订阅者，打断旧轨道 =====
        old_subscribers = []
        old_id = self.tracks_by_target.get(key)
        if old_id and old_id in self.tracks:
            old_track = self.tracks[old_id]
            old_subscribers = list(old_track.subscribers.values())
            old_track.finished = True
            old_track.finalized = True
            del self.tracks[old_id]
            print(f"[动画轨道] 打断旧轨道 {old_id} (target={target_code}:{target_name})")

        # ===== 创建新轨道 =====
        self.track_counter += 1
        track_id = f"track_{self.track_counter}_{int(time.time() * 1000)}"
        track = AnimationTrack(track_id, target_code, target_name, animations, self.player)
        self.tracks[track_id] = track
        self.tracks_by_target[key] = track_id

        print(f"[动画轨道] 创建 {track_id}: target={target_code}:{target_name}, "
              f"时长={track.duration:.2f}s, 模式={track.move_mode}, 缓动={track.easing}")

        # ===== 旧订阅者迁移到新轨道（用当前位置作为锚点） =====
        for sub in old_subscribers:
            w = sub.get('window')
            if w is None:
                continue
            try:
                if hasattr(w, 'isVisible') and w.isVisible():
                    track.add_subscriber(w, w.x(), w.y(), w.width(), w.height())
            except Exception:
                pass

        return track

    # ---------------- 轨道查询 ----------------

    def find_track(self, target_code, target_name):
        """查找某个 target 上的轨道（含刚结束、仍在保留期内的）"""
        key = (target_code, target_name)
        track_id = self.tracks_by_target.get(key)
        if not track_id:
            return None
        return self.tracks.get(track_id)

    def _find_visible_windows(self, target_code, target_name):
        """查找某个 target 下所有可见的窗口对象"""
        windows = []
        try:
            ce = self.player.command_executor
        except Exception:
            return windows

        if target_code == 'group':
            bucket = ce.window_groups.get(target_name, [])
        elif target_code == 'class':
            bucket = ce.window_classes.get(target_name, [])
        else:
            return windows

        for w in list(bucket):
            if w is None:
                continue
            try:
                if hasattr(w, 'isVisible') and w.isVisible():
                    windows.append(w)
            except Exception:
                pass
        return windows

    # ---------------- 窗口订阅 ----------------

    def subscribe_window(self, window, target_code, target_name,
                          initial_x, initial_y, width, height):
        """
        窗口出现时调用。返回 True 表示已被轨道处理（订阅或瞬移到终点），
        返回 False 表示没有对应轨道，调用方可以走旧逻辑
        """
        track = self.find_track(target_code, target_name)
        if track is None:
            return False

        # ===== 轨道已结束：窗口直接出现在终点 =====
        if track.is_finished():
            try:
                track.add_subscriber(window, initial_x, initial_y, width, height)
                track._sync_window(id(window), t=1.0)
                track.remove_subscriber(window)
                print(f"[动画轨道] 轨道 {track.track_id} 已走完，窗口瞬移到终点")
            except Exception as e:
                print(f"[动画轨道] 瞬移到终点失败: {e}")
            return True

        # ===== 轨道进行中：订阅，立即对齐到当前时刻 =====
        try:
            track.add_subscriber(window, initial_x, initial_y, width, height)
            elapsed = time.time() - track.start_time
            t = elapsed / track.duration if track.duration > 0 else 1.0
            print(f"[动画轨道] 窗口订阅 {track.track_id}，当前进度 {t*100:.1f}%")
        except Exception as e:
            print(f"[动画轨道] 订阅失败: {e}")
        return True

    def unsubscribe_window(self, window):
        """窗口关闭时退订所有轨道"""
        wid = id(window)
        for track in list(self.tracks.values()):
            if wid in track.subscribers:
                track.remove_subscriber(window)

    # ---------------- 心跳 ----------------

    def _on_heartbeat(self):
        now = time.time()
        to_remove = []
        for track_id, track in list(self.tracks.items()):
            try:
                if not track.finished:
                    track.tick()
                end_time = track.start_time + track.duration
                if track.finished and (now - end_time) > self.KEEP_FINISHED_SECONDS:
                    to_remove.append(track_id)
            except Exception as e:
                print(f"[动画轨道] 心跳处理 {track_id} 出错: {e}")
                to_remove.append(track_id)

        for track_id in to_remove:
            track = self.tracks.pop(track_id, None)
            if track is not None:
                key = (track.target_code, track.target_name)
                if self.tracks_by_target.get(key) == track_id:
                    del self.tracks_by_target[key]

    def stop(self):
        """停止心跳（程序退出时调用）"""
        try:
            self.heartbeat.stop()
        except Exception:
            pass


# ============================================================
# ArrayLineDebugOverlay - 半透明阵列调试线
# ============================================================
DEBUG_SHOW_ARRAY_LINES = True


class ArrayLineDebugOverlay(QWidget):
    """半透明全屏窗口，调试时显示阵列形状与绿点。"""

    def __init__(self, player, array_runtime):
        super().__init__(None)
        self.player = player
        self.array_runtime = array_runtime
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setStyleSheet("background: transparent;")
        screen = QApplication.primaryScreen()
        if screen:
            self.setGeometry(screen.geometry())
        else:
            self.setGeometry(0, 0, 1920, 1080)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setOpacity(0.5)

        seen = set()
        for group_name, arr in self.array_runtime.group_to_array.items():
            arr_id = id(arr)
            if arr_id in seen:
                continue
            seen.add(arr_id)

            # ===== 关键修复：只绘制启用了"阵列调试线"的阵列 =====
            if not isinstance(arr, dict):
                continue
            if not arr.get('debug_line', False):
                continue

            N = self.array_runtime._count_group_notes(group_name)
            if N <= 0:
                continue
            try:
                points = self.array_runtime._compute_points(arr, N, group_name)
            except Exception:
                continue
            self._draw_shape(painter, arr, points, group_name)
            self._draw_points(painter, points)

    def _draw_shape(self, painter, arr, points, group_name=None):
        arr_type = arr.get('type', '')
        pen = QPen(QColor(255, 0, 0, 180), 2, Qt.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        if arr_type == '直线阵列' and len(points) >= 2:
            p0 = points[0]; p1 = points[-1]
            painter.drawLine(int(p0[0]), int(p0[1]), int(p1[0]), int(p1[1]))
        elif arr_type == '环形阵列':
            cx, cy = self.array_runtime._resolve_origin(arr, group_name)
            rx = self.array_runtime._get_radius_px(arr, 'radius_x', 200)
            ry = self.array_runtime._get_radius_px(arr, 'radius_y', 200)
            painter.drawEllipse(int(cx - rx), int(cy - ry),
                                int(rx * 2), int(ry * 2))
        elif arr_type == '多边形阵列':
            cx, cy = self.array_runtime._resolve_origin(arr, group_name)
            rx = self.array_runtime._get_radius_px(arr, 'radius_x', 200)
            ry = self.array_runtime._get_radius_px(arr, 'radius_y', 200)
            rad = math.radians(float(arr.get('angle', 0)))
            try:
                sides = int(arr.get('sides', 6))
            except (TypeError, ValueError):
                sides = 6
            poly = QPolygon()
            for i in range(sides):
                a = i * 2 * math.pi / sides - math.pi / 2 + rad
                poly.append(QPoint(int(cx + rx * math.cos(a)),
                                   int(cy + ry * math.sin(a))))
            painter.drawPolygon(poly)
        elif arr_type == '极坐标阵列':
            # 从锚点向每个挂载点的世界坐标画细红线
            cx, cy = self.array_runtime._resolve_origin(arr, group_name)
            for (px, py) in points:
                painter.drawLine(int(cx), int(cy), int(px), int(py))
        elif arr_type == 'SVG阵列':
            # 把缓存里的每条路径用折线连起来
            cache_paths = arr.get('_svg_paths_cache') or []
            if cache_paths:
                cx, cy = self.array_runtime._resolve_origin(arr, group_name)
                try:
                    svg_scale = float(arr.get('scale', 1.0))
                except (TypeError, ValueError):
                    svg_scale = 1.0
                if svg_scale <= 0:
                    svg_scale = 1.0
                ccx = arr.get('_svg_center_x_cache', 0.0)
                ccy = arr.get('_svg_center_y_cache', 0.0)
                angle = float(arr.get('angle', 0))
                rad_g = math.radians(angle)
                cos_g = math.cos(rad_g)
                sin_g = math.sin(rad_g)

                def _tf(rx, ry):
                    lx = rx - ccx
                    ly = ry - ccy
                    sx = lx * svg_scale
                    sy = ly * svg_scale
                    return (cx + sx * cos_g - sy * sin_g,
                            cy + sx * sin_g + sy * cos_g)

                for pts in cache_paths:
                    if len(pts) < 2:
                        continue
                    poly = QPolygon()
                    for (rx, ry) in pts:
                        tx, ty = _tf(rx, ry)
                        poly.append(QPoint(int(tx), int(ty)))
                    painter.drawPolyline(poly)

    def _draw_points(self, painter, points):
        pen = QPen(QColor(0, 153, 51, 220), 2)
        painter.setPen(pen)
        painter.setBrush(QBrush(QColor(204, 255, 204, 180)))
        for (x, y) in points:
            painter.drawEllipse(int(x - 7), int(y - 7), 14, 14)


# ============================================================
# WindowTransitionManager - 窗口过渡动画管理器
# ============================================================
class WindowTransitionManager:
    """
    窗口过渡动画管理器
    负责为所有窗口类型（常规弹窗、图片框、视频框、模类框）提供统一的入场/出场动画支持
    完全复刻 窗口载入动画.py 中的动画效果
    """

    # 所有支持的动画类型（与 窗口载入动画.py 保持一致）
    ANIM_TYPES = {
        "fade": "淡入淡出",
        "slide_left": "从左滑入",
        "slide_right": "从右滑入",
        "slide_top": "从上滑入",
        "slide_bottom": "从下滑入",
        "slide_topleft": "从左上滑入",
        "slide_topright": "从右上滑入",
        "slide_bottomleft": "从左下滑入",
        "slide_bottomright": "从右下滑入",
        "micro_slide_left": "左侧微滑入",
        "micro_slide_right": "右侧微滑入",
        "micro_slide_top": "上方微滑入",
        "micro_slide_bottom": "下方微滑入",
        "micro_slide_topleft": "左上微滑入",
        "micro_slide_topright": "右上微滑入",
        "micro_slide_bottomleft": "左下微滑入",
        "micro_slide_bottomright": "右下微滑入",
        "bounce_left": "左弹跳",
        "bounce_right": "右弹跳",
        "bounce_top": "上弹跳",
        "bounce_bottom": "下弹跳",
        "elastic_top_left": "左上弹性",
        "elastic_top_right": "右上弹性",
        "elastic_bottom_left": "左下弹性",
        "elastic_bottom_right": "右下弹性",
        "elastic_top": "上弹性",
        "elastic_right": "右弹性",
        "elastic_bottom": "下弹性",
        "elastic_left": "左弹性",
        "expand_up": "向上展开",
        "expand_down": "向下展开",
        "expand_left": "向左展开",
        "expand_right": "向右展开",
        "expand_topleft": "左上展开",
        "expand_topright": "右上展开",
        "expand_bottomleft": "左下展开",
        "expand_bottomright": "右下展开",
        "flash": "闪入",
        "hard_flash": "硬闪入",
    }

    # 出场动画映射（入场动画 -> 对应的出场动画）
    EXIT_ANIM_MAP = {
        "fade": "fade",
        "slide_left": "slide_left",
        "slide_right": "slide_right",
        "slide_top": "slide_top",
        "slide_bottom": "slide_bottom",
        "slide_topleft": "slide_topleft",
        "slide_topright": "slide_topright",
        "slide_bottomleft": "slide_bottomleft",
        "slide_bottomright": "slide_bottomright",
        "micro_slide_left": "micro_slide_left",
        "micro_slide_right": "micro_slide_right",
        "micro_slide_top": "micro_slide_top",
        "micro_slide_bottom": "micro_slide_bottom",
        "micro_slide_topleft": "micro_slide_topleft",
        "micro_slide_topright": "micro_slide_topright",
        "micro_slide_bottomleft": "micro_slide_bottomleft",
        "micro_slide_bottomright": "micro_slide_bottomright",
        "bounce_left": "bounce_left",
        "bounce_right": "bounce_right",
        "bounce_top": "bounce_top",
        "bounce_bottom": "bounce_bottom",
        "elastic_top_left": "elastic_top_left",
        "elastic_top_right": "elastic_top_right",
        "elastic_bottom_left": "elastic_bottom_left",
        "elastic_bottom_right": "elastic_bottom_right",
        "elastic_top": "elastic_top",
        "elastic_right": "elastic_right",
        "elastic_bottom": "elastic_bottom",
        "elastic_left": "elastic_left",
        "expand_up": "expand_up",
        "expand_down": "expand_down",
        "expand_left": "expand_left",
        "expand_right": "expand_right",
        "expand_topleft": "expand_topleft",
        "expand_topright": "expand_topright",
        "expand_bottomleft": "expand_bottomleft",
        "expand_bottomright": "expand_bottomright",
        "flash": "flash",
        "hard_flash": "hard_flash",
    }

    def __init__(self, player):
        self.player = player
        self._animations = {}  # 存储窗口动画状态
        self._default_duration = 500
        self._default_easing = QEasingCurve.InOutQuad

    # ==================== 入场首帧预应用 ====================

    def _calc_enter_initial_geometry(self, anim_type, target_geometry, distance=50):
        """根据入场动画类型与最终目标几何，计算首帧几何。

        distance 参数仅对 micro_slide_* 生效，单位 px，默认 50。
        """
        if not anim_type:
            return QRect(target_geometry)

        screen = QApplication.primaryScreen()
        if screen:
            screen_rect = screen.availableGeometry()
            screen_w = screen_rect.width()
            screen_h = screen_rect.height()
        else:
            screen_w, screen_h = 1920, 1080

        tx = target_geometry.x()
        ty = target_geometry.y()
        tw = target_geometry.width()
        th = target_geometry.height()

        # ===== 位置不变的动画 =====
        if anim_type in ("fade", "flash", "hard_flash"):
            return QRect(tx, ty, tw, th)

        # ===== micro_slide_*：从目标位置偏移一小段起步 =====
        if anim_type.startswith("micro_slide_"):
            try:
                _dist = int(float(distance))
            except (ValueError, TypeError):
                _dist = 50
            _dist = max(0, min(300, _dist))
            _dir = anim_type[len("micro_slide_"):]
            _ox = 0
            _oy = 0
            if _dir in ("left", "topleft", "bottomleft"):
                _ox = -_dist
            elif _dir in ("right", "topright", "bottomright"):
                _ox = _dist
            if _dir in ("top", "topleft", "topright"):
                _oy = -_dist
            elif _dir in ("bottom", "bottomleft", "bottomright"):
                _oy = _dist
            return QRect(tx + _ox, ty + _oy, tw, th)

        # ===== slide_*：屏幕外起步 =====
        if anim_type == "slide_left":
            return QRect(-tw - 100, ty, tw, th)
        if anim_type == "slide_right":
            return QRect(screen_w + 100, ty, tw, th)
        if anim_type == "slide_top":
            return QRect(tx, -th - 100, tw, th)
        if anim_type == "slide_bottom":
            return QRect(tx, screen_h + 100, tw, th)
        if anim_type == "slide_topleft":
            return QRect(-tw - 100, -th - 100, tw, th)
        if anim_type == "slide_topright":
            return QRect(screen_w + 100, -th - 100, tw, th)
        if anim_type == "slide_bottomleft":
            return QRect(-tw - 100, screen_h + 100, tw, th)
        if anim_type == "slide_bottomright":
            return QRect(screen_w + 100, screen_h + 100, tw, th)

        # ===== bounce_*：屏幕外更远处起步 =====
        if anim_type == "bounce_left":
            return QRect(-tw - 100, ty, tw, th)
        if anim_type == "bounce_right":
            return QRect(screen_w + 100, ty, tw, th)
        if anim_type == "bounce_top":
            return QRect(tx, -th - 100, tw, th)
        if anim_type == "bounce_bottom":
            return QRect(tx, screen_h + 100, tw, th)

        # ===== elastic_*：目标位置偏移一个窗口宽/高 =====
        if anim_type == "elastic_left":
            return QRect(tx - tw, ty, tw, th)
        if anim_type == "elastic_right":
            return QRect(tx + tw, ty, tw, th)
        if anim_type == "elastic_top":
            return QRect(tx, ty - th, tw, th)
        if anim_type == "elastic_bottom":
            return QRect(tx, ty + th, tw, th)
        if anim_type == "elastic_top_left":
            return QRect(tx - tw, ty - th, tw, th)
        if anim_type == "elastic_top_right":
            return QRect(tx + tw, ty - th, tw, th)
        if anim_type == "elastic_bottom_left":
            return QRect(tx - tw, ty + th, tw, th)
        if anim_type == "elastic_bottom_right":
            return QRect(tx + tw, ty + th, tw, th)

        # ===== expand_*：锚点处 0 尺寸 =====
        if anim_type.startswith("expand_"):
            anchor = anim_type.split("_", 1)[1]
            if anchor == "up":
                return QRect(tx + tw // 2, ty + th, 0, 0)
            if anchor == "down":
                return QRect(tx + tw // 2, ty, 0, 0)
            if anchor == "left":
                return QRect(tx + tw, ty, 0, th)
            if anchor == "right":
                return QRect(tx, ty, 0, th)
            if anchor == "topleft":
                return QRect(tx, ty, 0, 0)
            if anchor == "topright":
                return QRect(tx + tw, ty, 0, 0)
            if anchor == "bottomleft":
                return QRect(tx, ty + th, 0, 0)
            if anchor == "bottomright":
                return QRect(tx + tw, ty + th, 0, 0)
            return QRect(tx, ty, 0, 0)

        # 未知：位置不变
        return QRect(tx, ty, tw, th)

    def _hide_all_children_for_expand(self, window):
        """展开动画前隐藏所有子控件。"""
        try:
            for child in window.findChildren(
                    (QLabel, QPushButton, QLineEdit, QRadioButton, QCheckBox,
                     QProgressBar, QGroupBox, QTabWidget, QFrame)):
                try:
                    child.setVisible(False)
                except Exception:
                    pass
        except Exception:
            pass

    def apply_enter_initial_state(self, window, transition_config,
                                   target_geometry, target_opacity=1.0):
        """在窗口第一次 show() 之前，预应用入场动画的首帧状态

        返回 True 表示已应用（窗口当前几何/透明度即首帧）；
        返回 False 表示没有有效入场动画，调用方自行把窗口放到目标位置
        """
        if window is None:
            return False

        anim_type, duration, easing, params = self.get_enter_animation(transition_config)
        if not anim_type:
            return False

        # ===== 保存最终目标信息（供动画终点使用） =====
        try:
            window._target_x = target_geometry.x()
            window._target_y = target_geometry.y()
            window._target_rect = QRect(target_geometry)
            window.target_opacity = target_opacity
            window._enter_target_geometry = QRect(target_geometry)
            window._enter_target_opacity = target_opacity
        except Exception:
            pass

        # ===== 计算首帧几何 =====
        _micro_distance = 50
        try:
            if isinstance(params, dict):
                _micro_distance = params.get("distance", 50)
        except Exception:
            _micro_distance = 50
        initial_geometry = self._calc_enter_initial_geometry(anim_type, target_geometry, _micro_distance)

        # ===== 计算首帧透明度 =====
        if anim_type in ("fade", "flash", "hard_flash"):
            initial_opacity = 0.0
        else:
            initial_opacity = target_opacity

        # ===== 实际应用 =====
        try:
            if anim_type.startswith("expand_"):
                window.setMinimumSize(0, 0)
                window.setMaximumSize(16777215, 16777215)
                self._hide_all_children_for_expand(window)

            window.setGeometry(initial_geometry)
            window.setWindowOpacity(initial_opacity)

            window._enter_initial_state_applied = True
            window._enter_initial_geometry = QRect(initial_geometry)
            window._enter_initial_opacity = initial_opacity
            window._enter_anim_type = anim_type

            print(f"  [入场首帧] 预应用成功: anim_type={anim_type}, "
                  f"首帧=({initial_geometry.x()},{initial_geometry.y()},"
                  f"{initial_geometry.width()}x{initial_geometry.height()}), "
                  f"终点=({target_geometry.x()},{target_geometry.y()},"
                  f"{target_geometry.width()}x{target_geometry.height()}), "
                  f"首帧透明度={initial_opacity:.2f}")
            return True
        except Exception as e:
            print(f"  [入场首帧] 预应用失败: {e}")
            import traceback
            traceback.print_exc()
            return False

    def get_enter_animation(self, transition_config):
        """
        从 transition 配置中提取入场动画类型和参数
        Args:
            transition_config: dict 或 str，来自音符的 transition 字段
        Returns:
            tuple: (anim_type, duration, easing, params) 或 (None, None, None, None)
        """
        print(f"\n[调试] ========== get_enter_animation 被调用 ==========")
        print(f"[调试] transition_config = {transition_config}")
        print(f"[调试] transition_config 类型 = {type(transition_config).__name__}")

        if not transition_config:
            print(f"[调试] 【错了】 transition_config 为空，返回 None")
            return None, None, None, None

        if isinstance(transition_config, str):
            # 旧格式：直接是动画类型字符串
            print(f"[调试] 字符串格式，anim_type = {transition_config}")
            if transition_config in self.ANIM_TYPES:
                print(f"[调试] 【对了】 有效动画类型: {transition_config}")
                return transition_config, self._default_duration, self._default_easing, {}
            print(f"[调试] 【错了】 未知动画类型: {transition_config}")
            return None, None, None, None

        if isinstance(transition_config, dict):
            # 新格式：包含 type, duration, easing 等
            print(f"[调试] 字典格式，keys = {list(transition_config.keys())}")

            # ===== 关键修复：检查是否有 'enter' 子字段 =====
            if "enter" in transition_config:
                print(f"[调试] 检测到 'enter' 子字段，提取之")
                enter_config = transition_config.get("enter")
                print(f"[调试] enter_config = {enter_config}")
                if isinstance(enter_config, str):
                    enter_config = {"type": enter_config}
                if isinstance(enter_config, dict):
                    transition_config = enter_config
                    print(f"[调试] 使用 enter_config: {transition_config}")
                else:
                    print(f"[调试] 【错了】 enter_config 不是字典或字符串: {enter_config}")
                    return None, None, None, None

            anim_type = transition_config.get("type")
            print(f"[调试] anim_type = {anim_type}")

            if anim_type not in self.ANIM_TYPES:
                print(f"[调试] 【错了】 anim_type 不在 ANIM_TYPES 中: {anim_type}")
                print(f"[调试] ANIM_TYPES = {list(self.ANIM_TYPES.keys())}")
                return None, None, None, None

            duration = transition_config.get("duration", self._default_duration)
            print(f"[调试] duration = {duration}")

            easing_name = transition_config.get("easing", "InOutQuad")
            print(f"[调试] easing_name = {easing_name}")

            # 缓动映射
            easing_map = {
                "Linear": QEasingCurve.Linear,
                "InQuad": QEasingCurve.InQuad,
                "OutQuad": QEasingCurve.OutQuad,
                "InOutQuad": QEasingCurve.InOutQuad,
                "InCubic": QEasingCurve.InCubic,
                "OutCubic": QEasingCurve.OutCubic,
                "InOutCubic": QEasingCurve.InOutCubic,
                "InQuart": QEasingCurve.InQuart,
                "OutQuart": QEasingCurve.OutQuart,
                "InOutQuart": QEasingCurve.InOutQuart,
                "InQuint": QEasingCurve.InQuint,
                "OutQuint": QEasingCurve.OutQuint,
                "InOutQuint": QEasingCurve.InOutQuint,
                "InSine": QEasingCurve.InSine,
                "OutSine": QEasingCurve.OutSine,
                "InOutSine": QEasingCurve.InOutSine,
                "InExpo": QEasingCurve.InExpo,
                "OutExpo": QEasingCurve.OutExpo,
                "InOutExpo": QEasingCurve.InOutExpo,
                "InCirc": QEasingCurve.InCirc,
                "OutCirc": QEasingCurve.OutCirc,
                "InOutCirc": QEasingCurve.InOutCirc,
                "InElastic": QEasingCurve.InElastic,
                "OutElastic": QEasingCurve.OutElastic,
                "InOutElastic": QEasingCurve.InOutElastic,
                "InBack": QEasingCurve.InBack,
                "OutBack": QEasingCurve.OutBack,
                "InOutBack": QEasingCurve.InOutBack,
                "InBounce": QEasingCurve.InBounce,
                "OutBounce": QEasingCurve.OutBounce,
                "InOutBounce": QEasingCurve.InOutBounce,
            }
            easing = easing_map.get(easing_name, QEasingCurve.InOutQuad)
            print(f"[调试] easing = {easing}")

            # 提取额外参数（如 amplitude, count 等）
            params = {}
            for key in ["amplitude", "count", "anchor", "target_rect", "distance"]:
                if key in transition_config:
                    params[key] = transition_config[key]
            print(f"[调试] params = {params}")
            print(f"[调试] 【对了】 返回: anim_type={anim_type}, duration={duration}, easing={easing}, params={params}")
            print(f"[调试] ========== get_enter_animation 结束 ==========\n")
            return anim_type, duration, easing, params

        print(f"[调试] 【错了】 transition_config 既不是字符串也不是字典: {type(transition_config).__name__}")
        return None, None, None, None

    def play_enter_animation(self, window, transition_config, target_rect=None, anchor=None):
        """
        播放窗口入场动画
        Args:
            window: QWidget 窗口实例
            transition_config: 过渡配置（来自音符的 transition 字段）
            target_rect: QRect 目标矩形（展开动画需要）
            anchor: str 锚点方向（展开动画需要）
        Returns:
            bool: 是否成功播放
        """
        print(f"\n[调试] ★★★★★ play_enter_animation 被调用 ★★★★★")
        print(f"[调试] window = {window}")
        print(f"[调试] window 类型 = {type(window).__name__}")
        print(f"[调试] window.isVisible() = {window.isVisible() if hasattr(window, 'isVisible') else 'N/A'}")
        print(f"[调试] window.geometry() = {window.geometry() if hasattr(window, 'geometry') else 'N/A'}")
        print(f"[调试] window.pos() = {window.pos() if hasattr(window, 'pos') else 'N/A'}")
        print(f"[调试] transition_config = {transition_config}")
        print(f"[调试] target_rect = {target_rect}")
        print(f"[调试] anchor = {anchor}")

        if not window or not transition_config:
            print(f"[调试] 【错了】 条件不满足: window={window}, transition_config={transition_config}")
            return False

        # 从配置中提取动画信息
        anim_type, duration, easing, params = self.get_enter_animation(transition_config)
        print(f"[调试] anim_type = {anim_type}")
        print(f"[调试] duration = {duration}")
        print(f"[调试] easing = {easing}")
        print(f"[调试] params = {params}")

        if anim_type is None:
            print(f"[调试] 【错了】 anim_type 为 None，退出")
            return False

        # 如果窗口已被标记为正在动画中，跳过
        if hasattr(window, '_animating') and window._animating:
            print(f"[调试] ⏳ 窗口正在动画中，跳过")
            return False

        # 标记窗口正在动画中
        window._animating = True
        print(f"[调试] 【对了】 window._animating 已设为 True")

        print(f"[调试] [过渡动画] 入场: {anim_type} (时长={duration}ms)")

        # 根据动画类型执行不同的动画
        try:
            if anim_type == "fade":
                print(f"[调试] 执行 _animate_fade_in")
                self._animate_fade_in(window, duration, easing)
            elif anim_type.startswith("micro_slide_"):
                direction = anim_type[len("micro_slide_"):]
                _dist = 50
                try:
                    if isinstance(params, dict):
                        _dist = params.get("distance", 50)
                except Exception:
                    _dist = 50
                try:
                    _dist = int(float(_dist))
                except (ValueError, TypeError):
                    _dist = 50
                _dist = max(0, min(300, _dist))
                print(f"[调试] 执行 _animate_micro_slide_in, direction={direction}, distance={_dist}")
                self._animate_micro_slide_in(window, direction, duration, easing, _dist)
            elif anim_type.startswith("slide_"):
                direction = anim_type.split("_")[1]
                print(f"[调试] 执行 _animate_slide_in, direction={direction}")
                self._animate_slide_in(window, direction, duration, easing)
            elif anim_type.startswith("bounce_"):
                direction = anim_type.split("_")[1]
                print(f"[调试] 执行 _animate_bounce_in, direction={direction}")
                self._animate_bounce_in(window, direction, duration, easing)
            elif anim_type.startswith("elastic_"):
                parts = anim_type.split("_")
                if len(parts) == 3:
                    direction = f"{parts[1]}_{parts[2]}"
                else:
                    direction = parts[1]
                print(f"[调试] 执行 _animate_elastic_in, direction={direction}")
                self._animate_elastic_in(window, direction, duration, easing)
            elif anim_type.startswith("expand_"):
                anchor = anim_type.split("_")[1]
                print(f"[调试] 执行 _animate_expand_in, anchor={anchor}")
                self._animate_expand_in(window, anchor, duration, easing, target_rect)
            elif anim_type == "flash":
                print(f"[调试] 执行 _animate_flash_in")
                self._animate_flash_in(window, duration, easing)
            elif anim_type == "hard_flash":
                print(f"[调试] 执行 _animate_hard_flash_in")
                self._animate_hard_flash_in(window, duration, easing)
            else:
                # 未知动画类型，直接显示
                print(f"[调试] 【错了】 未知动画类型: {anim_type}，直接显示")
                window.show()
                window._animating = False
                return True

            # 动画完成后清理标志
            def on_anim_finished():
                print(f"[调试] 【对了】 动画完成回调，重置 _animating")
                if hasattr(window, '_animating'):
                    window._animating = False

            QTimer.singleShot(duration + 50, on_anim_finished)
            print(f"[调试] 【对了】 动画已启动，将在 {duration + 50}ms 后重置 _animating")

            return True

        except Exception as e:
            print(f"[调试] 【错了】 入场动画失败: {e}")
            import traceback
            traceback.print_exc()
            window._animating = False
            window.show()
            return False

    def play_exit_animation(self, window, transition_config, on_complete=None):
        """
        播放窗口出场动画
        Args:
            window: QWidget 窗口实例
            transition_config: 过渡配置（来自音符的 transition 字段）
            on_complete: 动画完成后的回调函数
        Returns:
            bool: 是否成功播放
        """
        if not window:
            if on_complete:
                on_complete()
            return False

        if not transition_config:
            if on_complete:
                on_complete()
            return False

        print(f"  [调试] play_exit_animation 被调用，transition_config = {transition_config}")

        # ===== 关键修复：提取 exit 配置，而不是 enter =====
        exit_config = None
        if isinstance(transition_config, dict):
            if "exit" in transition_config:
                exit_config = transition_config.get("exit")
                print(f"  [调试] 从 transition_config 提取 exit_config = {exit_config}")
            else:
                # 如果没有 exit 字段，尝试使用整个配置（兼容旧格式）
                exit_config = transition_config
                print(f"  [调试] 直接使用 transition_config 作为 exit_config = {exit_config}")
        elif isinstance(transition_config, str):
            exit_config = {"type": transition_config}
            print(f"  [调试] 字符串转换为 dict: {exit_config}")

        if not exit_config:
            print(f"  [调试] 【错了】 exit_config 为空，直接关闭")
            if on_complete:
                on_complete()
            return False

        # 从 exit_config 中提取动画信息（直接使用，不再调用 get_enter_animation）
        anim_type = None
        duration = self._default_duration
        easing = self._default_easing
        params = {}

        if isinstance(exit_config, dict):
            anim_type = exit_config.get("type")
            duration = exit_config.get("duration", self._default_duration)
            easing_name = exit_config.get("easing", "InOutQuad")
            # 缓动映射
            easing_map = {
                "Linear": QEasingCurve.Linear,
                "InQuad": QEasingCurve.InQuad,
                "OutQuad": QEasingCurve.OutQuad,
                "InOutQuad": QEasingCurve.InOutQuad,
                "InCubic": QEasingCurve.InCubic,
                "OutCubic": QEasingCurve.OutCubic,
                "InOutCubic": QEasingCurve.InOutCubic,
                "InQuart": QEasingCurve.InQuart,
                "OutQuart": QEasingCurve.OutQuart,
                "InOutQuart": QEasingCurve.InOutQuart,
                "InQuint": QEasingCurve.InQuint,
                "OutQuint": QEasingCurve.OutQuint,
                "InOutQuint": QEasingCurve.InOutQuint,
                "InSine": QEasingCurve.InSine,
                "OutSine": QEasingCurve.OutSine,
                "InOutSine": QEasingCurve.InOutSine,
                "InExpo": QEasingCurve.InExpo,
                "OutExpo": QEasingCurve.OutExpo,
                "InOutExpo": QEasingCurve.InOutExpo,
                "InCirc": QEasingCurve.InCirc,
                "OutCirc": QEasingCurve.OutCirc,
                "InOutCirc": QEasingCurve.InOutCirc,
                "InElastic": QEasingCurve.InElastic,
                "OutElastic": QEasingCurve.OutElastic,
                "InOutElastic": QEasingCurve.InOutElastic,
                "InBack": QEasingCurve.InBack,
                "OutBack": QEasingCurve.OutBack,
                "InOutBack": QEasingCurve.InOutBack,
                "InBounce": QEasingCurve.InBounce,
                "OutBounce": QEasingCurve.OutBounce,
                "InOutBounce": QEasingCurve.InOutBounce,
            }
            easing = easing_map.get(easing_name, QEasingCurve.InOutQuad)
            for key in ["amplitude", "count", "anchor", "target_rect", "distance"]:
                if key in exit_config:
                    params[key] = exit_config[key]
        elif isinstance(exit_config, str):
            anim_type = exit_config

        print(f"  [调试] exit_anim_type = {anim_type}, duration = {duration}")

        if anim_type is None:
            print(f"  [调试] 【错了】 无法获取动画类型，直接关闭")
            if on_complete:
                on_complete()
            return False

        # 获取对应的出场动画类型（如果配置的是入场类型，映射到出场类型）
        exit_anim_type = self.EXIT_ANIM_MAP.get(anim_type, anim_type)
        print(f"  [过渡动画] 出场: {exit_anim_type} (时长={duration}ms)")

        try:
            if exit_anim_type == "fade":
                self._animate_fade_out(window, duration, easing, on_complete)
            elif exit_anim_type.startswith("micro_slide_"):
                direction = exit_anim_type[len("micro_slide_"):]
                _dist = 50
                try:
                    if isinstance(params, dict):
                        _dist = params.get("distance", 50)
                except Exception:
                    _dist = 50
                try:
                    _dist = int(float(_dist))
                except (ValueError, TypeError):
                    _dist = 50
                _dist = max(0, min(300, _dist))
                self._animate_micro_slide_out(window, direction, duration, easing, _dist, on_complete)
            elif exit_anim_type.startswith("slide_"):
                direction = exit_anim_type.split("_")[1]
                self._animate_slide_out(window, direction, duration, easing, on_complete)
            elif exit_anim_type.startswith("bounce_"):
                direction = exit_anim_type.split("_")[1]
                self._animate_bounce_out(window, direction, duration, easing, on_complete)
            elif exit_anim_type.startswith("elastic_"):
                parts = exit_anim_type.split("_")
                if len(parts) == 3:
                    direction = f"{parts[1]}_{parts[2]}"
                else:
                    direction = parts[1]
                self._animate_elastic_out(window, direction, duration, easing, on_complete)
            elif exit_anim_type.startswith("expand_"):
                anchor = exit_anim_type.split("_")[1]
                self._animate_expand_out(window, anchor, duration, easing, on_complete)
            elif exit_anim_type == "flash":
                self._animate_flash_out(window, duration, easing, on_complete)
            elif exit_anim_type == "hard_flash":
                self._animate_hard_flash_out(window, duration, easing, on_complete)
            else:
                # 未知动画类型，直接关闭
                print(f"  [调试] 【错了】 未知出场动画类型: {exit_anim_type}")
                if on_complete:
                    on_complete()
                return True

            return True

        except Exception as e:
            print(f"  [过渡动画] 出场动画失败: {e}")
            import traceback
            traceback.print_exc()
            if on_complete:
                on_complete()
            return False

    # ==================== 具体的动画实现 ====================

    def _animate_fade_in(self, window, duration, easing):
        """淡入动画"""
        if not window:
            return
        _target_op = getattr(window, 'target_opacity', 1.0)
        window.setWindowOpacity(0.0)
        window.show()
        anim = QPropertyAnimation(window, b"windowOpacity")
        anim.setDuration(duration)
        anim.setStartValue(0.0)
        anim.setEndValue(_target_op)
        anim.setEasingCurve(easing)
        anim.start()
        # 保存引用防止被回收
        window._fade_anim = anim

    def _animate_fade_out(self, window, duration, easing, on_complete):
        """淡出动画"""
        if not window:
            if on_complete:
                on_complete()
            return
        # ===== 新增：检查并保留 shell 模式的几何信息 =====
        self._save_geometry_for_shell_mode(window)
        _target_op = getattr(window, 'target_opacity', 1.0)
        anim = QPropertyAnimation(window, b"windowOpacity")
        anim.setDuration(duration)
        anim.setStartValue(_target_op)
        anim.setEndValue(0.0)
        anim.setEasingCurve(easing)
        if on_complete:
            anim.finished.connect(on_complete)
        else:
            anim.finished.connect(window.close)
        anim.start()
        window._fade_anim = anim

    def _animate_micro_slide_in(self, window, direction, duration, easing, distance=50):
        """微滑入场动画：窗口先出现在目标位置偏移 distance 像素处，再缓动到目标位置。

        缓动曲线固定使用 OutQuad（缓出）：
            - 开始快，结束慢，像"减速停住"
            - 符合微滑"出现后向目标方向缓动一小段后停止"的手感
            - 忽略外部传入的 easing，避免被 InOutQuad 等曲线覆盖
        """
        if not window:
            return

        try:
            distance = int(float(distance))
        except (ValueError, TypeError):
            distance = 50
        distance = max(0, min(300, distance))

        # ===== 计算起点偏移量 =====
        offset_x = 0
        offset_y = 0
        if direction in ("left", "topleft", "bottomleft"):
            offset_x = -distance
        elif direction in ("right", "topright", "bottomright"):
            offset_x = distance
        if direction in ("top", "topleft", "topright"):
            offset_y = -distance
        elif direction in ("bottom", "bottomleft", "bottomright"):
            offset_y = distance

        # ===== 目标位置 =====
        if hasattr(window, '_target_x') and hasattr(window, '_target_y'):
            target_x = window._target_x
            target_y = window._target_y
        else:
            target_x = window.x()
            target_y = window.y()

        # ===== 起点：目标位置 + 偏移量 =====
        start_x = target_x + offset_x
        start_y = target_y + offset_y

        # ===== 首帧已由 apply_enter_initial_state 预应用时：以窗口当前几何为起点 =====
        if getattr(window, '_enter_initial_state_applied', False):
            start_x = window.x()
            start_y = window.y()
            if not window.isVisible():
                window.show()
        else:
            window.move(start_x, start_y)
            window.setWindowOpacity(getattr(window, 'target_opacity', 1.0))
            if not window.isVisible():
                window.show()

        if start_x == target_x and start_y == target_y:
            return

        anim = QPropertyAnimation(window, b"pos")
        anim.setDuration(int(duration))
        anim.setStartValue(QPoint(start_x, start_y))
        anim.setEndValue(QPoint(target_x, target_y))
        # ===== 微滑入场固定用缓出（OutQuad）=====
        anim.setEasingCurve(QEasingCurve.OutQuad)
        anim.start()
        window._micro_slide_anim = anim
        print(f"  [微滑入场] direction={direction}, distance={distance}px, "
              f"({start_x},{start_y}) -> ({target_x},{target_y}), 时长={duration}ms, 缓动=OutQuad(缓出)")

    def _animate_micro_slide_out(self, window, direction, duration, easing, distance=50, on_complete=None):
        """微滑出场动画：窗口从当前位置向指定方向偏移 distance 像素后关闭。

        缓动曲线固定使用 InQuad（缓入）：
            - 开始慢，结束快，像"慢慢启动后加速离开"
            - 符合微滑出场"从目标位置向一个方向缓动一小段后消失"的手感
            - 忽略外部传入的 easing，避免被 InOutQuad 等曲线覆盖
        """
        if not window:
            if on_complete:
                on_complete()
            return

        # ===== 保留 shell 模式的几何信息 =====
        self._save_geometry_for_shell_mode(window)

        try:
            distance = int(float(distance))
        except (ValueError, TypeError):
            distance = 50
        distance = max(0, min(300, distance))

        offset_x = 0
        offset_y = 0
        if direction in ("left", "topleft", "bottomleft"):
            offset_x = -distance
        elif direction in ("right", "topright", "bottomright"):
            offset_x = distance
        if direction in ("top", "topleft", "topright"):
            offset_y = -distance
        elif direction in ("bottom", "bottomleft", "bottomright"):
            offset_y = distance

        current_x = window.x()
        current_y = window.y()
        end_x = current_x + offset_x
        end_y = current_y + offset_y

        anim = QPropertyAnimation(window, b"pos")
        anim.setDuration(int(duration))
        anim.setStartValue(QPoint(current_x, current_y))
        anim.setEndValue(QPoint(end_x, end_y))
        # ===== 微滑出场固定用缓入（InQuad）=====
        anim.setEasingCurve(QEasingCurve.InQuad)
        if on_complete:
            anim.finished.connect(on_complete)
        else:
            anim.finished.connect(window.close)
        anim.start()
        window._micro_slide_anim = anim
        print(f"  [微滑出场] direction={direction}, distance={distance}px, "
              f"({current_x},{current_y}) -> ({end_x},{end_y}), 时长={duration}ms, 缓动=InQuad(缓入)")

    def _animate_slide_in(self, window, direction, duration, easing):
        if not window:
            return

        # ===== 首帧已由 apply_enter_initial_state 预应用时：
        #       直接以窗口当前几何为起点，终点来自 _target_x/_target_y =====
        if getattr(window, '_enter_initial_state_applied', False):
            start_x = window.x()
            start_y = window.y()
            if hasattr(window, '_target_x') and hasattr(window, '_target_y'):
                target_x = window._target_x
                target_y = window._target_y
            else:
                target_x, target_y = start_x, start_y
            if not window.isVisible():
                window.show()
        else:
            # ===== 旧路径（兼容）：重新计算起点 =====
            screen = QApplication.primaryScreen()
            if not screen:
                window.show()
                return
            screen_rect = screen.availableGeometry()
            if hasattr(window, '_target_x') and hasattr(window, '_target_y'):
                target_x = window._target_x
                target_y = window._target_y
            else:
                target_x, target_y = window.x(), window.y()
            w = window.width()
            h = window.height()
            if direction == "left":
                start_x, start_y = -w, target_y
            elif direction == "right":
                start_x, start_y = screen_rect.width(), target_y
            elif direction == "top":
                start_x, start_y = target_x, -h
            elif direction == "bottom":
                start_x, start_y = target_x, screen_rect.height()
            elif direction == "topleft":
                start_x, start_y = -w, -h
            elif direction == "topright":
                start_x, start_y = screen_rect.width(), -h
            elif direction == "bottomleft":
                start_x, start_y = -w, screen_rect.height()
            elif direction == "bottomright":
                start_x, start_y = screen_rect.width(), screen_rect.height()
            else:
                window.show()
                return
            window.move(start_x, start_y)
            window.setWindowOpacity(getattr(window, 'target_opacity', 1.0))
            if not window.isVisible():
                window.show()

        if start_x == target_x and start_y == target_y:
            return

        anim = QPropertyAnimation(window, b"pos")
        anim.setDuration(duration)
        anim.setStartValue(QPoint(start_x, start_y))
        anim.setEndValue(QPoint(target_x, target_y))
        anim.setEasingCurve(easing)
        anim.start()
        window._slide_anim = anim
        print(f"  [滑动入场] ({start_x},{start_y}) -> ({target_x},{target_y}), 时长={duration}ms")

    def _animate_slide_out(self, window, direction, duration, easing, on_complete):
        """滑动出场动画"""
        if not window:
            if on_complete:
                on_complete()
            return
        # ===== 新增：检查并保留 shell 模式的几何信息 =====
        self._save_geometry_for_shell_mode(window)
        screen = QApplication.primaryScreen()
        if not screen:
            if on_complete:
                on_complete()
            return
        screen_rect = screen.availableGeometry()
        current_x, current_y = window.x(), window.y()
        w = window.width()
        h = window.height()
        if direction == "left":
            end_x = -w
            end_y = current_y
        elif direction == "right":
            end_x = screen_rect.width()
            end_y = current_y
        elif direction == "top":
            end_x = current_x
            end_y = -h
        elif direction == "bottom":
            end_x = current_x
            end_y = screen_rect.height()
        elif direction == "topleft":
            end_x = -w
            end_y = -h
        elif direction == "topright":
            end_x = screen_rect.width()
            end_y = -h
        elif direction == "bottomleft":
            end_x = -w
            end_y = screen_rect.height()
        elif direction == "bottomright":
            end_x = screen_rect.width()
            end_y = screen_rect.height()
        else:
            if on_complete:
                on_complete()
            return
        anim = QPropertyAnimation(window, b"pos")
        anim.setDuration(duration)
        anim.setStartValue(window.pos())
        anim.setEndValue(QPoint(end_x, end_y))
        anim.setEasingCurve(easing)
        if on_complete:
            anim.finished.connect(on_complete)
        else:
            anim.finished.connect(window.close)
        anim.start()
        window._slide_anim = anim
    def _animate_bounce_in(self, window, direction, duration, easing):
        """弹跳入场动画 - 使用 QPropertyAnimation + OutBounce 实现。"""
        if not window:
            return

        # ===== 首帧已由 apply_enter_initial_state 预应用时：
        #       直接以窗口当前几何为起点，终点来自 _target_x/_target_y =====
        if getattr(window, '_enter_initial_state_applied', False):
            start_x = window.x()
            start_y = window.y()
            if hasattr(window, '_target_x') and hasattr(window, '_target_y'):
                target_x = window._target_x
                target_y = window._target_y
            else:
                target_x, target_y = start_x, start_y
            if not window.isVisible():
                window.show()
        else:
            # ===== 旧路径（兼容）：重新计算起点 =====
            screen = QApplication.primaryScreen()
            if not screen:
                window.show()
                return
            screen_rect = screen.availableGeometry()
            w = window.width()
            h = window.height()
            if hasattr(window, '_target_x') and hasattr(window, '_target_y'):
                target_x = window._target_x
                target_y = window._target_y
            else:
                target_x, target_y = window.x(), window.y()
            if direction == "left":
                start_x, start_y = -w - 100, target_y
            elif direction == "right":
                start_x, start_y = screen_rect.width() + 100, target_y
            elif direction == "top":
                start_x, start_y = target_x, -h - 100
            elif direction == "bottom":
                start_x, start_y = target_x, screen_rect.height() + 100
            else:
                window.show()
                return
            window.move(start_x, start_y)
            window.setWindowOpacity(getattr(window, 'target_opacity', 1.0))
            if not window.isVisible():
                window.show()

        if start_x == target_x and start_y == target_y:
            return

        anim = QPropertyAnimation(window, b"pos")
        anim.setDuration(duration)
        anim.setStartValue(QPoint(start_x, start_y))
        anim.setEndValue(QPoint(target_x, target_y))
        anim.setEasingCurve(QEasingCurve.OutBounce)
        anim.start()
        window._bounce_seq_anim = anim
        print(f"  [弹跳入场] ({start_x},{start_y}) -> ({target_x},{target_y}), 时长={duration}ms")

    def _animate_bounce_out(self, window, direction, duration, easing, on_complete):
        """弹跳出场动画（窗口面向屏幕边缘的边先接触边缘）"""
        if not window:
            if on_complete:
                on_complete()
            return
        # ===== 新增：检查并保留 shell 模式的几何信息 =====
        self._save_geometry_for_shell_mode(window)
        screen = QApplication.primaryScreen()
        if not screen:
            if on_complete:
                on_complete()
            return

        screen_rect = screen.availableGeometry()
        current_x = window.x()
        current_y = window.y()
        w = window.width()
        h = window.height()

        print(f"  [弹跳出场] 方向: {direction}, 当前位置: ({current_x}, {current_y}), 尺寸: {w}x{h}")
        print(f"  [弹跳出场] 屏幕尺寸: {screen_rect.width()}x{screen_rect.height()}")

        # ===== 计算边缘位置（窗口的边接触屏幕边缘） =====
        if direction == "left":
            # 窗口的左边接触屏幕左边：窗口左边界 = 0
            contact_x = 0
            # 完全移出屏幕的位置：窗口左边界 = -窗口宽度
            end_x = -w
            final_x = end_x - 50
            import random
            final_y = current_y + random.randint(-20, 20)
            contact_point = QPoint(contact_x, current_y)
            end_point = QPoint(end_x, current_y)
            final_point = QPoint(final_x, final_y)
        elif direction == "right":
            # 窗口的右边接触屏幕右边：窗口右边界 = 屏幕宽度
            contact_x = screen_rect.width() - w
            end_x = screen_rect.width()
            final_x = end_x + 50
            import random
            final_y = current_y + random.randint(-20, 20)
            contact_point = QPoint(contact_x, current_y)
            end_point = QPoint(end_x, current_y)
            final_point = QPoint(final_x, final_y)
        elif direction == "top":
            # 窗口的顶部接触屏幕顶部：窗口上边界 = 0
            contact_y = 0
            end_y = -h
            final_y = end_y - 50
            import random
            final_x = current_x + random.randint(-20, 20)
            contact_point = QPoint(current_x, contact_y)
            end_point = QPoint(current_x, end_y)
            final_point = QPoint(final_x, final_y)
        elif direction == "bottom":
            # 窗口的底部接触屏幕底部：窗口底边界 = 屏幕高度
            contact_y = screen_rect.height() - h
            end_y = screen_rect.height()
            final_y = end_y + 50
            import random
            final_x = current_x + random.randint(-20, 20)
            contact_point = QPoint(current_x, contact_y)
            end_point = QPoint(current_x, end_y)
            final_point = QPoint(final_x, final_y)
        else:
            print(f"  [弹跳出场] 【错了】 未知方向: {direction}")
            if on_complete:
                on_complete()
            return

        print(f"  [弹跳出场] 接触点: ({contact_point.x()}, {contact_point.y()})")
        print(f"  [弹跳出场] 完全移出位置: ({end_point.x()}, {end_point.y()})")
        print(f"  [弹跳出场] 最终位置: ({final_point.x()}, {final_point.y()})")

        # ===== 创建顺序动画组（三段式弹跳） =====
        seq_anim = QSequentialAnimationGroup()

        # ===== 第一阶段：从当前位置快速弹跳到接触点（窗口的边接触屏幕边缘） =====
        bounce_contact = QPropertyAnimation(window, b"pos")
        bounce_contact.setDuration(int(duration * 0.5))
        bounce_contact.setStartValue(QPoint(current_x, current_y))
        bounce_contact.setEndValue(contact_point)
        bounce_contact.setEasingCurve(QEasingCurve.OutBounce)
        seq_anim.addAnimation(bounce_contact)
        print(f"  [弹跳出场] 第一阶段: 弹跳到接触点 ({contact_point.x()}, {contact_point.y()})")

        # ===== 第二阶段：从接触点弹跳到完全移出位置 =====
        bounce_out = QPropertyAnimation(window, b"pos")
        bounce_out.setDuration(int(duration * 0.35))
        bounce_out.setStartValue(contact_point)
        bounce_out.setEndValue(end_point)
        bounce_out.setEasingCurve(QEasingCurve.OutQuad)
        seq_anim.addAnimation(bounce_out)
        print(f"  [弹跳出场] 第二阶段: 弹跳到移出位置 ({end_point.x()}, {end_point.y()})")

        # ===== 第三阶段：完全飞出屏幕 =====
        final_jump = QPropertyAnimation(window, b"pos")
        final_jump.setDuration(int(duration * 0.15))
        final_jump.setStartValue(end_point)
        final_jump.setEndValue(final_point)
        final_jump.setEasingCurve(QEasingCurve.Linear)
        seq_anim.addAnimation(final_jump)
        print(f"  [弹跳出场] 第三阶段: 完全飞出 ({final_point.x()}, {final_point.y()})")

        # ===== 关键修复：使用 weakref 和检查防止回调崩溃 =====
        import weakref
        window_ref = weakref.ref(window)

        # 动画完成关闭窗口
        def on_seq_finished():
            w = window_ref()
            if not w:
                print(f"  [弹跳出场] 【警告】 窗口已销毁，跳过关闭")
                return
            if on_complete:
                on_complete()
            else:
                try:
                    if w.isVisible():
                        w.close()
                except:
                    pass

        seq_anim.finished.connect(on_seq_finished)
        seq_anim.start()
        window._bounce_seq_anim = seq_anim

    def _animate_elastic_in(self, window, direction, duration, easing):
        if not window:
            return

        # ===== 首帧已由 apply_enter_initial_state 预应用时：
        #       直接以窗口当前几何为起点，终点来自 _target_x/_target_y =====
        if getattr(window, '_enter_initial_state_applied', False):
            start_x = window.x()
            start_y = window.y()
            if hasattr(window, '_target_x') and hasattr(window, '_target_y'):
                target_x = window._target_x
                target_y = window._target_y
            else:
                target_x, target_y = start_x, start_y
            if not window.isVisible():
                window.show()
        else:
            # ===== 旧路径（兼容）：根据方向重新计算起点 =====
            if hasattr(window, '_target_x') and hasattr(window, '_target_y'):
                target_x = window._target_x
                target_y = window._target_y
            else:
                target_x, target_y = window.x(), window.y()
            w = window.width()
            h = window.height()
            if direction == "top":
                start_x, start_y = target_x, target_y - h
            elif direction == "right":
                start_x, start_y = target_x + w, target_y
            elif direction == "bottom":
                start_x, start_y = target_x, target_y + h
            elif direction == "left":
                start_x, start_y = target_x - w, target_y
            elif direction == "top_left":
                start_x, start_y = target_x - w, target_y - h
            elif direction == "top_right":
                start_x, start_y = target_x + w, target_y - h
            elif direction == "bottom_left":
                start_x, start_y = target_x - w, target_y + h
            elif direction == "bottom_right":
                start_x, start_y = target_x + w, target_y + h
            else:
                window.show()
                return
            window.setGeometry(start_x, start_y, w, h)
            window.setWindowOpacity(getattr(window, 'target_opacity', 1.0))
            if not window.isVisible():
                window.show()

        if start_x == target_x and start_y == target_y:
            return

        anim = QPropertyAnimation(window, b"pos")
        anim.setDuration(int(duration * 1.4))
        anim.setStartValue(QPoint(start_x, start_y))
        anim.setEndValue(QPoint(target_x, target_y))
        anim.setEasingCurve(QEasingCurve.OutElastic)
        anim.start()
        window._elastic_anim = anim
        print(f"  [弹性入场] ({start_x},{start_y}) -> ({target_x},{target_y}), 时长={int(duration*1.4)}ms")

    def _animate_elastic_out(self, window, direction, duration, easing, on_complete):
        """弹性出场动画（完全复刻 窗口载入动画.py 的 animate_elastic_close）"""
        if not window:
            if on_complete:
                on_complete()
            return
        # ===== 新增：检查并保留 shell 模式的几何信息 =====
        self._save_geometry_for_shell_mode(window)
        print(f"  [弹性出场] 方向: {direction}, 时长: {duration}ms")

        # ===== 关键修复：读用户设置的目标透明度作为起点 =====
        _target_op = getattr(window, 'target_opacity', 1.0)

        current_x, current_y = window.x(), window.y()
        w, h = window.width(), window.height()

        # 计算终点位置（向反方向弹出去）
        if direction == "top":
            end_x, end_y = current_x, current_y - h
        elif direction == "right":
            end_x, end_y = current_x + w, current_y
        elif direction == "bottom":
            end_x, end_y = current_x, current_y + h
        elif direction == "left":
            end_x, end_y = current_x - w, current_y
        elif direction == "top_left":
            end_x, end_y = current_x - w, current_y - h
        elif direction == "top_right":
            end_x, end_y = current_x + w, current_y - h
        elif direction == "bottom_left":
            end_x, end_y = current_x - w, current_y + h
        elif direction == "bottom_right":
            end_x, end_y = current_x + w, current_y + h
        else:
            # 未知方向，直接关闭
            if on_complete:
                on_complete()
            return

        total_duration = int(duration * 1.4)
        # 60fps 下，5帧 ≈ 83ms，取整为80ms
        fade_duration = 80  # 最后5帧渐隐
        fade_start_delay = total_duration - fade_duration  # 在最后5帧开始渐隐

        print(
            f"  [弹性出场] total_duration={total_duration}ms, fade_duration={fade_duration}ms, fade_start_delay={fade_start_delay}ms")

        # ===== 并行动画组：位置 + 透明度 =====
        parallel_group = QParallelAnimationGroup()

        # 位置动画：弹性飞出
        pos_anim = QPropertyAnimation(window, b"pos")
        pos_anim.setDuration(total_duration)
        pos_anim.setStartValue(QPoint(current_x, current_y))
        pos_anim.setEndValue(QPoint(end_x, end_y))
        pos_anim.setEasingCurve(QEasingCurve.InElastic)
        parallel_group.addAnimation(pos_anim)

        # 透明度动画：在最后5帧渐隐（从用户目标透明度到 0）
        opacity_anim = QPropertyAnimation(window, b"windowOpacity")
        opacity_anim.setDuration(fade_duration)
        opacity_anim.setStartValue(_target_op)
        opacity_anim.setEndValue(0.0)
        opacity_anim.setEasingCurve(QEasingCurve.InOutQuad)

        # 保存引用
        window._elastic_parallel_anim = parallel_group

        # 启动并行动画组
        parallel_group.start()

        # 在最后5帧时启动透明度动画
        def start_opacity():
            if not window:
                return
            # 确保透明度从用户设置的目标值开始
            window.setWindowOpacity(_target_op)
            opacity_anim.start()

        QTimer.singleShot(fade_start_delay, start_opacity)

        # 当并行动画组完成时，如果透明度动画也完成了，则关闭窗口
        def on_parallel_finished():
            if opacity_anim.state() != QPropertyAnimation.Running:
                print(f"  [弹性出场] 并行动画组完成，执行回调")
                if on_complete:
                    on_complete()
                else:
                    window.close()

        parallel_group.finished.connect(on_parallel_finished)

        # 如果透明度动画先完成，直接关闭
        def on_opacity_finished():
            if parallel_group.state() != QPropertyAnimation.Running:
                print(f"  [弹性出场] 透明度动画完成，执行回调")
                if on_complete:
                    on_complete()
                else:
                    window.close()

        opacity_anim.finished.connect(on_opacity_finished)

    def _animate_expand_in(self, window, anchor, duration, easing, target_rect):
        """展开入场动画"""
        if not window:
            return

        # ===== 首帧已由 apply_enter_initial_state 预应用时：
        #       当前几何就是收缩首帧，目标矩形用 _enter_target_geometry =====
        if getattr(window, '_enter_initial_state_applied', False):
            start_rect = window.geometry()
            if hasattr(window, '_enter_target_geometry'):
                target_rect = window._enter_target_geometry
            elif target_rect is None:
                target_rect = window.geometry()
            if not window.isVisible():
                window.show()
        else:
            # ===== 旧路径（兼容） =====
            if target_rect is None:
                target_rect = window.geometry()
            x, y, w, h = target_rect.x(), target_rect.y(), target_rect.width(), target_rect.height()
            if anchor == "up":
                start_rect = QRect(x + w // 2, y + h, 0, 0)
            elif anchor == "down":
                start_rect = QRect(x + w // 2, y, 0, 0)
            elif anchor == "left":
                start_rect = QRect(x + w, y, 0, h)
            elif anchor == "right":
                start_rect = QRect(x, y, 0, h)
            elif anchor == "topleft":
                start_rect = QRect(x, y, 0, 0)
            elif anchor == "topright":
                start_rect = QRect(x + w, y, 0, 0)
            elif anchor == "bottomleft":
                start_rect = QRect(x, y + h, 0, 0)
            elif anchor == "bottomright":
                start_rect = QRect(x + w, y + h, 0, 0)
            else:
                start_rect = QRect(x + w // 2, y + h // 2, 0, 0)
            window.setGeometry(start_rect)
            if not window.isVisible():
                window.show()

        # 隐藏子控件，展开完成后显示
        for child in window.findChildren(
                (QLabel, QPushButton, QRadioButton, QCheckBox, QProgressBar, QGroupBox, QTabWidget, QFrame)):
            try:
                child.setVisible(False)
            except Exception:
                pass

        # 移除大小限制（确保展开动画可以改变大小）
        window.setMinimumSize(0, 0)
        window.setMaximumSize(16777215, 16777215)

        anim = QPropertyAnimation(window, b"geometry")
        anim.setDuration(duration)
        anim.setStartValue(start_rect)
        anim.setEndValue(target_rect)
        anim.setEasingCurve(easing)
        anim.start()
        window._expand_anim = anim

        # 展开完成后显示子控件
        def on_expand_finished():
            try:
                if not window:
                    return
                window.setFixedSize(target_rect.width(), target_rect.height())
                for child in window.findChildren((QLabel, QPushButton, QLineEdit, QRadioButton, QCheckBox, QProgressBar,
                                                  QGroupBox, QTabWidget, QFrame)):
                    try:
                        child.setVisible(True)
                    except:
                        pass
                window._animating = False
            except:
                pass

        QTimer.singleShot(duration + 50, on_expand_finished)

    def _animate_expand_out(self, window, anchor, duration, easing, on_complete):
        """展开出场动画（收缩）"""
        if not window:
            if on_complete:
                on_complete()
            return
        # ===== 新增：检查并保留 shell 模式的几何信息 =====
        self._save_geometry_for_shell_mode(window)
        # 隐藏子控件
        for child in window.findChildren(
                (QLabel, QPushButton, QRadioButton, QCheckBox, QProgressBar, QGroupBox, QTabWidget, QFrame)):
            try:
                child.setVisible(False)
            except:
                pass

        current_rect = window.geometry()
        x, y, w, h = current_rect.x(), current_rect.y(), current_rect.width(), current_rect.height()

        # 计算结束矩形（收缩到起始点）
        if anchor == "up":
            end_rect = QRect(x + w // 2, y + h, 0, 0)
        elif anchor == "down":
            end_rect = QRect(x + w // 2, y, 0, 0)
        elif anchor == "left":
            end_rect = QRect(x + w, y, 0, h)
        elif anchor == "right":
            end_rect = QRect(x, y, 0, h)
        elif anchor == "topleft":
            end_rect = QRect(x, y, 0, 0)
        elif anchor == "topright":
            end_rect = QRect(x + w, y, 0, 0)
        elif anchor == "bottomleft":
            end_rect = QRect(x, y + h, 0, 0)
        elif anchor == "bottomright":
            end_rect = QRect(x + w, y + h, 0, 0)
        else:
            end_rect = QRect(x + w // 2, y + h // 2, 0, 0)

        window.setMinimumSize(0, 0)
        window.setMaximumSize(16777215, 16777215)

        anim = QPropertyAnimation(window, b"geometry")
        anim.setDuration(duration)
        anim.setStartValue(current_rect)
        anim.setEndValue(end_rect)
        anim.setEasingCurve(QEasingCurve.InCubic)

        if on_complete:
            anim.finished.connect(on_complete)
        else:
            anim.finished.connect(window.close)
        anim.start()
        window._expand_out_anim = anim

    def _animate_flash_in(self, window, duration, easing):
        """闪烁入场动画：透明度快速闪烁 3 次（暗→亮 交替）后稳定显示"""
        if not window:
            return

        # ===== 关键修复：围绕用户设置的目标透明度做闪烁 =====
        _target_op = getattr(window, 'target_opacity', 1.0)

        # 从头开始：透明 → 显示 → 闪烁
        try:
            window.setWindowOpacity(0.0)
            window.show()
            window.raise_()
        except Exception:
            pass

        # 闪烁次数（完整亮起次数）
        flash_count = 3
        # 总步数：亮 + 暗 + 亮 + 暗 + ... + 亮（最后停在亮）
        step_count = flash_count * 2 - 1
        try:
            dur = max(60, int(duration))
        except (ValueError, TypeError):
            dur = 500
        step_duration = max(30, int(dur / step_count))

        group = QSequentialAnimationGroup()

        for i in range(step_count):
            # 偶数步：0 -> target（亮）；奇数步：target -> 0（暗）
            if i % 2 == 0:
                start_op, end_op = 0.0, _target_op
            else:
                start_op, end_op = _target_op, 0.0

            anim = QPropertyAnimation(window, b"windowOpacity")
            anim.setDuration(step_duration)
            anim.setStartValue(start_op)
            anim.setEndValue(end_op)
            anim.setEasingCurve(QEasingCurve.Linear)
            group.addAnimation(anim)

        # 保险起见：动画结束后强制不透明度为目标透明度
        import weakref
        window_ref = weakref.ref(window)

        def _ensure_visible():
            w = window_ref()
            if w is None:
                return
            try:
                w.setWindowOpacity(_target_op)
            except Exception:
                pass

        group.finished.connect(_ensure_visible)
        group.start()
        window._flash_anim = group
        if not hasattr(window, '_animations'):
            window._animations = []
        window._animations.append(group)

    def _animate_flash_out(self, window, duration, easing, on_complete):
        """闪烁出场动画：透明度快速闪烁 3 次（亮→暗 交替）后停在透明并关闭"""
        if not window:
            if on_complete:
                on_complete()
            return

        # 保存脱壳几何信息（与其它出场动画保持一致）
        self._save_geometry_for_shell_mode(window)

        # ===== 关键修复：围绕用户设置的目标透明度做闪烁 =====
        _target_op = getattr(window, 'target_opacity', 1.0)

        # 闪烁次数
        flash_count = 3
        # 总步数：暗 + 亮 + 暗 + 亮 + ... + 暗（最后停在暗）
        step_count = flash_count * 2 - 1
        try:
            dur = max(60, int(duration))
        except (ValueError, TypeError):
            dur = 500
        step_duration = max(30, int(dur / step_count))

        group = QSequentialAnimationGroup()

        for i in range(step_count):
            # 偶数步：target -> 0（暗）；奇数步：0 -> target（亮）
            if i % 2 == 0:
                start_op, end_op = _target_op, 0.0
            else:
                start_op, end_op = 0.0, _target_op

            anim = QPropertyAnimation(window, b"windowOpacity")
            anim.setDuration(step_duration)
            anim.setStartValue(start_op)
            anim.setEndValue(end_op)
            anim.setEasingCurve(QEasingCurve.Linear)
            group.addAnimation(anim)

        if on_complete:
            group.finished.connect(on_complete)
        else:
            group.finished.connect(window.close)
        group.start()
        window._flash_anim = group

    def _disable_windows_animation(self, window):
        """禁用指定窗口的 Windows 系统级过渡动画（弹窗出现/消失动画）

        对应 DWM 的 DWMWA_TRANSITIONS_FORCEDISABLED 属性
        只影响单个窗口，不影响其它窗口
        """
        if sys.platform != 'win32':
            return
        if not window:
            return
        try:
            import ctypes
            from ctypes import wintypes
            dwmapi = ctypes.windll.dwmapi

            # 拿到窗口的 HWND
            hwnd = int(window.winId())

            # DWMWA_TRANSITIONS_FORCEDISABLED = 3
            DWMWA_TRANSITIONS_FORCEDISABLED = 3
            BOOL = ctypes.c_int
            value = BOOL(1)  # 1 = 禁用系统过渡动画

            dwmapi.DwmSetWindowAttribute(
                wintypes.HWND(hwnd),
                DWMWA_TRANSITIONS_FORCEDISABLED,
                ctypes.byref(value),
                ctypes.sizeof(value)
            )
        except Exception as e:
            print(f"  [硬闪] 禁用 Windows 系统动画失败: {e}")
    def _animate_hard_flash_in(self, window, duration, easing):
        """硬闪入：整个窗口连续彻底隐藏/出现（hide/show 切换），不做透明度渐变

        效果：hide -> show -> hide -> show -> hide -> show，最后停在 show
        严格按 duration 走，step_ms 不再有 40ms 下限（短 duration 也能精确）
        同时使用用户设置的目标透明度
        """
        if not window:
            return

        # ===== 1) 记录窗口的目标透明度 =====
        try:
            original_opacity = getattr(window, 'target_opacity', None)
            if original_opacity is None:
                original_opacity = window.windowOpacity()
            if original_opacity <= 0.0:
                original_opacity = 1.0
        except Exception:
            original_opacity = 1.0

        # ===== 2) 在闪烁期间禁止 showEvent 重播入场动画 =====
        try:
            window._hard_flash_active = True
        except Exception:
            pass

        # ===== 3) 闪烁参数：3 次隐藏 → 3 次出现，最后停在出现 =====
        flash_count = 3
        try:
            dur = int(duration) if duration else 500
        except (ValueError, TypeError):
            dur = 500
        # 严格按 duration 分配：总步数 = flash_count * 2
        total_steps = flash_count * 2
        # 不再夹 40ms 下限，改成至少 1ms，保证 duration 精确
        step_ms = max(1, int(dur / total_steps))

        import weakref
        from PyQt5.QtCore import QTimer as _QTimer
        window_ref = weakref.ref(window)

        # 状态机：0=隐藏, 1=显示, 交替进行
        state = {'step': 0, 'total': total_steps}

        def _tick():
            w = window_ref()
            if w is None:
                return

            # 窗口正在关闭时停止闪烁
            try:
                if getattr(w, '_is_closing', False):
                    try:
                        w.setWindowOpacity(original_opacity)
                        w.show()
                    except Exception:
                        pass
                    try:
                        w._hard_flash_active = False
                    except Exception:
                        pass
                    return
            except Exception:
                pass

            step = state['step']
            # 偶数步：隐藏；奇数步：显示
            try:
                if step % 2 == 0:
                    w.setWindowOpacity(original_opacity)
                    w.hide()
                else:
                    w.setWindowOpacity(original_opacity)
                    w.show()
                    w.raise_()
                    w.activateWindow()
            except Exception:
                pass

            state['step'] += 1
            if state['step'] < state['total']:
                _QTimer.singleShot(step_ms, _tick)
            else:
                # ===== 4) 闪烁结束：确保最终是可见状态 + 恢复透明度 =====
                w2 = window_ref()
                if w2 is not None:
                    try:
                        w2.setWindowOpacity(original_opacity)
                        if not w2.isVisible():
                            w2.show()
                        w2.raise_()
                        w2.activateWindow()
                    except Exception:
                        pass
                    # 解除硬闪标志
                    try:
                        w2._hard_flash_active = False
                    except Exception:
                        pass

        # ===== 5) 启动闪烁：先立刻隐藏一次，再按节奏切换 =====
        try:
            window.setWindowOpacity(original_opacity)
            window.hide()
        except Exception:
            pass
        _QTimer.singleShot(step_ms, _tick)

    def _animate_hard_flash_out(self, window, duration, easing, on_complete):
        """硬闪出：整个窗口连续彻底隐藏/出现（hide/show 切换），最后停在隐藏并关闭

        严格按 duration 走，step_ms 不再有 40ms 下限
        同时使用用户设置的目标透明度
        """
        if not window:
            if on_complete:
                on_complete()
            return

        # 保存脱壳几何信息
        self._save_geometry_for_shell_mode(window)

        # ===== 1) 记录窗口的目标透明度 =====
        try:
            original_opacity = getattr(window, 'target_opacity', None)
            if original_opacity is None:
                original_opacity = window.windowOpacity()
            if original_opacity <= 0.0:
                original_opacity = 1.0
        except Exception:
            original_opacity = 1.0

        # ===== 2) 在闪烁期间禁止 showEvent 重播入场动画 =====
        try:
            window._hard_flash_active = True
        except Exception:
            pass

        # ===== 3) 闪烁参数：3 次显示 → 3 次隐藏，最后停在隐藏 =====
        flash_count = 3
        try:
            dur = int(duration) if duration else 500
        except (ValueError, TypeError):
            dur = 500
        total_steps = flash_count * 2
        step_ms = max(1, int(dur / total_steps))

        import weakref
        from PyQt5.QtCore import QTimer as _QTimer
        window_ref = weakref.ref(window)

        # 状态机：0=显示, 1=隐藏, 交替进行，最后一步是隐藏
        state = {'step': 0, 'total': total_steps}

        def _finish():
            w = window_ref()
            if w is not None:
                try:
                    w._hard_flash_active = False
                except Exception:
                    pass
            if on_complete:
                on_complete()
            else:
                if w is not None:
                    try:
                        w.close()
                    except Exception:
                        pass

        def _tick():
            w = window_ref()
            if w is None:
                _finish()
                return

            step = state['step']
            # 偶数步：显示；奇数步：隐藏
            try:
                if step % 2 == 0:
                    w.setWindowOpacity(original_opacity)
                    w.show()
                    w.raise_()
                else:
                    w.setWindowOpacity(original_opacity)
                    w.hide()
            except Exception:
                pass

            state['step'] += 1
            if state['step'] < state['total']:
                _QTimer.singleShot(step_ms, _tick)
            else:
                # ===== 4) 闪烁结束：确保最终是隐藏状态，然后关闭 =====
                w2 = window_ref()
                if w2 is not None:
                    try:
                        w2.setWindowOpacity(original_opacity)
                        w2.hide()
                    except Exception:
                        pass
                _finish()

        # ===== 5) 启动闪烁 =====
        try:
            window.setWindowOpacity(original_opacity)
        except Exception:
            pass
        _QTimer.singleShot(step_ms, _tick)

    def _save_geometry_for_shell_mode(self, window):
        """
        检查窗口是否属于"销毁即脱壳"模式，如果是则保存几何信息到缓存
        """
        if not window:
            return
        try:
            # 获取窗口的类名
            class_name = None
            if hasattr(window, '_class_name'):
                class_name = window._class_name
            elif hasattr(window, 'window_class'):
                class_name = window.window_class
            elif hasattr(window, '_video_class'):
                class_name = window._video_class

            # 如果类名为空，不保存（因为后续无法通过类名引用）
            if not class_name:
                return

            # 获取 player 引用
            player = self.player
            if not player:
                return

            # ===== 直接从窗口属性读取销毁模式 =====
            destroy_mode = None
            if hasattr(window, '_class_destroy_mode'):
                destroy_mode = window._class_destroy_mode

            # 如果窗口没有直接存储销毁模式，尝试从窗口的 cze 数据中获取
            if destroy_mode is None and hasattr(window, 'cze'):
                destroy_mode = window.cze.get('window_class_destroy_mode', 'destroy')

            # 如果仍然找不到，默认为 destroy
            if destroy_mode is None:
                destroy_mode = 'destroy'

            # ===== 关键修复：只有 "销毁即脱壳" 模式才保存几何信息 =====
            # 并且保存的是当前窗口的几何信息（每次关闭时更新）
            if destroy_mode == 'shell':
                # 获取当前窗口的几何信息
                x = window.x() if hasattr(window, 'x') else 0
                y = window.y() if hasattr(window, 'y') else 0
                w = window.width() if hasattr(window, 'width') else 0
                h = window.height() if hasattr(window, 'height') else 0

                # 更新缓存（每次关闭时用最新位置覆盖）
                player._class_geometry_cache[class_name] = {
                    'x': x,
                    'y': y,
                    'width': w,
                    'height': h
                }
                print(f"  [脱壳] 已更新类 '{class_name}' 的几何信息: ({x}, {y}) {w}x{h}")
        except Exception as e:
            print(f"  [脱壳] 保存几何信息失败: {e}")

    def get_animation_display_name(self, anim_type):
        """获取动画显示名称"""
        return self.ANIM_TYPES.get(anim_type, anim_type)


class ImagePopup(QWidget):
    """图片弹窗窗口 (PyQt5版本) - 支持GIF动画"""

    def __init__(self, parent, cze, title, window_life_ms, window_class, window_group, position=None,
                 transition_config=None):
        # 读取控制钮详情和透明度
        window_control_detail = cze.get('window_control_detail', {})
        # ===== 窗口置顶配置（默认置顶，保持旧工程兼容） =====
        self.target_topmost = bool(window_control_detail.get("topmost", True))
        window_opacity_str = cze.get('window_opacity', '100')
        show_in_taskbar = cze.get('show_in_taskbar', True)  # 默认 True
        resizable = cze.get('resizable', False)  # 默认 False（不可调窗口）
        custom_size_enabled = cze.get('custom_size_enabled', False)
        custom_width = cze.get('custom_width', 0)
        custom_height = cze.get('custom_height', 0)
        try:
            window_opacity = float(window_opacity_str) / 100.0
            window_opacity = max(0.0, min(1.0, window_opacity))
        except:
            window_opacity = 1.0

        # ===== 关键修复：保存用户设置的目标透明度，供动画/显示复用 =====
        self.target_opacity = window_opacity

        self.transition_config = transition_config  # 保存过渡配置
        self._anim_playing = False
        self._is_closing = False

        # ===== 读取镂空配置（在构建窗口之前） =====
        self.hollow_enabled = cze.get('hollow_enabled', False)
        self.hollow_mode = cze.get('hollow_mode', 'alpha')  # 'alpha' 或 'chroma'
        self.hollow_color = cze.get('hollow_color', '#00FF00')
        self.window_background = cze.get('window_control_detail', {}).get('window_background', True)
        self.window_material = cze.get('window_control_detail', {}).get('window_material', False)
        self._ck_applied = False
        self._ac_applied = False

        # ===== GIF动画相关变量 =====
        self.movie = None
        self.movie_label = None
        self.is_gif = False
        self.gif_loaded = False

        # ===== 读取窗口样式（要在构建窗口标志之前）=====
        _style_key = window_control_detail.get('window_style', 'normal_fixed')
        if _style_key not in ('normal_fixed', 'tool_fixed', 'borderless'):
            _style_key = 'normal_fixed'
        self._window_style_key = _style_key

        # ===== 构建窗口标志（window_style 决定边框，hollow_enabled 只决定透明属性） =====
        flags = Qt.Window

        # 边框 / 工具窗标志：只看 window_style，与 hollow_enabled 无关
        if _style_key == 'borderless':
            flags |= Qt.FramelessWindowHint
            print(f"  [窗口样式] 图片框应用无边框样式: {_style_key} (Qt.FramelessWindowHint)")
        elif _style_key == 'tool_fixed':
            flags |= Qt.Tool
            print(f"  [窗口样式] 图片框应用工具窗样式: {_style_key} (Qt.Tool)")
        else:
            print(f"  [窗口样式] 图片框应用普通边框样式: {_style_key}")

        # 置顶
        if self.target_topmost:
            flags |= Qt.WindowStaysOnTopHint

        # 不显示任务栏时加 Tool
        if not show_in_taskbar:
            flags |= Qt.Tool

        print(f"  [窗口置顶] ImagePopup(hollow={self.hollow_enabled}) topmost={self.target_topmost}, style={_style_key}")
        super().__init__(None, flags)

        # ===== 镂空属性 =====
        # 关键：WA_TranslucentBackground 只在"无边框顶层窗口"上生效，
        # 带系统标题栏的窗口（normal_fixed / tool_fixed）用它会显示成黑底。
        # 带边框时改用色键透明（同 RegularPopup / 信息框原理）：
        #   paintEvent 填色键色 (1,2,3) + showEvent 调 SetLayeredWindowAttributes
        _is_borderless_win = (_style_key == 'borderless')
        self._use_colorkey_hollow = bool(self.hollow_enabled and not _is_borderless_win)
        if self.hollow_enabled and _is_borderless_win:
            self.setAttribute(Qt.WA_TranslucentBackground, True)
            self.setAttribute(Qt.WA_NoSystemBackground, True)
            self.setStyleSheet("background-color: transparent;")
            print(f"  [镂空] 无边框窗口：启用 WA_TranslucentBackground (模式: {self.hollow_mode})")
        elif self.hollow_enabled:
            # 镂空 + 带边框：色键透明（paintEvent 画色键色，showEvent 应用 SetLayeredWindowAttributes）
            self.setStyleSheet("background-color: transparent;")
            print(f"  [镂空] 带边框窗口：走色键透明路径 (模式: {self.hollow_mode})")
        else:
            if getattr(self, 'window_background', True):
                self.setStyleSheet("background-color: white;")
            else:
                print(f"  [背景调试] ImagePopup 触发无背景模式 (色键透明)")

        # ===== 按钮标志 =====
        # 说明：无边框窗口和工具窗都忽略按钮配参
        if _style_key in ('borderless', 'tool_fixed'):
            self.setWindowFlag(Qt.WindowCloseButtonHint, False)
            self.setWindowFlag(Qt.WindowMaximizeButtonHint, False)
            self.setWindowFlag(Qt.WindowMinimizeButtonHint, False)
            print(f"  [窗口样式] 图片框忽略按钮配参（style={_style_key}）")
        else:
            self.setWindowFlag(Qt.WindowCloseButtonHint, window_control_detail.get('close', True))
            self.setWindowFlag(Qt.WindowMaximizeButtonHint, window_control_detail.get('maximize', False))
            self.setWindowFlag(Qt.WindowMinimizeButtonHint, window_control_detail.get('minimize', False))

        if not show_in_taskbar:
            self.setWindowFlag(Qt.Tool, True)

        self.setWindowFlag(Qt.MSWindowsFixedSizeDialogHint, not resizable)

        # 保存父引用但不作为父窗口
        self.player = parent
        self.cze = cze
        self.title_text = title
        self.window_life_ms = window_life_ms
        self.window_class = window_class
        self.window_group = window_group
        # position 是从外部计算好的，直接使用
        self.position = position
        self.player = parent

        self.hollow_animation = cze.get('hollow_animation', False)
        self.hollow_unload_animation = cze.get('hollow_unload_animation', False)
        self.normal_animation = cze.get('normal_animation', False)
        self.image_path = cze.get('image_path', '')
        # 新的尺寸配置：使用 custom_size_enabled 替代 size_option
        self.custom_size_enabled = cze.get('custom_size_enabled', False)
        self.custom_width = cze.get('custom_width', 400)
        self.custom_height = cze.get('custom_height', 300)

        self._has_animation = False
        self.pixmap = None
        self.target_x = 0
        self.target_y = 0
        self.target_width = 0
        self.target_height = 0
        self.drag_position = None

        # 应用透明度
        self.setWindowOpacity(window_opacity)

        # 先设置UI，再加载图片
        self.setup_ui()
        self.load_image()

    def setup_ui(self):
        """设置UI - 使用QLabel显示图片或GIF"""
        _style_key_ui = getattr(self, '_window_style_key', 'normal_fixed')
        _is_borderless_ui = (_style_key_ui == 'borderless')
        if self.hollow_enabled and _is_borderless_ui:
            # 镂空 + 无边框：真透明（WA_TranslucentBackground 生效）
            self.setAttribute(Qt.WA_TranslucentBackground, True)
            self.setAttribute(Qt.WA_NoSystemBackground, True)
            self.setStyleSheet("background-color: transparent;")
            self.setAutoFillBackground(False)
            self.setWindowTitle("")
        elif self.hollow_enabled:
            # 镂空 + 带边框：色键透明（WA_TranslucentBackground 不生效，走色键）
            self.setStyleSheet("background-color: transparent;")
            self.setAutoFillBackground(False)
            # ===== 关键修复：镂空+带边框模式下，必须设置标题，否则会显示成 python =====
            _title = (self.title_text or '').strip() or 'xxdz Itoc'
            self.setWindowTitle(_title)
        else:
            if not self.window_background:
                print(f"[背景调试] ImagePopup 触发无背景模式 (色键透明)")
                self._ck_applied = False
            else:
                if getattr(self, 'window_material', False):
                    self.setAttribute(Qt.WA_TranslucentBackground, True)
                    self.setAttribute(Qt.WA_NoSystemBackground, True)
                    self.setStyleSheet("background-color: transparent;")
                else:
                    self.setStyleSheet("background-color: white;")
            # ===== 空标题兜底：避免任务栏/标题栏回退成 python =====
            _title = (self.title_text or '').strip() or 'xxdz Itoc'
            self.setWindowTitle(_title)

        # 创建QLabel用于显示图片/GIF
        self.movie_label = QLabel(self)
        self.movie_label.setAlignment(Qt.AlignCenter)
        if self.hollow_enabled or not self.window_background:
            self.movie_label.setStyleSheet("background-color: transparent;")
        self.movie_label.setScaledContents(False)
        self.movie_label.show()

        # 清空布局
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.movie_label)
        self.setLayout(layout)

    def load_image(self):
        """加载图片 - 支持GIF动画"""
        actual_path = self.find_image_file(self.image_path)

        if not actual_path:
            print(f"图片文件未找到: {self.image_path}")
            self.close()
            return

        # ===== 检查是否为GIF文件 =====
        is_gif = actual_path.lower().endswith('.gif')

        if is_gif:
            # ===== 加载GIF动画 =====
            try:
                print(f"  [GIF] 正在加载GIF: {actual_path}")
                self.movie = QMovie(actual_path)
                self.is_gif = True
                self.gif_loaded = True

                if not self.movie.isValid():
                    print(f"  [GIF] 错误: 无效的GIF文件")
                    self.close()
                    return

                # 获取GIF尺寸 - 需要等待第一帧加载完成
                # 先尝试获取尺寸，如果为0则等待一帧
                frame_rect = self.movie.frameRect()
                orig_width = frame_rect.width()
                orig_height = frame_rect.height()

                # 如果尺寸为0，强制加载第一帧后再获取
                if orig_width == 0 or orig_height == 0:
                    print(f"  [GIF] 初始尺寸为0，尝试加载第一帧...")
                    # 跳转到第一帧并等待加载
                    self.movie.jumpToFrame(0)
                    # 强制处理事件，确保帧加载完成
                    QApplication.processEvents()
                    # 重新获取尺寸
                    frame_rect = self.movie.frameRect()
                    orig_width = frame_rect.width()
                    orig_height = frame_rect.height()
                    print(f"  [GIF] 加载第一帧后尺寸: {orig_width}x{orig_height}")

                # 如果还是0，尝试使用 currentPixmap 获取尺寸
                if orig_width == 0 or orig_height == 0:
                    pixmap = self.movie.currentPixmap()
                    if not pixmap.isNull():
                        orig_width = pixmap.width()
                        orig_height = pixmap.height()
                        print(f"  [GIF] 从 currentPixmap 获取尺寸: {orig_width}x{orig_height}")

                # ===== 根据配置计算目标尺寸 =====
                custom_size_enabled = self.cze.get('custom_size_enabled', False)
                custom_width = self.cze.get('custom_width', 0)
                custom_height = self.cze.get('custom_height', 0)
                scale_percent = self.cze.get('scale_percent', 100)

                if custom_size_enabled and custom_width > 0 and custom_height > 0:
                    target_width = custom_width
                    target_height = custom_height
                    print(f"  [GIF尺寸] 使用自定义尺寸: {target_width}x{target_height}")
                elif custom_size_enabled and scale_percent != 100:
                    target_width = int(orig_width * scale_percent / 100)
                    target_height = int(orig_height * scale_percent / 100)
                    print(f"  [GIF尺寸] 使用缩放百分比 {scale_percent}%: {target_width}x{target_height}")
                else:
                    target_width = orig_width
                    target_height = orig_height
                    print(f"  [GIF尺寸] 使用原始尺寸: {target_width}x{target_height}")

                # 限制最大尺寸
                max_width = 1920
                max_height = 1080
                if target_width > max_width or target_height > max_height:
                    ratio = min(max_width / target_width, max_height / target_height)
                    target_width = int(target_width * ratio)
                    target_height = int(target_height * ratio)
                    print(f"  [GIF尺寸] 限制最大尺寸后: {target_width}x{target_height}")

                # ===== 缩放GIF（使用 scaled 方法） =====
                if target_width != orig_width or target_height != orig_height:
                    scale_ok = self._scale_gif(self.movie, target_width, target_height)
                    if not scale_ok:
                        print(f"  [GIF] 缩放失败，使用原始尺寸")
                        target_width = orig_width
                        target_height = orig_height

                # ===== 应用镂空效果（如果启用） =====
                if self.hollow_enabled:
                    self._apply_hollow_to_gif()

                # 设置到QLabel
                self.movie_label.setMovie(self.movie)
                self.movie.start()

                # ===== 设置窗口大小为GIF尺寸 =====
                self.target_width = target_width
                self.target_height = target_height

                # 设置QLabel大小
                self.movie_label.setFixedSize(target_width, target_height)

                # 设置窗口大小（加上边距）
                margin = 0
                self.setFixedSize(target_width + margin * 2, target_height + margin * 2)

                self.display_image()
                print(f"  [GIF] GIF加载成功: {actual_path} (尺寸: {target_width}x{target_height})")

            except Exception as e:
                print(f"  [GIF] 加载GIF失败: {e}")
                import traceback
                traceback.print_exc()
                self.close()
                return
        else:
            # ===== 加载静态图片 =====
            try:
                pixmap = None
                # 优先从 player 缓存读取，避免主线程重复解码卡顿
                if hasattr(self.player, 'image_cache') and actual_path in self.player.image_cache:
                    _cached = self.player.image_cache[actual_path]
                    if _cached and not _cached.isNull():
                        pixmap = QPixmap(_cached)
                        print(f"  [调试] 从缓存秒读图片: {actual_path}, 尺寸: {pixmap.width()}x{pixmap.height()}")

                if pixmap is None or pixmap.isNull():
                    image = QImage()
                    if not image.load(actual_path):
                        print(f"QImage无法加载图片: {actual_path}")
                        self.close()
                        return
                    pixmap = QPixmap.fromImage(image)
                    if pixmap.isNull():
                        print(f"无法加载图片: {actual_path}")
                        self.close()
                        return
                    print(f"  [调试] QImage加载成功: {actual_path}, 尺寸: {image.width()}x{image.height()}")

                orig_width = pixmap.width()
                orig_height = pixmap.height()

                # ===== 读取尺寸配置 =====
                custom_size_enabled = self.cze.get('custom_size_enabled', False)
                custom_width = self.cze.get('custom_width', 0)
                custom_height = self.cze.get('custom_height', 0)
                scale_percent = self.cze.get('scale_percent', 100)

                if custom_size_enabled and custom_width > 0 and custom_height > 0:
                    target_width = custom_width
                    target_height = custom_height
                    print(f"  [图片尺寸] 使用自定义尺寸: {target_width}x{target_height}")
                elif custom_size_enabled and scale_percent != 100:
                    target_width = int(orig_width * scale_percent / 100)
                    target_height = int(orig_height * scale_percent / 100)
                    print(f"  [图片尺寸] 使用缩放百分比 {scale_percent}%: {target_width}x{target_height}")
                else:
                    target_width = orig_width
                    target_height = orig_height
                    print(f"  [图片尺寸] 使用原始尺寸: {target_width}x{target_height}")

                # 限制最大尺寸
                max_width = 1920
                max_height = 1080
                if target_width > max_width or target_height > max_height:
                    ratio = min(max_width / target_width, max_height / target_height)
                    target_width = int(target_width * ratio)
                    target_height = int(target_height * ratio)
                    print(f"  [图片尺寸] 限制最大尺寸后: {target_width}x{target_height}")

                # ===== 应用镂空/透明处理 =====
                if self.hollow_enabled:
                    if self.hollow_mode == 'alpha':
                        # 透明通道模式：PNG自带透明通道
                        if target_width != orig_width or target_height != orig_height:
                            pixmap = pixmap.scaled(target_width, target_height, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                        print(f"  [镂空] 透明通道模式: 直接使用PNG透明通道")
                    elif self.hollow_mode == 'chroma':
                        # 色度抠图模式（改用 QImage.bits() 直接操作内存，快几十倍）
                        try:
                            image = pixmap.toImage()
                            color_hex = self.hollow_color.lstrip('#')
                            if len(color_hex) == 6:
                                target_r = int(color_hex[0:2], 16)
                                target_g = int(color_hex[2:4], 16)
                                target_b = int(color_hex[4:6], 16)
                                image = _chroma_key_qimage(image, target_r, target_g, target_b)
                                pixmap = QPixmap.fromImage(image)
                                print(f"  [色度抠图] 已应用色度抠图")
                                if target_width != orig_width or target_height != orig_height:
                                    pixmap = pixmap.scaled(target_width, target_height, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                        except Exception as e:
                            print(f"  [色度抠图] 处理失败: {e}")
                            if target_width != orig_width or target_height != orig_height:
                                pixmap = pixmap.scaled(target_width, target_height, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                else:
                    # 非镂空模式：直接缩放
                    if target_width != orig_width or target_height != orig_height:
                        pixmap = pixmap.scaled(target_width, target_height, Qt.KeepAspectRatio, Qt.SmoothTransformation)

                self.pixmap = pixmap
                self.target_width = pixmap.width()
                self.target_height = pixmap.height()

                # 设置到QLabel
                self.movie_label.setPixmap(pixmap)
                self.movie_label.setFixedSize(self.target_width, self.target_height)

                # 设置窗口大小
                margin = 0
                self.setFixedSize(self.target_width + margin * 2, self.target_height + margin * 2)

                self.display_image()
                print(f"  图片加载成功: {actual_path} (尺寸: {self.target_width}x{self.target_height})")

            except Exception as e:
                print(f"加载图片失败: {e}")
                import traceback
                traceback.print_exc()
                self.close()

    def _scale_gif(self, movie, target_width, target_height):
        """缩放GIF动画 - 使用手动帧播放方式"""
        try:
            from PyQt5.QtCore import QTimer
            from PyQt5.QtGui import QImage, QPixmap

            # 获取原始帧数
            frame_count = movie.frameCount()
            if frame_count <= 0:
                print(f"  [GIF缩放] 帧数为0，无法缩放")
                return None

            print(f"  [GIF缩放] 开始缩放 {frame_count} 帧到 {target_width}x{target_height}")

            # 获取所有帧并缩放
            frames = []
            durations = []

            for i in range(frame_count):
                movie.jumpToFrame(i)
                pixmap = movie.currentPixmap()
                if pixmap.isNull():
                    continue
                # 缩放
                scaled_pixmap = pixmap.scaled(target_width, target_height, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                # 转换为QImage并保存
                image = scaled_pixmap.toImage()
                frames.append(image)
                durations.append(movie.nextFrameDelay())

            if not frames:
                print(f"  [GIF缩放] 没有有效的帧")
                return None

            print(f"  [GIF缩放] 成功获取 {len(frames)} 帧")

            # 存储帧数据用于手动播放
            self._gif_frames = frames
            self._gif_durations = durations
            self._gif_frame_index = 0

            # 停止旧的定时器
            if hasattr(self, '_gif_timer') and self._gif_timer:
                self._gif_timer.stop()
                self._gif_timer = None

            # 创建新的定时器
            self._gif_timer = QTimer(self)
            self._gif_timer.timeout.connect(self._on_gif_frame_timeout)

            # 显示第一帧
            first_frame_pixmap = QPixmap.fromImage(frames[0])
            # 应用镂空效果
            if self.hollow_enabled:
                first_frame_pixmap = self._apply_hollow_to_pixmap(first_frame_pixmap)
            self.movie_label.setPixmap(first_frame_pixmap)
            self.movie_label.setFixedSize(target_width, target_height)

            # 启动定时器（使用第一帧的延迟）
            delay = durations[0] if durations else 100
            self._gif_timer.start(delay)

            # 标记为动画GIF
            self.is_gif = True
            self.gif_loaded = True
            # 保存原始movie引用用于停止
            self.movie = movie

            print(f"  [GIF缩放] 手动播放已启动: {len(frames)}帧, {target_width}x{target_height}")
            return True

        except Exception as e:
            print(f"  [GIF缩放] 失败: {e}")
            import traceback
            traceback.print_exc()
            return None

    def _on_gif_frame_timeout(self):
        """GIF帧切换定时器 - 支持镂空效果"""
        if not hasattr(self, '_gif_frames') or not self._gif_frames:
            if hasattr(self, '_gif_timer') and self._gif_timer:
                self._gif_timer.stop()
            return

        try:
            # 检查窗口是否还存在
            if not self.isVisible():
                if hasattr(self, '_gif_timer') and self._gif_timer:
                    self._gif_timer.stop()
                return

            # 移动到下一帧
            self._gif_frame_index = (self._gif_frame_index + 1) % len(self._gif_frames)

            # 获取当前帧
            frame_image = self._gif_frames[self._gif_frame_index]
            pixmap = QPixmap.fromImage(frame_image)

            # 应用镂空效果（如果启用）
            if self.hollow_enabled:
                pixmap = self._apply_hollow_to_pixmap(pixmap)

            # 显示
            self.movie_label.setPixmap(pixmap)

            # 设置下一帧延迟
            if self._gif_frame_index < len(self._gif_durations):
                delay = self._gif_durations[self._gif_frame_index]
            else:
                delay = 100

            # 如果延迟为0或负数，使用默认值
            if delay <= 0:
                delay = 100

            if self._gif_timer:
                self._gif_timer.start(delay)

        except Exception as e:
            print(f"  [GIF帧切换] 失败: {e}")

    def _apply_hollow_to_gif(self):
        """为GIF应用镂空效果（在帧显示时应用）"""
        # 对于GIF，镂空效果在显示每一帧时应用
        # 我们重写 _on_gif_frame_timeout 中的显示逻辑
        pass

    def _apply_hollow_to_pixmap(self, pixmap):
        """对单个QPixmap应用镂空效果"""
        if not self.hollow_enabled:
            return pixmap

        if self.hollow_mode == 'alpha':
            # 透明通道模式：直接返回（已自带透明通道）
            return pixmap
        elif self.hollow_mode == 'chroma':
            # 色度抠图模式（改用 QImage.bits() 直接操作内存，快几十倍）
            try:
                image = pixmap.toImage()
                color_hex = self.hollow_color.lstrip('#')
                if len(color_hex) == 6:
                    target_r = int(color_hex[0:2], 16)
                    target_g = int(color_hex[2:4], 16)
                    target_b = int(color_hex[4:6], 16)
                    image = _chroma_key_qimage(image, target_r, target_g, target_b)
                    return QPixmap.fromImage(image)
            except Exception as e:
                print(f"  [色度抠图] 处理失败: {e}")
        return pixmap

    def find_image_file(self, image_path):
        """查找图片文件"""
        if os.path.exists(image_path):
            return image_path

        filename = os.path.basename(image_path)
        _app_dir = _get_app_dir()
        possible_paths = [
            os.path.join(_app_dir, "img", filename),
            os.path.join(os.getcwd(), "img", filename),
            os.path.join(_app_dir, filename),
            os.path.join(os.getcwd(), filename),
            filename
        ]

        for path in possible_paths:
            if os.path.exists(path):
                return path

        return None

    def display_image(self):
        """显示图片 - 设置窗口位置"""
        if self.is_gif and self.gif_loaded and self.movie:
            # GIF已经在load_image中设置好了
            pass
        elif not self.pixmap and not self.movie:
            return

        # ===== 计算窗口位置 =====
        # ★ align / link 类型都用实际图片尺寸重算一次，保证"居中/锚点配对"是真正的对齐
        recalculated = False
        if 'window_position' in self.cze:
            pos_info = self.cze['window_position']
            if isinstance(pos_info, dict) and pos_info.get('type') in ('align', 'link'):
                new_pos = self.player.calculate_position(
                    pos_info, actual_size=(self.target_width, self.target_height)
                )
                if new_pos:
                    self.position = new_pos
                    recalculated = True
                    _pos_type_label = '对齐' if pos_info.get('type') == 'align' else '链接'
                    print(f"  [ImagePopup] 使用实际尺寸 ({self.target_width}x{self.target_height}) 重算{_pos_type_label}位置: {new_pos}")

        if self.position:
            if self.position == 'center':
                screen = QApplication.primaryScreen()
                if screen:
                    screen_rect = screen.availableGeometry()
                    self.target_x = (screen_rect.width() - self.target_width) // 2
                    self.target_y = (screen_rect.height() - self.target_height) // 2
            else:
                self.target_x, self.target_y = self.position
                # 是否需要标题栏补偿：只有带边框的窗口才需要（镂空+带边框也要补偿）
                _style_key_local = getattr(self, '_window_style_key', 'normal_fixed')
                _need_titlebar = (_style_key_local != 'borderless')
                if _need_titlebar:
                    style = self.style()
                    if style:
                        title_bar_height = style.pixelMetric(style.PM_TitleBarHeight)
                        if title_bar_height <= 0:
                            title_bar_height = 30
                    else:
                        title_bar_height = 30
                    self.target_y += title_bar_height
                    print(f"  [ImagePopup] 标题栏补偿: +{title_bar_height}px")
                else:
                    print(f"  [ImagePopup] 无边框窗口: 无标题栏补偿")
        else:
            screen = QApplication.primaryScreen()
            if screen:
                screen_rect = screen.availableGeometry()
                self.target_x = (screen_rect.width() - self.target_width) // 2
                self.target_y = (screen_rect.height() - self.target_height) // 2

        screen = QApplication.primaryScreen()
        if screen:
            screen_rect = screen.availableGeometry()
            self.target_x = max(0, min(self.target_x, screen_rect.width() - self.target_width))
            self.target_y = max(0, min(self.target_y, screen_rect.height() - self.target_height))

        print(f"窗口位置: ({self.target_x}, {self.target_y})")
        # ===== 先把窗口放到最终目标位置；入场首帧预应用在下方统一处理 =====
        self.setGeometry(self.target_x, self.target_y, self.target_width, self.target_height)

        # ===== 注册窗口 =====
        if self.window_class:
            self.player.command_executor.register_window_class(self, self.window_class)
            self.player.named_windows[self.window_class] = self
            self._class_destroy_mode = self.cze.get('window_class_destroy_mode', 'destroy')
        if self.window_group:
            self.player.command_executor.register_window_group(self, self.window_group)

        if self not in self.player.current_windows:
            self.player.current_windows.append(self)

        # ===== 动画处理 =====
        if (self.hollow_enabled and self.hollow_animation) or (not self.hollow_enabled and self.normal_animation):
            self._has_animation = True
            self.play_enter_animation()

        if self.hollow_enabled and self.hollow_unload_animation:
            self._has_animation = True

        # 过渡动画：首帧预应用（统一处理）
        _target_rect = QRect(self.target_x, self.target_y, self.target_width, self.target_height)
        self._target_rect = _target_rect
        _anim_mgr = getattr(self.player, 'transition_manager', None)
        if _anim_mgr is not None and self.transition_config:
            _anim_mgr.apply_enter_initial_state(
                self, self.transition_config, _target_rect,
                getattr(self, 'target_opacity', 1.0)
            )

        # ===== 显示窗口 =====
        if self.hollow_enabled:
            self.show()
            self.raise_()
            self.activateWindow()
            print(f"  [ImagePopup] 镂空模式: 直接 show() 完成")
        else:
            QTimer.singleShot(0, self.show)
        print(f"窗口创建完成，将在下一事件循环显示: {self.windowTitle()}")



    def play_enter_animation(self):
        """播放进入动画"""
        self._has_animation = True
        # ===== 关键修复：入场结束时停在用户设置的目标透明度，而不是 1.0 =====
        _target_op = getattr(self, 'target_opacity', 1.0)
        self.setWindowOpacity(0.0)

        anim = QPropertyAnimation(self, b"windowOpacity")
        anim.setDuration(150)
        anim.setStartValue(0.0)
        anim.setEndValue(_target_op)
        anim.setEasingCurve(QEasingCurve.OutQuad)
        anim.start()

        start_width = int(self.target_width * 0.6)
        start_height = int(self.target_height * 0.6)
        center_x = self.target_x + self.target_width // 2
        center_y = self.target_y + self.target_height // 2
        start_x = center_x - start_width // 2
        start_y = center_y - start_height // 2

        self.setGeometry(start_x, start_y, start_width, start_height)
        self.setWindowOpacity(0.0)

        steps = 10
        delay = 15

        def update_scale(step):
            if step > steps or not self.isVisible():
                return
            progress = step / steps
            eased = 1 - (1 - progress) * (1 - progress)
            current_scale = 0.6 + 0.4 * eased
            w = int(self.target_width * current_scale)
            h = int(self.target_height * current_scale)
            x = center_x - w // 2
            y = center_y - h // 2
            self.setGeometry(x, y, w, h)
            if step < steps:
                QTimer.singleShot(delay, lambda: update_scale(step + 1))

        QTimer.singleShot(0, lambda: update_scale(0))

    def play_exit_animation(self):
        """播放退出动画"""
        if not self._has_animation or not self.isVisible():
            self.close()
            return

        # ===== 关键修复：从用户设置的目标透明度开始淡出 =====
        _target_op = getattr(self, 'target_opacity', 1.0)
        self.setWindowOpacity(_target_op)

        anim = QPropertyAnimation(self, b"windowOpacity")
        anim.setDuration(150)
        anim.setStartValue(_target_op)
        anim.setEndValue(0.0)
        anim.setEasingCurve(QEasingCurve.InQuad)
        anim.finished.connect(self.close)
        anim.start()

        center_x = self.x() + self.width() // 2
        center_y = self.y() + self.height() // 2
        target_w = int(self.width() * 0.6)
        target_h = int(self.height() * 0.6)
        target_x = center_x - target_w // 2
        target_y = center_y - target_h // 2

        def update_scale(step=0):
            if step > 10 or not self.isVisible():
                return
            progress = step / 10
            eased = progress * progress
            w = int(self.width() + (target_w - self.width()) * eased)
            h = int(self.height() + (target_h - self.height()) * eased)
            x = int(self.x() + (target_x - self.x()) * eased)
            y = int(self.y() + (target_y - self.y()) * eased)
            self.setGeometry(x, y, w, h)
            if step < 10:
                QTimer.singleShot(15, lambda: update_scale(step + 1))

        QTimer.singleShot(0, lambda: update_scale(0))

    def close_window(self):
        """关闭窗口"""
        if self._is_closing:
            return
        self._is_closing = True

        print(f"  [ImagePopup] ★★★★★ close_window 被调用 ★★★★★")
        print(f"  [ImagePopup] self.transition_config = {self.transition_config}")
        print(f"  [ImagePopup] self._anim_playing = {self._anim_playing}")

        _need_colorkey_cleanup = (
            (not getattr(self, 'window_background', True) and not getattr(self, 'hollow_enabled', False))
            or getattr(self, '_use_colorkey_hollow', False)
        )
        if _need_colorkey_cleanup:
            self._remove_colorkey()

        # ===== 停止GIF动画 =====
        if hasattr(self, '_gif_timer') and self._gif_timer:
            self._gif_timer.stop()
            self._gif_timer = None
        if self.movie:
            self.movie.stop()

        # ===== 新增：在窗口关闭前，检查是否需要在脱壳模式下保存几何信息 =====
        self._save_shell_geometry_before_close()

        # ===== 阵列：释放槽位 =====
        try:
            if getattr(self, '_array_group_name', None):
                rt = getattr(self.player, 'array_runtime', None)
                if rt:
                    rt.release_slot(id(self))
                    print(f"  [阵列] 图片框释放槽位: group={self._array_group_name}, "
                          f"slot={getattr(self, '_array_slot_index', None)}")
        except Exception as _e:
            print(f"  [阵列] 释放槽位失败: {_e}")

        # ===== 播放出场过渡动画 =====
        if self.transition_config and not self._anim_playing:
            self._anim_playing = True
            anim_manager = getattr(self.player, 'transition_manager', None)
            if anim_manager:
                exit_config = None
                if isinstance(self.transition_config, dict):
                    if "exit" in self.transition_config:
                        exit_config = self.transition_config.get("exit")
                        print(f"  [ImagePopup] 从 transition_config 提取 exit_config = {exit_config}")
                    else:
                        exit_config = self.transition_config
                        print(f"  [ImagePopup] 直接使用 transition_config 作为 exit_config = {exit_config}")

                if isinstance(exit_config, str):
                    exit_config = {"type": exit_config}

                if exit_config:
                    print(f"  [ImagePopup] 【对了】 调用 play_exit_animation")

                    def on_exit_complete():
                        print(f"  [ImagePopup] 【对了】 出场动画完成，关闭窗口")
                        self._anim_playing = False
                        if self.window_class and self.window_class in self.player.named_windows:
                            del self.player.named_windows[self.window_class]
                        self.player.command_executor.remove_window(self)
                        if self in self.player.current_windows:
                            self.player.current_windows.remove(self)
                        self.close()

                    anim_manager.play_exit_animation(self, exit_config, on_exit_complete)
                    return
                else:
                    print(f"  [ImagePopup] 【错了】 exit_config 为空!")
            else:
                print(f"  [ImagePopup] 【错了】 anim_manager 为 None!")
        else:
            print(f"  [ImagePopup] 条件不满足: transition_config={self.transition_config}, _anim_playing={self._anim_playing}")

        # 如果没有过渡配置或动画失败，直接关闭
        print(f"  [ImagePopup] 直接关闭窗口（无动画）")
        if hasattr(self, 'play_exit_animation') and self._has_animation:
            self.play_exit_animation()
        else:
            # 手动执行原本在 closeEvent 中的清理逻辑
            if self.window_class and self.window_class in self.player.named_windows:
                del self.player.named_windows[self.window_class]
            self.player.command_executor.remove_window(self)
            if self in self.player.current_windows:
                self.player.current_windows.remove(self)
            self.hide()
            self.deleteLater()

    def paintEvent(self, event):
        # 色键填充条件（两种情况都走色键）：
        #   1) 非镂空 + 无背景（原有行为）
        #   2) 镂空 + 带边框（WA_TranslucentBackground 在带边框窗口失效，改用色键）
        _need_colorkey_paint = (
            (not getattr(self, 'window_background', True) and not getattr(self, 'hollow_enabled', False))
            or getattr(self, '_use_colorkey_hollow', False)
        )
        if _need_colorkey_paint:
            from PyQt5.QtGui import QPainter, QColor
            painter = QPainter(self)
            painter.fillRect(self.rect(), QColor(1, 2, 3))
        super().paintEvent(event)

    def _apply_colorkey(self):
        if sys.platform != 'win32': return
        try:
            import ctypes
            GWL_EXSTYLE = -20
            WS_EX_LAYERED = 0x00080000
            LWA_COLORKEY = 0x00000001
            hwnd = int(self.winId())
            ex = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED)
            color_ref = (3 << 16) | (2 << 8) | 1
            ctypes.windll.user32.SetLayeredWindowAttributes(hwnd, color_ref, 0, LWA_COLORKEY)
            print(f"[色键透明] 已为 ImagePopup 应用色键透明 (hwnd={hwnd})")
        except Exception as e:
            print(f"[色键透明] 应用失败: {e}")

    def _remove_colorkey(self):
        if sys.platform != 'win32': return
        try:
            import ctypes
            GWL_EXSTYLE = -20
            WS_EX_LAYERED = 0x00080000
            hwnd = int(self.winId())
            ex = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex & ~WS_EX_LAYERED)
        except Exception as e:
            pass

    def _apply_acrylic(self):
        if sys.platform != 'win32':
            return
        try:
            enable_acrylic(int(self.winId()))
            print(f"[亚克力] 已为 ImagePopup 应用亚克力/云母效果 (hwnd={int(self.winId())})")
        except Exception as e:
            print(f"[亚克力] 应用失败: {e}")

    def _save_shell_geometry_before_close(self):
        """在窗口关闭前保存脱壳几何信息"""
        try:
            anim_manager = getattr(self.player, 'transition_manager', None)
            if anim_manager and hasattr(anim_manager, '_save_geometry_for_shell_mode'):
                anim_manager._save_geometry_for_shell_mode(self)
        except Exception as e:
            print(f"  [ImagePopup] 保存脱壳几何信息失败: {e}")

    def showEvent(self, event):
        """窗口显示时触发"""
        print(f"  [ImagePopup] ★★★★★ showEvent 开始 ★★★★★")
        print(f"  [ImagePopup] self.isVisible() = {self.isVisible()}")
        print(f"  [ImagePopup] self.geometry() = {self.geometry()}")
        print(f"  [ImagePopup] self.windowOpacity() = {self.windowOpacity()}")
        print(f"  [ImagePopup] self.isHidden() = {self.isHidden()}")

        super().showEvent(event)

        # ===== 色键透明：非镂空无背景 + 镂空带边框 两种情况都要启用 =====
        _need_colorkey = (
            (not getattr(self, 'window_background', True) and not getattr(self, 'hollow_enabled', False))
            or getattr(self, '_use_colorkey_hollow', False)
        )
        if _need_colorkey and not getattr(self, '_ck_applied', False):
            self._ck_applied = True
            QTimer.singleShot(0, self._apply_colorkey)

        if getattr(self, 'window_background', True) and getattr(self, 'window_material', False) and not getattr(self, '_ac_applied', False):
            self._ac_applied = True
            QTimer.singleShot(0, self._apply_acrylic)

        # ===== 关键修复：按 topmost 配置决定是否加置顶标志 =====
        # 说明：镂空+带边框窗口时，不要再强制加 FramelessWindowHint，
        #       否则会去掉标题栏，变成无边框
        _topmost = bool(getattr(self, 'target_topmost', True))
        _style_key_local = getattr(self, '_window_style_key', 'normal_fixed')
        _is_borderless_local = (_style_key_local == 'borderless')

        if self.hollow_enabled and _is_borderless_local:
            # 镂空 + 无边框：保持原来的强制无边框逻辑
            _new_flags = self.windowFlags() | Qt.FramelessWindowHint
            if _topmost:
                _new_flags |= Qt.WindowStaysOnTopHint
            else:
                _new_flags &= ~Qt.WindowStaysOnTopHint
            self.setWindowFlags(_new_flags)
            self.show()
            self.raise_()
            self.activateWindow()
            QTimer.singleShot(50, self._force_raise)
            QTimer.singleShot(200, self._force_raise)
            print(f"  [ImagePopup] 镂空+无边框窗口: 按 topmost={_topmost} 应用层级")
        else:
            self.raise_()
            self.activateWindow()
            print(f"  [ImagePopup] 图片框(style={_style_key_local}, hollow={self.hollow_enabled}): topmost={_topmost}")

        print(f"  [ImagePopup] 在 raise/activate 后: self.isVisible() = {self.isVisible()}")
        # 启动窗口寿命定时器
        life_ms = getattr(self, '_cached_life_ms', self.window_life_ms)
        if life_ms and life_ms > 0 and not hasattr(self, '_life_timer_started'):
            self._life_timer_started = True

            def auto_close():
                if self.isVisible():
                    self.close_window()

            QTimer.singleShot(int(life_ms), auto_close)
        print(f"图片窗口已显示: {self.windowTitle()} 位置: ({self.x()}, {self.y()}) 尺寸: {self.width()}x{self.height()}")

        # ===== 播放入场过渡动画 =====
        # ===== 关键修复：硬闪期间 hide/show 会触发 showEvent，
        #       此时不能再播放入场动画，否则会和硬闪叠加，节奏乱掉 =====
        if getattr(self, '_hard_flash_active', False):
            print(f"  [ImagePopup] 硬闪中，跳过入场动画重播")
            return

        if self.transition_config and not self._anim_playing:
            self._anim_playing = True
            anim_manager = getattr(self.player, 'transition_manager', None)
            if anim_manager:
                enter_config = None
                if isinstance(self.transition_config, dict):
                    if "enter" in self.transition_config:
                        enter_config = self.transition_config.get("enter")
                    else:
                        enter_config = self.transition_config

                if isinstance(enter_config, str):
                    enter_config = {"type": enter_config}

                if enter_config:
                    target_rect = None  # ===== 关键修复：确保 target_rect 始终有默认值 =====
                    anchor = None
                    if isinstance(enter_config, dict):
                        anim_type = enter_config.get("type", "")
                        if anim_type.startswith("expand_"):
                            anchor = anim_type.split("_")[1]
                            target_rect = getattr(self, '_target_rect', None)
                            if target_rect is None:
                                target_rect = self.geometry()

                    import weakref
                    window_ref = weakref.ref(self)

                    def play_enter_with_reset():
                        w = window_ref()
                        # ===== 关键修复：播放动画前检查窗口是否有效 =====
                        if w is None:
                            print(f"  [ImagePopup] 【警告】 窗口已被销毁，取消入场动画")
                            return
                        if hasattr(w, '_is_closing') and w._is_closing:
                            print(f"  [ImagePopup] 【警告】 窗口正在关闭，取消入场动画")
                            w._anim_playing = False
                            return
                        print(f"  [ImagePopup] 播放入场动画: enter_config={enter_config}")
                        result = anim_manager.play_enter_animation(
                            w, enter_config, target_rect, anchor
                        )
                        print(f"  [ImagePopup] play_enter_animation 返回: {result}")
                        QTimer.singleShot(100, lambda: setattr(w, '_anim_playing', False) if w else None)

                    if enter_config and isinstance(enter_config, dict) and enter_config.get("type", "").startswith("expand_"):
                        self.setVisible(True)
                        QApplication.processEvents()
                        QTimer.singleShot(10, play_enter_with_reset)
                    else:
                        QTimer.singleShot(200, play_enter_with_reset)
            else:
                self._anim_playing = False
        else:
            if not self._anim_playing:
                print(f"  [ImagePopup] 无过渡配置，直接显示窗口")
                self.setWindowOpacity(getattr(self, 'target_opacity', 1.0))
                self.show()
                self._anim_playing = False
                print(f"  [ImagePopup] show() 调用后: self.isVisible() = {self.isVisible()}")
                print(f"  [ImagePopup] show() 调用后: self.geometry() = {self.geometry()}")

    def mousePressEvent(self, event):
        """鼠标按下事件 - 镂空图片框任意位置可拖动，右键关闭"""
        if event.button() == Qt.LeftButton:
            try:
                self.drag_position = event.globalPos() - self.pos()
                event.accept()
            except Exception as e:
                print(f"mousePressEvent 异常: {e}")
                event.ignore()
        if hasattr(self, 'ok_button'):
            self.ok_button.clearFocus()
        elif event.button() == Qt.RightButton:
            print(f"  [ImagePopup] 右键点击，调用 close_window()")
            self.close_window()

    def mouseMoveEvent(self, event):
        """鼠标移动事件 - 只有按下时且 drag_position 存在才移动"""
        try:
            if hasattr(self, 'drag_position') and self.drag_position is not None and event.buttons() & Qt.LeftButton:
                self.move(event.globalPos() - self.drag_position)
                event.accept()
        except Exception as e:
            print(f"mouseMoveEvent 异常: {e}")

    def closeEvent(self, event):
        """关闭事件 - 如果未经过 close_window，则直接关闭"""
        # ===== 停止GIF动画 =====
        if hasattr(self, '_gif_timer') and self._gif_timer:
            try:
                self._gif_timer.stop()
            except:
                pass
            self._gif_timer = None
        if self.movie:
            try:
                self.movie.stop()
            except:
                pass

        if self._is_closing:
            if self.window_class and self.window_class in self.player.named_windows:
                del self.player.named_windows[self.window_class]
            self.player.command_executor.remove_window(self)
            if self in self.player.current_windows:
                self.player.current_windows.remove(self)
            event.accept()
            return

        event.ignore()
        self.close_window()

    def show_window_debug(self):
        """调试：强制显示窗口并打印状态"""
        print(f"  [ImagePopup] ★★★★★ show_window_debug 被调用 ★★★★★")
        print(f"  [ImagePopup] self.isVisible() = {self.isVisible()}")
        print(f"  [ImagePopup] self.isHidden() = {self.isHidden()}")
        print(f"  [ImagePopup] self.geometry() = {self.geometry()}")
        print(f"  [ImagePopup] self.pos() = {self.pos()}")
        print(f"  [ImagePopup] self.size() = {self.size()}")
        print(f"  [ImagePopup] self.windowOpacity() = {self.windowOpacity()}")
        print(f"  [ImagePopup] self.testAttribute(Qt.WA_TranslucentBackground) = {self.testAttribute(Qt.WA_TranslucentBackground)}")
        print(f"  [ImagePopup] self.parent() = {self.parent()}")
        print(f"  [ImagePopup] self.windowFlags() = {self.windowFlags()}")

        self.setVisible(True)
        self.show()
        self.raise_()
        self.activateWindow()
        QApplication.processEvents()

        print(f"  [ImagePopup] 强制显示后: self.isVisible() = {self.isVisible()}")
        print(f"  [ImagePopup] 强制显示后: self.geometry() = {self.geometry()}")

    def _force_raise(self):
        """强制将窗口置顶"""
        if not self:
            return
        try:
            print(f"  [ImagePopup] _force_raise: 强制置顶窗口")
            self.raise_()
            self.activateWindow()
            if self.hollow_enabled:
                self.setAttribute(Qt.WA_TranslucentBackground, True)
            QApplication.processEvents()
        except Exception as e:
            print(f"  [ImagePopup] _force_raise 失败: {e}")


class RegularPopup(QWidget):
    """常规弹窗窗口 (PyQt5版本) - 复刻原tkinter风格"""

    def __init__(self, parent, cze, content, window_type, window_life_ms, window_class, window_group,
                 transition_config=None):
        # 读取新属性
        window_control_detail = cze.get('window_control_detail', {})
        window_button_detail = cze.get('window_button_detail', {})
        window_opacity_str = cze.get('window_opacity', '100')
        show_in_taskbar = cze.get('show_in_taskbar', True)  # 默认 True
        resizable = cze.get('resizable', False)  # 默认 False（不可调窗口）
        custom_size_enabled = cze.get('custom_size_enabled', False)
        custom_width = cze.get('custom_width', 0)
        custom_height = cze.get('custom_height', 0)
        window_background = window_control_detail.get('window_background', True)
        try:
            window_opacity = float(window_opacity_str) / 100.0
            window_opacity = max(0.0, min(1.0, window_opacity))
        except:
            window_opacity = 1.0

        # ===== 关键修复：保存用户设置的目标透明度，供动画/显示复用 =====
        self.target_opacity = window_opacity

        self.transition_config = transition_config  # 保存过渡配置
        self._anim_playing = False
        self._is_closing = False

        # ===== 读取窗口样式（要在构建窗口标志之前）=====
        _style_key = window_control_detail.get('window_style', 'normal_fixed')
        if _style_key not in ('normal_fixed', 'tool_fixed', 'borderless'):
            _style_key = 'normal_fixed'
        self._window_style_key = _style_key

        # ===== 读取窗口置顶配置（默认置顶，保持旧工程兼容） =====
        _topmost = bool(window_control_detail.get("topmost", True))
        _is_tool = (_style_key == 'tool_fixed')
        _is_borderless = (_style_key == 'borderless')

        # 构建窗口标志
        flags = Qt.Window
        if _topmost:
            flags |= Qt.WindowStaysOnTopHint
        # 如果不在任务栏显示，添加 Tool 标志
        if not show_in_taskbar:
            flags |= Qt.Tool

        if _is_tool:
            flags |= Qt.Tool
            print(f"  [窗口样式] 应用工具窗样式: {_style_key} (Qt.Tool)")

        # ===== 无边框窗口：加 FramelessWindowHint =====
        if _is_borderless:
            flags |= Qt.FramelessWindowHint
            print(f"  [窗口样式] 应用无边框样式: {_style_key} (Qt.FramelessWindowHint)")

        print(f"  [窗口置顶] RegularPopup topmost={_topmost}, style={_style_key}, background={window_background}")

        super().__init__(None, flags)

        # ===== 无背景透明支持 =====
        self.window_background = window_background
        self.window_material = window_control_detail.get('window_material', False)
        if not self.window_background:
            print(f"[背景调试] RegularPopup 触发无背景模式 (色键透明)")
            self._ck_applied = False
        else:
            print(f"[背景调试] RegularPopup 触发有背景模式")
            if self.window_material:
                # ===== 关键修复：开启亚克力时必须使用透明背景，否则会遮挡模糊效果 =====
                self.setAttribute(Qt.WA_TranslucentBackground, True)
                self.setAttribute(Qt.WA_NoSystemBackground, True)

        # ===== 先赋值 player，再使用它 =====
        self.player = parent
        self.cze = cze
        self.content = content
        self.window_type = window_type
        self.window_life_ms = window_life_ms
        self.window_class = window_class
        self.window_group = window_group
        self.drag_position = None

        # ===== 使用 QFontMetrics 精确计算文本所需尺寸 =====
        # 创建临时字体对象（与 text_label 使用的字体一致）
        from PyQt5.QtGui import QFont, QFontMetrics
        measure_font = QFont('Microsoft YaHei', 10)
        if not measure_font.exactMatch():
            measure_font = QFont('Segoe UI', 10)
        fm = QFontMetrics(measure_font)

        # 文本内容
        content_str = self.content if self.content else ''
        content_lines = content_str.split('\n') if content_str else ['']

        # 图标区宽度 + 左右边距 + 图标与文本间距
        icon_area_width = 56 + 16 + 16 + 16  # 图标56 + 左边距16 + 右边距16 + 图标与文本间距16
        button_area_height = 45  # 按钮区高度
        content_padding_v = 12 + 12  # 内容区上下边距

        # ----- 动态宽度计算 -----
        # 计算每一行的像素宽度，取最大值
        max_line_px = 0
        for line in content_lines:
            if line:
                line_px = fm.horizontalAdvance(line)
                if line_px > max_line_px:
                    max_line_px = line_px

        # 窗口宽度 = 图标区 + 文本像素宽度 + 边距
        # 最小 240（而不是 400！），最大 900
        if max_line_px > 0:
            dynamic_width = icon_area_width + max_line_px + 20  # 20 为安全余量
        else:
            dynamic_width = 240
        dynamic_width = max(240, min(dynamic_width, 900))

        # ----- 动态高度计算 -----
        # 文本可用宽度 = 窗口宽度 - 图标区宽度
        text_available_width = dynamic_width - icon_area_width
        if text_available_width < 50:
            text_available_width = 50

        # 计算换行后的总行数
        total_text_lines = 0
        for line in content_lines:
            if not line:
                total_text_lines += 1
                continue
            # 用 QFontMetrics 计算该行在可用宽度下会占几行
            # 简单估算：按字符逐个累加像素宽度
            current_line_width = 0
            line_count = 1
            for char in line:
                char_width = fm.horizontalAdvance(char)
                if current_line_width + char_width > text_available_width:
                    line_count += 1
                    current_line_width = char_width
                else:
                    current_line_width += char_width
            total_text_lines += line_count

        # 每行文本高度
        line_height = fm.height()  # 约 20px（10pt 字体）
        text_height = max(total_text_lines * line_height, line_height)

        # 窗口高度 = 文本高度 + 内容区上下边距 + 按钮区高度
        dynamic_height = text_height + content_padding_v + button_area_height
        dynamic_height = max(140, min(dynamic_height, 700))

        print(f"  [动态尺寸] 内容长度={len(content_str)}, 最大行像素宽={max_line_px}, "
              f"文本可用宽={text_available_width}, 换行后总行数={total_text_lines}, "
              f"动态尺寸={dynamic_width}x{dynamic_height}")

        # 保存动态尺寸供后续使用
        self._dynamic_width = dynamic_width
        self._dynamic_height = dynamic_height

        # ===== 计算位置 =====
        # ★ 修复：把动态尺寸传给 calculate_position，让 align 对齐模式用真实尺寸计算，
        #        而不是走 calculate_align_position 里写死的 350x100
        self.target_x = self.target_y = None
        if 'window_position' in cze:
            pos = self.player.calculate_position(
                cze['window_position'],
                actual_size=(dynamic_width, dynamic_height)
            )
            if pos:
                self.target_x, self.target_y = pos

        if self.target_x is None:
            screen = QApplication.primaryScreen()
            if screen:
                rect = screen.availableGeometry()
                self.target_x = (rect.width() - dynamic_width) // 2
                self.target_y = (rect.height() - dynamic_height) // 2

        # ===== PR 剪辑思维：创建时就直接对齐到轨道当前位置，避免第一帧闪现在原始位置 =====
        self._original_target_x = self.target_x
        self._original_target_y = self.target_y
        try:
            _track_runtime = getattr(self.player, 'animation_track_runtime', None)
            if _track_runtime is not None:
                _track = None
                if self.window_group:
                    _track = _track_runtime.find_track('group', self.window_group)
                if _track is None and self.window_class:
                    _track = _track_runtime.find_track('class', self.window_class)
                if _track is not None:
                    _pre_pos = _track.peek_position(
                        self._original_target_x, self._original_target_y,
                        dynamic_width, dynamic_height
                    )
                    if _pre_pos is not None:
                        self.target_x, self.target_y = _pre_pos
                        print(f"  [动画轨道] 创建时预先对齐: 原始({self._original_target_x}, {self._original_target_y}) -> 当前({self.target_x}, {self.target_y})")
        except Exception as _e:
            print(f"  [动画轨道] 创建时预对齐失败: {_e}")

        # 移动到目标位置并隐藏
        self.move(self.target_x, self.target_y)
        self.setWindowOpacity(0.0)
        self.setAttribute(Qt.WA_DontShowOnScreen, True)

        # ===== 使用 setWindowFlag 统一控制所有按钮 =====
        # 说明：无边框窗口和工具窗都没有可自定义的系统按钮：
        #   · 无边框窗口：完全没有标题栏，按钮配参全忽略
        #   · Windows工具窗：系统只提供关闭按钮且不可隐藏，按钮配参全忽略
        if _is_borderless or _is_tool:
            self.setWindowFlag(Qt.WindowCloseButtonHint, False)
            self.setWindowFlag(Qt.WindowMaximizeButtonHint, False)
            self.setWindowFlag(Qt.WindowMinimizeButtonHint, False)
            print(f"  [窗口样式] 忽略按钮配参（style={_style_key}）")
        else:
            self.setWindowFlag(Qt.WindowCloseButtonHint, window_control_detail.get('close', True))
            self.setWindowFlag(Qt.WindowMaximizeButtonHint, window_control_detail.get('maximize', False))
            self.setWindowFlag(Qt.WindowMinimizeButtonHint, window_control_detail.get('minimize', False))
        if not show_in_taskbar:
            self.setWindowFlag(Qt.Tool, True)
        self.setWindowFlag(Qt.MSWindowsFixedSizeDialogHint, not resizable)

        # 设置UI - 直接在__init__中构建
        # ===== 空标题兜底：避免任务栏/标题栏回退成 python =====
        _title = (self.cze.get('window_title', '') or '').strip() or 'xxdz Itoc'
        self.setWindowTitle(_title)

        # ===== 根据配置设置窗口尺寸 =====
        if custom_size_enabled and custom_width > 0 and custom_height > 0:
            # 使用自定义尺寸
            self.resize(custom_width, custom_height)
            if not resizable:
                self.setFixedSize(custom_width, custom_height)
            else:
                self.setMinimumSize(0, 0)
                self.setMaximumSize(16777215, 16777215)
        elif not resizable:
            # 使用动态计算的尺寸并固定
            self.setFixedSize(dynamic_width, dynamic_height)
        else:
            # 使用动态计算的尺寸作为初始大小，但允许调整
            self.resize(dynamic_width, dynamic_height)
            self.setMinimumSize(400, 140)
            self.setMaximumSize(16777215, 16777215)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # 内容区域
        content_frame = QFrame()
        if self.window_background:
            if getattr(self, 'window_material', False):
                content_frame.setStyleSheet("background: transparent;")
            else:
                palette = content_frame.palette()
                palette.setColor(content_frame.backgroundRole(), Qt.white)
                content_frame.setPalette(palette)
                content_frame.setAutoFillBackground(True)
        else:
            print(f"[背景调试] content_frame 设置为透明")
            content_frame.setStyleSheet("background: transparent;")

        content_layout = QHBoxLayout(content_frame)
        content_layout.setContentsMargins(16, 12, 16, 12)
        content_layout.setSpacing(16)

        # 图标
        icon_frame = QFrame()
        icon_frame.setFixedSize(56, 56)
        if not self.window_background:
            print(f"[背景调试] icon_frame 设置为透明")
            icon_frame.setStyleSheet("background: transparent;")
        icon_layout = QVBoxLayout(icon_frame)
        icon_layout.setContentsMargins(0, 4, 0, 0)
        icon_layout.setSpacing(0)
        icon_layout.setAlignment(Qt.AlignTop)

        icon_map = {'info': 'info', 'warning': 'warning', 'error': 'error',
                    'question': 'question', 'image': 'info', 'notice': 'info'}
        icon_key = icon_map.get(self.window_type, 'info')

        # ===== 获取图标风格（支持用户自定义） =====
        icon_style = self.cze.get('window_icon', '自动')
        icon_pixmap = None

        if hasattr(self.player, 'get_icon_for_window_type'):
            icon_pixmap = self.player.get_icon_for_window_type(icon_key, icon_style)

        if icon_pixmap is None or icon_pixmap.isNull():
            icon_pixmap = self.player.icon_pixmaps.get(icon_key) if hasattr(self.player, 'icon_pixmaps') else None

        if icon_pixmap and not icon_pixmap.isNull():
            icon_label = QLabel()
            icon_label.setPixmap(icon_pixmap.scaled(48, 48, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            icon_label.setAlignment(Qt.AlignCenter)
            if not self.window_background:
                icon_label.setStyleSheet("background-color: rgba(0,0,0,0);")
        else:
            chars = {'info': 'ℹ', 'warning': '⚠', 'error': '⛔', 'question': '?', 'image': '🖼', 'notice': '📢'}
            colors = {'info': '#0078D7', 'warning': '#FF9900', 'error': '#D13438',
                      'question': '#0078D7', 'image': '#0078D7', 'notice': '#0078D7'}
            icon_label = QLabel(chars.get(self.window_type, 'ℹ'))
            icon_label.setStyleSheet(f"""
                color: {colors.get(self.window_type, '#0078D7')};
                font-size: 36px;
                font-family: 'Segoe UI Symbol', 'Arial Unicode MS';
                background-color: rgba(0,0,0,0);
            """)
            icon_label.setAlignment(Qt.AlignCenter)

        icon_layout.addWidget(icon_label)
        content_layout.addWidget(icon_frame, alignment=Qt.AlignTop)

        # 文本内容
        text_label = QLabel(self.content)
        text_label.setWordWrap(True)
        text_label.setStyleSheet("""
            font-size: 10pt;
            font-family: 'Microsoft YaHei', 'Segoe UI', sans-serif;
            background-color: rgba(0,0,0,0);
            color: #333333;
        """)
        # ===== 关键：不设置任何最小宽度，让文本自适应 =====
        text_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        text_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        content_layout.addWidget(text_label, 1)
        main_layout.addWidget(content_frame)

        # 按钮区域 - 动态创建按钮
        button_frame = QFrame()
        button_frame.setFixedHeight(45)
        if getattr(self, 'window_material', False):
            button_frame.setStyleSheet("QFrame { background-color: rgba(240, 240, 240, 150); border-top: 1px solid rgba(214, 214, 214, 150); }")
        else:
            btn_palette = button_frame.palette()
            btn_palette.setColor(button_frame.backgroundRole(), QColor(240, 240, 240))
            button_frame.setPalette(btn_palette)
            button_frame.setAutoFillBackground(True)
            if not self.window_background:
                button_frame.setStyleSheet("QFrame { background-color: #F0F0F0; border-top: 1px solid #D6D6D6; }")
                print(f"[背景调试] button_frame 保持灰色底板不透明 (QSS)")
            else:
                print(f"[背景调试] button_frame 保持灰色底板不透明")

        btn_layout = QHBoxLayout(button_frame)
        btn_layout.setContentsMargins(15, 8, 15, 8)
        btn_layout.addStretch()

        # 获取按钮列表
        buttons = window_button_detail.get('buttons', ['确定'])
        if not buttons:
            buttons = ['确定']

        for btn_text in buttons:
            btn = QPushButton(btn_text)
            btn.setFixedSize(96, 32)
            btn.clicked.connect(self.close_window)
            if btn_text == buttons[0]:
                btn.setDefault(True)
            btn_layout.addWidget(btn)

        main_layout.addWidget(button_frame)

        # ===== 关键：布局完成后强制设置窗口尺寸 =====
        # 使用 adjustSize 让窗口根据内容自适应
        if not custom_size_enabled:
            # 先调用 adjustSize 让 Qt 根据布局计算合适的尺寸
            self.adjustSize()
            # 获取 adjustSize 后的实际尺寸
            adjusted_width = self.width()
            adjusted_height = self.height()
            print(f"  [动态尺寸] adjustSize 后尺寸: {adjusted_width}x{adjusted_height}")

            # ===== 关键修复：直接用动态计算值，不要用 max(adjusted_width, dynamic_width) =====
            # 因为 adjustSize 会把窗口按布局撑到最小，而动态宽度才是我们真正想要的
            final_width = dynamic_width
            final_height = max(adjusted_height, dynamic_height)

            if not resizable:
                self.setFixedSize(final_width, final_height)
            else:
                self.resize(final_width, final_height)
                self.setMinimumSize(0, 0)
                self.setMaximumSize(16777215, 16777215)
            print(f"  [动态尺寸] 最终窗口尺寸: {final_width}x{final_height}")

        # 注册窗口
        print(f"  [调试] RegularPopup 注册: window_class='{self.window_class}', window_group='{self.window_group}'")
        if self.window_life_ms:
            self._cached_life_ms = self.window_life_ms
        else:
            self._cached_life_ms = 0
        if self.window_class:
            self.player.command_executor.register_window_class(self, self.window_class)
            self.player.named_windows[self.window_class] = self
            self._class_destroy_mode = self.cze.get('window_class_destroy_mode', 'destroy')
        if self.window_group:
            self.player.command_executor.register_window_group(self, self.window_group)

        if hasattr(self.player, '_pending_link_target_class') and self.player._pending_link_target_class:
            self._link_target_class = self.player._pending_link_target_class
            self.player._pending_link_target_class = None

        if self not in self.player.current_windows:
            self.player.current_windows.append(self)

        # ===== 入场首帧预应用（统一处理） =====
        # 在 show() 之前把窗口放到入场动画的首帧状态，避免闪最终目标位置
        _target_rect = QRect(self.target_x, self.target_y, self.width(), self.height())
        self._target_rect = _target_rect
        _anim_mgr = getattr(self.player, 'transition_manager', None)
        _initial_applied = False
        if _anim_mgr is not None and self.transition_config:
            _initial_applied = _anim_mgr.apply_enter_initial_state(
                self, self.transition_config, _target_rect,
                getattr(self, 'target_opacity', 1.0)
            )
        if not _initial_applied:
            # 没有有效入场动画：直接放到最终目标位置
            self.move(self.target_x, self.target_y)
            self.setWindowOpacity(getattr(self, 'target_opacity', 1.0))

        QTimer.singleShot(0, lambda: self._show_with_animation())

        self.raise_()
        self.activateWindow()

        print(f"  [调试] RegularPopup 完成: window_class='{self.window_class}', window_group='{self.window_group}'")
        print(f"  [调试] ★★★★★ transition_config = {self.transition_config} ★★★★★")
    def _show_with_animation(self):
        """延迟显示窗口，避免闪烁"""
        self.setAttribute(Qt.WA_DontShowOnScreen, False)
        # ===== 关键修复：如果已经预应用了入场首帧，不要再覆盖透明度 =====
        if not getattr(self, '_enter_initial_state_applied', False):
            _target_op = getattr(self, 'target_opacity', 1.0)
            self.setWindowOpacity(_target_op)
        self.show()
        self.raise_()
        self.activateWindow()


    def close_window(self):
        """关闭窗口"""
        if self._is_closing:
            return
        self._is_closing = True

        print(f"  [调试] ★★★★★ close_window 被调用 ★★★★★")
        print(f"  [调试] self.transition_config = {self.transition_config}")
        print(f"  [调试] self._anim_playing = {self._anim_playing}")

        # ===== 阵列：释放槽位 =====
        try:
            if getattr(self, '_array_group_name', None):
                rt = getattr(self.player, 'array_runtime', None)
                if rt:
                    rt.release_slot(id(self))
                    print(f"  [阵列] 常规弹窗释放槽位: group={self._array_group_name}, "
                          f"slot={getattr(self, '_array_slot_index', None)}")
        except Exception as _e:
            print(f"  [阵列] 释放槽位失败: {_e}")

        # ===== 新增：在窗口关闭前，检查是否需要在脱壳模式下保存几何信息 =====
        # 即使没有过渡动画，也需要保存脱壳几何信息
        self._save_shell_geometry_before_close()

        # ===== 播放出场过渡动画 =====
        if self.transition_config and not self._anim_playing:
            self._anim_playing = True
            anim_manager = getattr(self.player, 'transition_manager', None)
            print(f"  [调试] anim_manager = {anim_manager}")
            if anim_manager:
                # ===== 关键修复：从 transition_config 中提取 exit 配置 =====
                exit_config = None
                if isinstance(self.transition_config, dict):
                    if "exit" in self.transition_config:
                        exit_config = self.transition_config.get("exit")
                        print(f"  [调试] 从 transition_config 提取 exit_config = {exit_config}")
                    else:
                        exit_config = self.transition_config
                        print(f"  [调试] 直接使用 transition_config 作为 exit_config = {exit_config}")

                if isinstance(exit_config, str):
                    exit_config = {"type": exit_config}
                    print(f"  [调试] 字符串转换为字典: {exit_config}")

                if exit_config:
                    print(f"  [调试] 【对了】 调用 play_exit_animation")

                    def on_exit_complete():
                        print(f"  [调试] 【对了】 出场动画完成，关闭窗口")
                        self._anim_playing = False
                        # 清理注册信息
                        if self.window_class and self.window_class in self.player.named_windows:
                            del self.player.named_windows[self.window_class]
                        self.player.command_executor.remove_window(self)
                        if self in self.player.current_windows:
                            self.player.current_windows.remove(self)
                        self.close()

                    anim_manager.play_exit_animation(self, exit_config, on_exit_complete)
                    return
                else:
                    print(f"  [调试] 【错了】 exit_config 为空!")
            else:
                print(f"  [调试] 【错了】 anim_manager 为 None!")
        else:
            print(
                f"  [调试] 条件不满足: transition_config={self.transition_config}, _anim_playing={self._anim_playing}")

        # 如果没有过渡配置或动画失败，直接关闭
        print(f"  [调试] 直接关闭窗口（无动画）")
        if self.window_class and self.window_class in self.player.named_windows:
            del self.player.named_windows[self.window_class]
        self.player.command_executor.remove_window(self)
        if self in self.player.current_windows:
            self.player.current_windows.remove(self)
        self.hide()
        self.deleteLater()

    def _save_shell_geometry_before_close(self):
        """在窗口关闭前保存脱壳几何信息（直接调用 transition_manager 的方法）"""
        try:
            anim_manager = getattr(self.player, 'transition_manager', None)
            if anim_manager and hasattr(anim_manager, '_save_geometry_for_shell_mode'):
                anim_manager._save_geometry_for_shell_mode(self)
        except Exception as e:
            print(f"  [RegularPopup] 保存脱壳几何信息失败: {e}")

    def paintEvent(self, event):
        if not getattr(self, 'window_background', True) and not getattr(self, 'hollow_enabled', False):
            from PyQt5.QtGui import QPainter, QColor
            painter = QPainter(self)
            painter.fillRect(self.rect(), QColor(1, 2, 3))
        super().paintEvent(event)

    def _apply_colorkey(self):
        if sys.platform != 'win32': return
        try:
            import ctypes
            GWL_EXSTYLE = -20
            WS_EX_LAYERED = 0x00080000
            LWA_COLORKEY = 0x00000001
            hwnd = int(self.winId())
            ex = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED)
            color_ref = (3 << 16) | (2 << 8) | 1
            ctypes.windll.user32.SetLayeredWindowAttributes(hwnd, color_ref, 0, LWA_COLORKEY)
            print(f"[色键透明] 已为 RegularPopup 应用色键透明 (hwnd={hwnd})")
        except Exception as e:
            print(f"[色键透明] 应用失败: {e}")

    def _remove_colorkey(self):
        if sys.platform != 'win32': return
        try:
            import ctypes
            GWL_EXSTYLE = -20
            WS_EX_LAYERED = 0x00080000
            hwnd = int(self.winId())
            ex = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex & ~WS_EX_LAYERED)
        except Exception as e:
            pass

    def _apply_acrylic(self):
        if sys.platform != 'win32':
            return
        try:
            enable_acrylic(int(self.winId()))
            print(f"[亚克力] 已为 RegularPopup 应用亚克力/云母效果 (hwnd={int(self.winId())})")
        except Exception as e:
            print(f"[亚克力] 应用失败: {e}")

    def closeEvent(self, event):
        if not getattr(self, 'window_background', True) and not getattr(self, 'hollow_enabled', False):
            self._remove_colorkey()
        super().closeEvent(event)

    def showEvent(self, event):
        """窗口显示时触发"""
        super().showEvent(event)
        if not getattr(self, 'window_background', True) and not getattr(self, 'hollow_enabled', False) and not getattr(self, '_ck_applied', False):
            self._ck_applied = True
            QTimer.singleShot(0, self._apply_colorkey)

        if getattr(self, 'window_background', True) and getattr(self, 'window_material', False) and not getattr(self, '_ac_applied', False):
            self._ac_applied = True
            QTimer.singleShot(0, self._apply_acrylic)

        self.raise_()
        self.activateWindow()
        self.setFocus()
        if not getattr(self, 'window_background', True) and not getattr(self, '_ck_applied', False):
            self._ck_applied = True
            QTimer.singleShot(0, self._apply_colorkey)

        if self.window_life_ms and self.window_life_ms > 0 and not hasattr(self, '_life_timer_started'):
            self._life_timer_started = True

            def auto_close():
                if self.isVisible():
                    self.close_window()

            QTimer.singleShot(int(self.window_life_ms), auto_close)
        print(
            f"  常规弹窗已显示: {self.windowTitle()} 位置: ({self.x()}, {self.y()}) 尺寸: {self.width()}x{self.height()}")

        # ===== 播放入场过渡动画 =====
        print(f"  [调试] ★★★★★ showEvent 开始 ★★★★★")
        print(f"  [调试] self.transition_config = {self.transition_config}")
        print(f"  [调试] self._anim_playing = {self._anim_playing}")

        # ===== 关键修复：硬闪期间 hide/show 会触发 showEvent，
        #       此时不能再播放入场动画，否则会和硬闪叠加，节奏乱掉 =====
        if getattr(self, '_hard_flash_active', False):
            print(f"  [调试] 硬闪中，跳过入场动画重播")
            return

        if self.transition_config and not self._anim_playing:
            print(f"  [调试] 【对了】 条件满足，准备播放动画")
            self._anim_playing = True
            anim_manager = getattr(self.player, 'transition_manager', None)
            print(f"  [调试] anim_manager = {anim_manager}")
            if anim_manager:
                # ===== 关键修复：从 transition_config 中提取 enter 配置 =====
                enter_config = None
                if isinstance(self.transition_config, dict):
                    # 检查是否包含 enter 字段（新格式）
                    if "enter" in self.transition_config:
                        enter_config = self.transition_config.get("enter")
                        print(f"  [调试] 从 transition_config 提取 enter_config = {enter_config}")
                    else:
                        # 如果直接就是配置对象（旧格式）
                        enter_config = self.transition_config
                        print(f"  [调试] 直接使用 transition_config 作为 enter_config = {enter_config}")

                # 如果提取到的 enter_config 是字符串，转换为字典
                if isinstance(enter_config, str):
                    enter_config = {"type": enter_config}
                    print(f"  [调试] 字符串转换为字典: {enter_config}")

                if enter_config:
                    # 对于展开动画，需要计算目标矩形
                    target_rect = None  # ===== 关键修复：确保 target_rect 始终有默认值 =====
                    anchor = None
                    if isinstance(enter_config, dict):
                        anim_type = enter_config.get("type", "")
                        print(f"  [调试] anim_type = {anim_type}")
                        if anim_type.startswith("expand_"):
                            anchor = anim_type.split("_")[1]
                            # 使用保存的目标矩形
                            target_rect = getattr(self, '_target_rect', None)
                            if target_rect is None:
                                # 如果没有 _target_rect，从 self.target_x, self.target_y 构造
                                if hasattr(self, 'target_x') and hasattr(self, 'target_y'):
                                    target_rect = QRect(self.target_x, self.target_y, self.width(), self.height())
                                else:
                                    target_rect = self.geometry()
                            print(f"  [调试] 展开动画: anchor={anchor}, target_rect={target_rect}")
                    print(f"  [调试] 调用 play_enter_animation，延迟50ms...")

                    # 关键修复：延迟50ms让窗口完全初始化后再播放动画
                    # 入场动画完成后重置 _anim_playing
                    import weakref
                    window_ref = weakref.ref(self)

                    def play_enter_with_reset():
                        w = window_ref()
                        # ===== 关键修复：播放动画前检查窗口是否有效 =====
                        if w is None:
                            print(f"  [调试] 【警告】 窗口已被销毁，取消入场动画")
                            return
                        if hasattr(w, '_is_closing') and w._is_closing:
                            print(f"  [调试] 【警告】 窗口正在关闭，取消入场动画")
                            w._anim_playing = False
                            return
                        # 获取当前 target_rect（使用闭包中的值）
                        current_target_rect = target_rect
                        current_anchor = anchor
                        # 对于展开动画，先确保窗口可见且几何为收缩状态
                        if enter_config and isinstance(enter_config, dict) and enter_config.get("type", "").startswith(
                                "expand_"):
                            # 确保窗口在收缩状态
                            if hasattr(w, '_expand_anim_pending') and w._expand_anim_pending:
                                # 窗口几何已经是收缩状态，只需确保可见
                                w.setVisible(True)
                                w._expand_anim_pending = False
                            # 使用保存的目标矩形
                            if hasattr(w, '_target_rect') and w._target_rect:
                                current_target_rect = w._target_rect
                        result = anim_manager.play_enter_animation(
                            w, enter_config, current_target_rect, current_anchor
                        )
                        # 无论动画是否成功，都要重置状态
                        QTimer.singleShot(100, lambda: setattr(w, '_anim_playing', False) if w else None)

                    # 展开动画用短延迟；首帧已预应用的用 0ms；否则沿用旧行为 200ms
                    if enter_config and isinstance(enter_config, dict) and enter_config.get("type", "").startswith(
                            "expand_"):
                        QTimer.singleShot(10, play_enter_with_reset)
                    elif getattr(self, '_enter_initial_state_applied', False):
                        QTimer.singleShot(0, play_enter_with_reset)
                    else:
                        QTimer.singleShot(200, play_enter_with_reset)
                else:
                    print(f"  [调试] 【错了】 enter_config 为空!")
                    self._anim_playing = False
            else:
                print(f"  [调试] 【错了】 anim_manager 为 None!")
                self._anim_playing = False
        else:
            # 如果没有过渡配置，直接显示
            if not self._anim_playing:
                print(f"  [调试] 无过渡配置或动画已在播放，直接显示")
                self.setWindowOpacity(getattr(self, 'target_opacity', 1.0))
                self.show()
                self._anim_playing = False
            else:
                print(f"  [调试] _anim_playing = {self._anim_playing}，跳过")

    def focusOutEvent(self, event):
        """窗口失去焦点时，清除按钮的焦点状态"""
        super().focusOutEvent(event)
        if hasattr(self, 'ok_button'):
            self.ok_button.clearFocus()

    def mousePressEvent(self, event):
        """鼠标按下事件 - 只有点击标题栏区域才能拖动"""
        if event.button() == Qt.LeftButton:
            try:
                # ===== 获取标题栏高度 =====
                # 使用 style 获取标题栏高度（更准确）
                style = self.style()
                if style:
                    # 获取标题栏高度（像素）
                    title_bar_height = style.pixelMetric(style.PM_TitleBarHeight)
                    # 如果获取失败，使用默认值 30
                    if title_bar_height <= 0:
                        title_bar_height = 30
                else:
                    title_bar_height = 30

                # ===== 获取窗口框架的左上角位置（包括标题栏） =====
                frame_geo = self.frameGeometry()
                # 获取内容区域的左上角位置
                content_geo = self.geometry()
                # 计算标题栏的偏移量（frame 顶部到 content 顶部的距离）
                title_offset = frame_geo.top() - content_geo.top()

                # 检查点击是否在标题栏区域
                # 使用全局坐标来判断
                click_y = event.globalPos().y()
                window_top = frame_geo.top()
                title_bar_bottom = window_top + title_offset + title_bar_height

                if window_top <= click_y <= title_bar_bottom:
                    # 在标题栏区域内，允许拖动
                    self.drag_position = event.globalPos() - self.pos()
                    event.accept()
                else:
                    # 不在标题栏区域，忽略事件
                    event.ignore()
            except Exception as e:
                print(f"mousePressEvent 异常: {e}")
                event.ignore()
        if hasattr(self, 'ok_button'):
            self.ok_button.clearFocus()

    def mouseMoveEvent(self, event):
        """鼠标移动事件 - 只有按下时且 drag_position 存在才移动"""
        try:
            # 检查 drag_position 是否存在且不为 None
            if hasattr(self, 'drag_position') and self.drag_position is not None and event.buttons() & Qt.LeftButton:
                self.move(event.globalPos() - self.drag_position)
                event.accept()
        except Exception as e:
            print(f"mouseMoveEvent 异常: {e}")


class CzePlayer(QWidget):
    """CzeData播放器主窗口 (PyQt5版本)"""

    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        # 不要隐藏主窗口，否则子窗口可能无法正常显示
        # self.hide()
        self.resize(1, 1)
        self.move(0, 0)
        self.setWindowOpacity(0.0)
        # 隐藏主窗口，避免在任务栏显示多余的“python”标签
        self.setWindowFlag(Qt.Tool, True)
        self.show()

        self.notes = []
        self.global_commands = []
        self.running = True
        self.screen_width = 1920
        self.screen_height = 1080
        self.current_windows = []
        self.icon_images = {}
        self.audio_loaded = False
        self.audio_ready = threading.Event()
        self.ui_ready = threading.Event()
        self.start_time = None
        self.audio_started = False
        self.named_windows = {}
        self.windows_default_offset = 40
        self.is_wav = False
        self.wav_sound = None
        self.prevent_new_windows = False

        self.image_cache = {}
        self.cache_lock = threading.Lock()
        self.preload_completed = False

        self.command_executor = GlobalCommandExecutor(self)
        self.icon_paths = self.get_icon_paths()
        self.icon_pixmaps = {}  # 存储加载的图标
        self.tray_icon = None
        self.video_player_process = None
        self.video_monitor_timer = None
        self.video_preheated = False
        self.pending_video_queue = []  # 待播放的视频队列
        self._video_window_classes = {}  # 视频窗口类名到进程的映射
        self._mpv_wallpaper_process = None  # mpv 视频壁纸进程
        self._mpv_wallpaper_lifetime_timer = None  # mpv 壁纸寿命定时器
        # ===== 新增：类几何信息缓存（用于"销毁即脱壳"模式） =====
        self._class_geometry_cache = {}  # 类名 -> {'x': int, 'y': int, 'width': int, 'height': int}

        # ===== 作品元数据（从 CzeData 加载，供"关于该作品"窗口和启动日志使用） =====
        self.metadata = {}

        # ===== 过渡动画管理器 =====
        self.transition_manager = WindowTransitionManager(self)

        # ===== 调整图层系统 =====
        self.adjust_layers = []  # 调整图层数据列表
        self.active_effect_layers = {}  # 活跃的特效层 {layer_id: EffectLayer}
        self.adjust_layer_timer = None  # 调整图层检查定时器

        # ===== 阵列运行时管理器 + 调试层 =====
        self.array_runtime = ArrayRuntime(self)
        self.array_debug_overlay = None

        # ===== 动画轨道运行时（PR 剪辑思维：动画独立于窗口） =====
        self.animation_track_runtime = AnimationTrackRuntime(self)

        self.get_screen_resolution()
        self.load_icons()  # 预加载图标

    def _get_class_data_by_name(self, class_name):
        """根据名称获取模类数据 - 只从工程内置模类（class_data_project）中查找，不读取全局模类"""
        # 1. 先从内嵌模类数据中查找
        class_data_project = getattr(self, 'class_data_project', {})
        if class_data_project:
            # 遍历内嵌模类，匹配名称
            for key, data in class_data_project.items():
                # 从 key 中提取显示名称（去掉哈希后缀）
                display_name = data.get('_original_filename', '')
                if not display_name:
                    import re
                    match = re.match(r'^(.*?)_[a-f0-9]{32}$', key)
                    if match:
                        display_name = match.group(1)
                    else:
                        display_name = key
                if display_name == class_name:
                    print(f"  [模类查找] 从内嵌数据找到: {class_name}")
                    return data

        print(f"  [模类查找] 未找到模类: {class_name}")
        return None

    def get_icon_paths(self):
        """获取图标文件路径 - 支持用户自定义图标（通过 window_icon 属性）"""
        icon_paths = {}
        icon_files = {
            'info': 'xinxi.ico', 'warning': 'jinggao.ico',
            'error': 'cuowu.ico', 'question': 'xunwen.ico'
        }

        # ===== 检测当前Windows版本（用于默认图标） =====
        windows_version = get_windows_version()
        _app_dir = _get_app_dir()
        possible_dirs = [
            os.path.join(_app_dir, "ico", windows_version),
            os.path.join(_app_dir, f"ico\\{windows_version}"),
            f"ico/{windows_version}",
            f"./ico/{windows_version}",
            f"ico\\{windows_version}"
        ]

        base_dir = None
        for dir_path in possible_dirs:
            test_file = os.path.join(dir_path, 'xinxi.ico')
            if os.path.exists(test_file):
                base_dir = dir_path
                break

        if base_dir is None:
            _app_dir = _get_app_dir()
            fallback_dirs = [
                os.path.join(_app_dir, "ico", "11"),
                os.path.join(_app_dir, "ico\\11"),
                "ico/11", "./ico/11", "ico\\11",
                os.path.join(_app_dir, "ico"),
                "ico", "./ico"
            ]
            for dir_path in fallback_dirs:
                test_file = os.path.join(dir_path, 'xinxi.ico')
                if os.path.exists(test_file):
                    base_dir = dir_path
                    break

        # ===== 加载默认图标（用于系统版本匹配） =====
        if base_dir:
            for icon_type, filename in icon_files.items():
                full_path = os.path.join(base_dir, filename)
                if os.path.exists(full_path):
                    icon_paths[icon_type] = full_path

        # ===== 新增：加载所有风格的图标到字典中 =====
        # 定义所有支持的风格及其对应的文件夹名称
        style_folders = {
            'Windows11': '11',
            'Windows10': '10',
            'Windows Logon': 'LogonVista78',
            'Windows Vista': 'LogonVista78',
            'Windows 7': 'LogonVista78',
            'Windows 8': 'LogonVista78',
            'Windows XP': 'XP',
            'Windows XP以下': '0~XP',
            '自动': None  # '自动'使用系统检测的版本
        }

        # 存储所有风格的图标路径
        self._icon_style_paths = {}

        for style_name, folder_name in style_folders.items():
            if style_name == '自动':
                continue  # 跳过，已通过windows_version加载

            # 确定该风格对应的文件夹
            if folder_name is None:
                continue

            # 查找该风格的图标目录
            style_dir = None
            _app_dir = _get_app_dir()
            search_dirs = [
                os.path.join(_app_dir, "ico", folder_name),
                os.path.join(_app_dir, f"ico\\{folder_name}"),
                f"ico/{folder_name}",
                f"./ico/{folder_name}",
                f"ico\\{folder_name}"
            ]

            for dir_path in search_dirs:
                test_file = os.path.join(dir_path, 'xinxi.ico')
                if os.path.exists(test_file):
                    style_dir = dir_path
                    break

            if style_dir:
                style_icons = {}
                for icon_type, filename in icon_files.items():
                    full_path = os.path.join(style_dir, filename)
                    if os.path.exists(full_path):
                        style_icons[icon_type] = full_path
                if style_icons:
                    self._icon_style_paths[style_name] = style_icons

        # ===== 同时加载 'Windows Logon' 风格的图标（与 Vista/7/8 共用） =====
        # 确保 'Windows Logon' 也指向 LogonVista78
        if 'Windows Logon' not in self._icon_style_paths:
            # 尝试从 LogonVista78 文件夹加载
            for style_name in ['Windows Vista', 'Windows 7', 'Windows 8']:
                if style_name in self._icon_style_paths:
                    self._icon_style_paths['Windows Logon'] = self._icon_style_paths[style_name].copy()
                    break

        print(f"  [图标] 加载了 {len(self._icon_style_paths)} 种图标风格")
        print(f"  [图标] 风格列表: {list(self._icon_style_paths.keys())}")

        return icon_paths

    def get_icon_for_window_type(self, window_type, icon_style='自动'):
        """
        根据窗口类型和图标风格获取图标路径
        Args:
            window_type: 窗口类型 ('info', 'warning', 'error', 'question')
            icon_style: 图标风格 ('自动', 'Windows11', 'Windows10', 'Windows Logon', 'Windows Vista', 'Windows 7', 'Windows 8', 'Windows XP', 'Windows XP以下')
        Returns:
            QPixmap 或 None
        """
        try:
            # 处理 '自动' 风格
            if icon_style == '自动' or not icon_style:
                # 从默认图标路径获取
                if window_type in self.icon_paths:
                    path = self.icon_paths[window_type]
                    if os.path.exists(path):
                        pixmap = QPixmap(path)
                        if not pixmap.isNull():
                            return pixmap
                return None

            # 从预加载的风格字典中获取
            if not hasattr(self, '_icon_style_paths'):
                return None

            if icon_style in self._icon_style_paths:
                style_icons = self._icon_style_paths[icon_style]
                if window_type in style_icons:
                    path = style_icons[window_type]
                    if os.path.exists(path):
                        pixmap = QPixmap(path)
                        if not pixmap.isNull():
                            return pixmap

            # 如果指定风格找不到，回退到默认
            if window_type in self.icon_paths:
                path = self.icon_paths[window_type]
                if os.path.exists(path):
                    pixmap = QPixmap(path)
                    if not pixmap.isNull():
                        return pixmap

            return None
        except Exception as e:
            print(f"  获取图标失败: {e}")
            return None

    def load_icons(self):
        """加载所有图标到QPixmap"""
        print("加载图标...")
        for icon_type, icon_path in self.icon_paths.items():
            try:
                if os.path.exists(icon_path):
                    pixmap = QPixmap(icon_path)
                    if not pixmap.isNull():
                        self.icon_pixmaps[icon_type] = pixmap
                        print(f"  加载图标: {icon_type} -> {icon_path}")
                    else:
                        print(f"  警告: 无法加载图标 {icon_type}: {icon_path}")
            except Exception as e:
                print(f"  加载图标失败 {icon_type}: {e}")

    def get_screen_resolution(self):
        """获取屏幕分辨率"""
        screen = QApplication.primaryScreen()
        if screen:
            self.screen_width = screen.size().width()
            self.screen_height = screen.size().height()
            print(f"屏幕分辨率: {self.screen_width}x{self.screen_height}")

    def _try_load_from_signal_file(self):
        """尝试从 runCZE/temp/launch_info.json 信号文件加载数据

        读取成功后立即删除信号文件，避免下次启动误读
        返回值：
            成功 → 返回解析后的 dict
            失败/文件不存在 → 返回 None
        """
        try:
            # 信号文件位置：exe 同级的 temp/launch_info.json
            base_dir = _get_app_dir()
            signal_path = os.path.join(base_dir, "temp", "launch_info.json")

            if not os.path.exists(signal_path):
                print("[信号文件] 未找到 launch_info.json，跳过")
                return None

            print(f"[信号文件] 检测到信号文件: {signal_path}")

            # 读取 JSON（兼容 UTF-8 BOM）
            with open(signal_path, "r", encoding="utf-8-sig") as f:
                info = json.load(f)

            # ===== 读完立即删除，避免下次误读 =====
            try:
                os.remove(signal_path)
                print(f"[信号文件] 已删除信号文件: {signal_path}")
            except Exception as del_e:
                print(f"[信号文件] 删除信号文件失败: {del_e}")

            file_path = info.get("filePath", "")
            if not file_path:
                print("[信号文件] launch_info.json 中没有 filePath 字段")
                return None

            if not os.path.exists(file_path):
                print(f"[信号文件] 指向的 .CzeData 文件不存在: {file_path}")
                return None

            print(f"[信号文件] 指向的 .CzeData 文件: {file_path}")

            # 读取目标 .CzeData 文件内容
            with open(file_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            print(f"[信号文件] 加载数据成功（来自 {os.path.basename(file_path)}）")
            return data

        except json.JSONDecodeError as e:
            print(f"[信号文件] JSON 解析失败: {e}")
            return None
        except Exception as e:
            print(f"[信号文件] 读取失败: {e}")
            import traceback
            traceback.print_exc()
            return None

    def _apply_czedata_dict(self, data):
        """把已经解析好的 czedata dict 灌进 self 里（不读文件、不读信号文件）

        信号文件路径（run() 中已经读出来了）用这个方法，避免 load_czedata 又去重复读一次
        返回 True / False
        """
        try:
            if not isinstance(data, dict):
                print(f"[_apply_czedata_dict] data 不是 dict: {type(data)}")
                return False

            if 'notes' in data:
                self.notes = data['notes']

            if 'global_commands' in data:
                self.global_commands = data['global_commands']
                print(f"加载了 {len(self.global_commands)} 个全局命令")

            if 'ui_Class' in data:
                self.ui_Class_data = data['ui_Class']
                print(f"加载了 {len(self.ui_Class_data)} 个模类标识")
            else:
                self.ui_Class_data = []

            if 'class_data_project' in data:
                self.class_data_project = data['class_data_project']
                print(f"加载了 {len(self.class_data_project)} 个内嵌模类数据")
            else:
                self.class_data_project = {}

            # ===== 加载阵列定义（供 ArrayRuntime 使用） =====
            if 'arrays' in data:
                self.array_runtime.load_all_arrays(data['arrays'])
                print(f"加载了 {len(self.array_runtime.arrays)} 个阵列定义")
            else:
                self.array_runtime.load_all_arrays([])

            if 'adjust_layers' in data:
                self.adjust_layers = data['adjust_layers']
                print(f"加载了 {len(self.adjust_layers)} 个调整图层")
                for i, layer in enumerate(self.adjust_layers):
                    layer_id = layer.get('id', i)
                    target_class = layer.get('target_class', '未指定')
                    start_s = layer.get('start_s', 0)
                    duration_s = layer.get('duration_s', 0)
                    effect_mode = layer.get('effect_params', {}).get('mode', '无')
                    print(f"  调整图层 {i+1}: ID={layer_id}, 目标类='{target_class}', "
                          f"开始={start_s}s, 持续={duration_s}s, 特效={effect_mode}")
            else:
                self.adjust_layers = []

            # ===== 加载作品元数据（可选字段，工程里存在时才带） =====
            try:
                if 'metadata' in data and isinstance(data['metadata'], dict):
                    self.metadata = data['metadata']
                    print(f"[元数据] 已加载作品元数据")
                else:
                    self.metadata = {}
            except Exception as _md_e:
                self.metadata = {}
                print(f"[元数据] 加载失败: {_md_e}")

            # ===== 加载全局随机种子（不存在则彻底删除该字段） =====
            try:
                if "global_random_seed" in data:
                    _seed_val = data.get("global_random_seed")
                    if _seed_val is None:
                        if hasattr(self, 'global_random_seed'):
                            del self.global_random_seed
                        print("[随机种子] 工程中该字段为 null，已清空")
                    else:
                        self.global_random_seed = int(_seed_val)
                        print(f"[随机种子] 已从工程加载: {self.global_random_seed}")
                else:
                    if hasattr(self, 'global_random_seed'):
                        del self.global_random_seed
                    print("[随机种子] 工程文件中没有该字段，已清空内存中的种子")
            except Exception as _seed_e:
                print(f"[随机种子] 加载失败: {_seed_e}")
                if hasattr(self, 'global_random_seed'):
                    del self.global_random_seed

            print("=== 音符开始时间列表 ===")
            for i, note in enumerate(self.notes, 1):
                if 'start_s' in note:
                    print(f"音符 {i}: {note['start_s']}秒")
                    if 'cze_makers' in note:
                        window_type = note['cze_makers'].get('window_type', 'info')
                        print(f"    弹窗类型: {window_type}")

            return True
        except Exception as e:
            print(f"[_apply_czedata_dict] 应用数据失败: {e}")
            import traceback
            traceback.print_exc()
            return False

    def load_czedata(self, filepath):
        """加载CzeData文件

        优先级（从高到低）：
            ① runCZE/temp/launch_info.json 信号文件
            ② CZEDATA_CONTENT 占位符
            ③ 磁盘上的 .CzeData 文件（filepath）
        """
        try:
            global CZEDATA_CONTENT
            data = None

            # ========== ① 最高优先级：信号文件 ==========
            signal_data = self._try_load_from_signal_file()
            if signal_data is not None:
                data = signal_data
                print("[加载优先级] 【对了】 使用信号文件中的数据")
            else:
                print("[加载优先级] 信号文件未命中，尝试 CZEDATA_CONTENT 占位符")

                # ========== ② 次优先级：占位符 ==========
                if CZEDATA_CONTENT is not None:
                    if isinstance(CZEDATA_CONTENT, str):
                        try:
                            data = json.loads(CZEDATA_CONTENT)
                            print("[加载优先级] 【对了】 从 CZEDATA_CONTENT 加载（字符串解析）")
                        except json.JSONDecodeError:
                            print("[加载优先级] CZEDATA_CONTENT 字符串解析失败，回退到文件")
                            data = None
                    else:
                        data = CZEDATA_CONTENT
                        print("[加载优先级] 【对了】 从 CZEDATA_CONTENT 加载（字典）")

                # ========== ③ 兜底：磁盘文件 ==========
                if data is None:
                    if filepath and os.path.exists(filepath):
                        with open(filepath, 'r', encoding='utf-8') as f:
                            data = json.load(f)
                        print(f"[加载优先级] 【对了】 从文件加载: {filepath}")
                    else:
                        print(f"[加载优先级] 【错了】 三个来源都没有数据，无法加载")
                        return False

            # ========== 统一处理数据 ==========
            if 'notes' in data:
                self.notes = data['notes']

            if 'global_commands' in data:
                self.global_commands = data['global_commands']
                print(f"加载了 {len(self.global_commands)} 个全局命令")

            # ===== 加载模类数据 =====
            if 'ui_Class' in data:
                self.ui_Class_data = data['ui_Class']
                print(f"加载了 {len(self.ui_Class_data)} 个模类标识")
            else:
                self.ui_Class_data = []

            if 'class_data_project' in data:
                self.class_data_project = data['class_data_project']
                print(f"加载了 {len(self.class_data_project)} 个内嵌模类数据")
            else:
                self.class_data_project = {}

            # ===== 加载阵列定义 =====
            if 'arrays' in data:
                self.array_runtime.load_all_arrays(data['arrays'])
                print(f"加载了 {len(self.array_runtime.arrays)} 个阵列定义")

            # ===== 加载调整图层数据 =====
            if 'adjust_layers' in data:
                self.adjust_layers = data['adjust_layers']
                print(f"加载了 {len(self.adjust_layers)} 个调整图层")
                for i, layer in enumerate(self.adjust_layers):
                    layer_id = layer.get('id', i)
                    target_class = layer.get('target_class', '未指定')
                    start_s = layer.get('start_s', 0)
                    duration_s = layer.get('duration_s', 0)
                    effect_mode = layer.get('effect_params', {}).get('mode', '无')
                    print(f"  调整图层 {i+1}: ID={layer_id}, 目标类='{target_class}', "
                          f"开始={start_s}s, 持续={duration_s}s, 特效={effect_mode}")
            else:
                self.adjust_layers = []

            # ===== 加载作品元数据（可选字段，工程里存在时才带） =====
            try:
                if 'metadata' in data and isinstance(data['metadata'], dict):
                    self.metadata = data['metadata']
                    print(f"[元数据] 已加载作品元数据")
                else:
                    self.metadata = {}
            except Exception as _md_e:
                self.metadata = {}
                print(f"[元数据] 加载失败: {_md_e}")

            # ===== 加载全局随机种子（不存在则彻底删除该字段） =====
            try:
                if "global_random_seed" in data:
                    _seed_val = data.get("global_random_seed")
                    if _seed_val is None:
                        if hasattr(self, 'global_random_seed'):
                            del self.global_random_seed
                        print("[随机种子] 工程中该字段为 null，已清空")
                    else:
                        self.global_random_seed = int(_seed_val)
                        print(f"[随机种子] 已从工程加载: {self.global_random_seed}")
                else:
                    if hasattr(self, 'global_random_seed'):
                        del self.global_random_seed
                    print("[随机种子] 工程文件中没有该字段，已清空内存中的种子")
            except Exception as _seed_e:
                print(f"[随机种子] 加载失败: {_seed_e}")
                if hasattr(self, 'global_random_seed'):
                    del self.global_random_seed

            print("=== 音符开始时间列表 ===")
            for i, note in enumerate(self.notes, 1):
                if 'start_s' in note:
                    print(f"音符 {i}: {note['start_s']}秒")
                    if 'cze_makers' in note:
                        window_type = note['cze_makers'].get('window_type', 'info')
                        print(f"    弹窗类型: {window_type}")

            return True
        except Exception as e:
            print(f"加载数据失败: {e}")
            import traceback
            traceback.print_exc()
            return False

    def preload_images(self):
        """预加载所有图片到缓存"""
        print("\n=== 开始预加载图片 ===")

        for note in self.notes:
            if 'cze_makers' not in note:
                continue
            cze = note['cze_makers']
            if cze.get('window_type') != 'image':
                continue

            image_path = cze.get('image_path', '')
            if not image_path:
                continue

            actual_path = self.find_image_file(image_path)
            if not actual_path:
                continue

            try:
                pixmap = QPixmap(actual_path)
                if not pixmap.isNull():
                    cache_key = actual_path
                    with self.cache_lock:
                        self.image_cache[cache_key] = pixmap
                    print(f"   预加载完成: {os.path.basename(actual_path)}")
            except Exception as e:
                print(f"   预加载失败 {os.path.basename(actual_path)}: {e}")

        self.preload_completed = True
        print("=== 预加载完成 ===\n")

    def find_image_file(self, image_path):
        """查找图片文件"""
        if os.path.exists(image_path):
            return image_path

        filename = os.path.basename(image_path)
        _app_dir = _get_app_dir()
        possible_paths = [
            os.path.join(_app_dir, "img", filename),
            os.path.join(os.getcwd(), "img", filename),
            os.path.join(_app_dir, filename),
            os.path.join(os.getcwd(), filename),
            filename
        ]

        for path in possible_paths:
            if os.path.exists(path):
                return path

        return None

    def calculate_position(self, position_info, actual_size=None):
        """计算窗口位置

        Args:
            position_info: 位置配置字典
            actual_size: (width, height) 可选，窗口/图片的实际尺寸
                         如果提供，align 类型会以实际尺寸为锚点计算居中/对齐
        """
        if not position_info or 'type' not in position_info:
            return None

        position_type = position_info['type']

        if position_type == 'screen':
            return self.calculate_screen_position(position_info)
        elif position_type == 'align':
            if actual_size is not None:
                return self.calculate_aligned_position_with_actual_size(
                    position_info, actual_size[0], actual_size[1]
                )
            return self.calculate_align_position(position_info)
        elif position_type == 'link':
            return self.calculate_link_position(position_info, actual_size=actual_size)
        elif position_type == 'random':
            return self.calculate_random_position(position_info)
        else:
            return None

    def calculate_screen_position(self, position_info):
        """计算屏幕绝对/相对坐标位置"""
        coords = position_info.get('screen_coords', {})
        coord_type = coords.get('coord_type', 'abs')

        try:
            if coord_type == 'abs':
                x_str = coords.get('x_abs', '0')
                y_str = coords.get('y_abs', '0')
                x = int(x_str) if x_str and x_str.strip() != '' else 0
                y = int(y_str) if y_str and y_str.strip() != '' else 0

            elif coord_type == 'rel':
                x_rel_str = coords.get('x_rel', '0')
                y_rel_str = coords.get('y_rel', '0')
                ref_x_str = coords.get('ref_x', '')
                ref_y_str = coords.get('ref_y', '')

                actual_width = self.screen_width
                actual_height = self.screen_height

                x_rel = float(x_rel_str) if x_rel_str and x_rel_str.strip() != '' else 0.0
                y_rel = float(y_rel_str) if y_rel_str and y_rel_str.strip() != '' else 0.0

                if ref_x_str and ref_x_str.strip() != '' and ref_y_str and ref_y_str.strip() != '':
                    try:
                        ref_x = float(ref_x_str)
                        ref_y = float(ref_y_str)
                        scale_x = actual_width / ref_x
                        scale_y = actual_height / ref_y
                        x_ref_pixels = (x_rel / 100.0) * ref_x
                        y_ref_pixels = (y_rel / 100.0) * ref_y
                        x = int(x_ref_pixels * scale_x)
                        y = int(y_ref_pixels * scale_y)
                    except ValueError:
                        x = int((x_rel / 100.0) * actual_width)
                        y = int((y_rel / 100.0) * actual_height)
                else:
                    x = int((x_rel / 100.0) * actual_width)
                    y = int((y_rel / 100.0) * actual_height)
            else:
                return None

            return (x, y)

        except Exception:
            return None

    def calculate_align_position(self, position_info):
        """计算屏幕对齐位置"""
        coords = position_info.get('align_coords', {})
        direction = coords.get('direction', '↖')

        window_width = 350
        window_height = 100

        try:
            offset_x = 0
            offset_y = 0

            coord_type = coords.get('coord_type', 'abs')
            if coord_type == 'abs':
                x_str = coords.get('x_abs', '0')
                y_str = coords.get('y_abs', '0')
                offset_x = int(x_str) if x_str and x_str.strip() != '' else 0
                offset_y = int(y_str) if y_str and y_str.strip() != '' else 0
            elif coord_type == 'rel':
                x_rel_str = coords.get('x_rel', '0')
                y_rel_str = coords.get('y_rel', '0')
                if x_rel_str and x_rel_str.strip() != '':
                    offset_x = int(float(x_rel_str))
                if y_rel_str and y_rel_str.strip() != '':
                    offset_y = int(float(y_rel_str))

            # 对于3840x2160屏幕，确保偏移量不会太大
            offset_x = min(offset_x, self.screen_width // 2)
            offset_y = min(offset_y, self.screen_height // 2)

            direction_map = {
                '↖': (0, 0), '←': (0, 1), '↙': (0, 2),
                '↑': (1, 0), '→': (2, 1), '↗': (2, 0),
                '↓': (1, 2), '↘': (2, 2), '•': (1, 1),
                '↔': (1, 0), '↕': (0, 1)
            }

            pos_x, pos_y = direction_map.get(direction, (0, 0))

            if pos_x == 0:
                x = offset_x
            elif pos_x == 1:
                x = (self.screen_width - window_width) // 2 + offset_x
            else:
                x = self.screen_width - window_width - offset_x

            if pos_y == 0:
                y = offset_y
            elif pos_y == 1:
                y = (self.screen_height - window_height) // 2 + offset_y
            else:
                y = self.screen_height - window_height - offset_y

            x = max(0, min(x, self.screen_width - window_width))
            y = max(0, min(y, self.screen_height - window_height))

            print(f"对齐位置: 方向={direction}, 偏移=({offset_x},{offset_y}), 结果=({x},{y})")
            return (x, y)

        except Exception as e:
            print(f"计算对齐位置失败: {e}")
            return None

    def calculate_random_position(self, position_info):
        """计算随机位置"""
        window_width = 350
        window_height = 100

        max_x = self.screen_width - window_width
        max_y = self.screen_height - window_height

        if max_x <= 0 or max_y <= 0:
            x = max(0, (self.screen_width - window_width) // 2)
            y = max(0, (self.screen_height - window_height) // 2)
            return (x, y)

        x = random.randint(0, max_x)
        y = random.randint(0, max_y)

        if position_info and 'random_settings' in position_info:
            settings = position_info['random_settings']
            if 'region' in settings:
                region = settings['region']
                if region == 'top_half':
                    max_y = max_y // 2
                    y = random.randint(0, max_y)
                elif region == 'bottom_half':
                    min_y = max_y // 2
                    y = random.randint(min_y, max_y)
                elif region == 'left_half':
                    max_x = max_x // 2
                    x = random.randint(0, max_x)
                elif region == 'right_half':
                    min_x = max_x // 2
                    x = random.randint(min_x, max_x)

            if 'avoid_edges' in settings and settings['avoid_edges']:
                edge_margin = settings.get('edge_margin', 50)
                x = random.randint(edge_margin, max_x - edge_margin)
                y = random.randint(edge_margin, max_y - edge_margin)

        return (x, y)

    def calculate_link_position(self, position_info, actual_size=None):
        """计算链接窗口位置 - 按"方向决定锚点配对"的规则定位

        ===== 锚点配对规则（同侧边缘/端点相连，形成笔直的基准线）=====
        · 纯上下：同侧边中点对齐
            ↓ 正下：源顶边中点 → 新顶边中点
            ↑ 正上：源底边中点 → 新底边中点
        · 横向：同侧端点对齐，保证上下边缘齐平
            → 正右：源左上角 → 新左上角
            ← 正左：源右上角 → 新右上角
        · 斜向：同侧端点对齐，形成笔直的斜线基准
            ↘ 右下：源左上角 → 新左上角（左端对齐）
            ↙ 左下：源右上角 → 新右上角（右端对齐）
            ↗ 右上：源左下角 → 新左下角（左端对齐）
            ↖ 左上：源右下角 → 新右下角（右端对齐）
        · 中心：源中心 → 新中心

        ===== 累加堆叠规则 =====
        - 新的链接窗口优先以"最后一个链接到同一 target 的可见窗口"作为基准
        - 若没有前一个链接窗口（第一次链接），则回退到目标窗口位置作为基准
        """
        link_info = position_info.get('link_window', {})
        window_name = link_info.get('window_name', '')
        direction = link_info.get('direction', '↘')
        window_class = link_info.get('window_class', '')

        target_key = window_class or window_name
        if not target_key:
            return (self.screen_width // 2 - 200, self.screen_height // 2 - 70)

        # ===== 新窗口尺寸 =====
        if actual_size is not None:
            try:
                new_w = int(actual_size[0])
                new_h = int(actual_size[1])
            except Exception:
                new_w, new_h = 350, 100
        else:
            new_w, new_h = 350, 100
        if new_w <= 0: new_w = 350
        if new_h <= 0: new_h = 100

        # ===== 查找"最后一个链接到同一 target 的可见窗口"作为累加基准 =====
        last_linked_window = None
        try:
            _candidate_windows = list(self.current_windows)
            for _name, _w in list(self.named_windows.items()):
                if _w is None:
                    continue
                if getattr(_w, '_is_video_window', False):
                    if _w not in _candidate_windows:
                        _candidate_windows.append(_w)

            for win in _candidate_windows:
                if win is None:
                    continue
                if getattr(win, '_link_target_key', None) != target_key:
                    continue
                try:
                    if hasattr(win, 'isVisible') and win.isVisible():
                        last_linked_window = win
                except Exception:
                    pass
        except Exception:
            pass

        # ===== 查找目标窗口 =====
        target_window = None
        for key, win in self.named_windows.items():
            if hasattr(win, 'window_class') and win.window_class == target_key:
                target_window = win
                break
            if key == target_key:
                target_window = win
                break

        # ===== 计算偏移量 =====
        if link_info.get('link_type', 'sys') == 'sys':
            offset_x = offset_y = self.windows_default_offset
        else:
            add_unit = link_info.get('add_unit', 'px')
            try:
                offset_val = float(link_info.get('add_value', '20'))
            except (ValueError, TypeError):
                offset_val = float(self.windows_default_offset)
            if add_unit == '%':
                offset_x = int(self.screen_width * offset_val / 100.0)
                offset_y = int(self.screen_height * offset_val / 100.0)
            else:
                offset_x = offset_y = int(offset_val)

        # ===== 基准线对齐（同侧边缘/端点相连） =====
        # 采用同侧锚点，确保不论窗口尺寸差异多大，基准线永远整齐
        anchor_pairs = {
            '↓': (0.5, 0.0, 0.5, 0.0),   # 源顶边中点 → 新顶边中点
            '↑': (0.5, 1.0, 0.5, 1.0),   # 源底边中点 → 新底边中点
            '→': (0.0, 0.0, 0.0, 0.0),   # 源左上角 → 新左上角（左端对齐）
            '←': (1.0, 0.0, 1.0, 0.0),   # 源右上角 → 新右上角（右端对齐）
            '↘': (0.0, 0.0, 0.0, 0.0),   # 源左上角 → 新左上角（左端对齐）
            '↙': (1.0, 0.0, 1.0, 0.0),   # 源右上角 → 新右上角（右端对齐）
            '↗': (0.0, 1.0, 0.0, 1.0),   # 源左下角 → 新左下角（左端对齐）
            '↖': (1.0, 1.0, 1.0, 1.0),   # 源右下角 → 新右下角（右端对齐）
            '•': (0.5, 0.5, 0.5, 0.5),   # 源中心 → 新中心
        }
        sx_pct, sy_pct, nx_pct, ny_pct = anchor_pairs.get(direction, (0.0, 0.0, 0.0, 0.0))

        # ===== 方向符号（用于附加间距）=====
        dir_sign = {
            '↓': (0, 1), '↑': (0, -1), '→': (1, 0), '←': (-1, 0),
            '↘': (1, 1), '↙': (-1, 1), '↗': (1, -1), '↖': (-1, -1),
            '•': (0, 0),
        }
        mx, my = dir_sign.get(direction, (1, 1))

        def _compute_from_rect(base_x, base_y, base_w, base_h):
            # 源锚点世界坐标
            src_ax = base_x + base_w * sx_pct
            src_ay = base_y + base_h * sy_pct
            # 沿方向推一个间距
            src_ax += offset_x * mx
            src_ay += offset_y * my
            # 反推新窗口左上角
            new_x = src_ax - new_w * nx_pct
            new_y = src_ay - new_h * ny_pct
            return int(new_x), int(new_y)

        # ===== 情况1：存在"最后一个链接窗口" =====
        if last_linked_window is not None and hasattr(last_linked_window, 'x'):
            try:
                base_x = last_linked_window.x()
                base_y = last_linked_window.y()
                base_w = last_linked_window.width() if hasattr(last_linked_window, 'width') else 0
                base_h = last_linked_window.height() if hasattr(last_linked_window, 'height') else 0
                if base_w <= 0: base_w = 350
                if base_h <= 0: base_h = 100
                x, y = _compute_from_rect(base_x, base_y, base_w, base_h)
                print(f"  [链接位置] 累加堆叠：基于最后一个链接窗口 ({base_x}, {base_y}) "
                      f"尺寸 {base_w}x{base_h}，方向={direction} → ({x}, {y})")
                x = max(0, min(x, self.screen_width - new_w))
                y = max(0, min(y, self.screen_height - new_h))
                return (x, y)
            except Exception as e:
                print(f"  [链接位置] 使用最后一个链接窗口失败，回退: {e}")

        # ===== 情况2：从目标窗口偏移 =====
        if target_window is not None and hasattr(target_window, 'x') and hasattr(target_window, 'y'):
            base_x = target_window.x()
            base_y = target_window.y()
            base_w = target_window.width() if hasattr(target_window, 'width') else 0
            base_h = target_window.height() if hasattr(target_window, 'height') else 0
            if base_w <= 0: base_w = 350
            if base_h <= 0: base_h = 100
            x, y = _compute_from_rect(base_x, base_y, base_w, base_h)
            print(f"  [链接位置] 首次链接：基于目标窗口 '{target_key}' ({base_x}, {base_y}) "
                  f"尺寸 {base_w}x{base_h}，方向={direction} → ({x}, {y})")
            x = max(0, min(x, self.screen_width - new_w))
            y = max(0, min(y, self.screen_height - new_h))
            return (x, y)

        # ===== 情况3：脱壳模式缓存 =====
        if target_key in self._class_geometry_cache:
            cache = self._class_geometry_cache[target_key]
            base_x = cache['x']
            base_y = cache['y']
            base_w = cache['width'] if cache['width'] > 0 else 350
            base_h = cache['height'] if cache['height'] > 0 else 100
            x, y = _compute_from_rect(base_x, base_y, base_w, base_h)
            print(f"  [链接位置] 使用脱壳缓存位置: '{target_key}' "
                  f"({base_x}, {base_y}) {base_w}x{base_h}，方向={direction} → ({x}, {y})")
            x = max(0, min(x, self.screen_width - new_w))
            y = max(0, min(y, self.screen_height - new_h))
            return (x, y)

        # ===== 情况4：目标窗口不存在 → 屏幕中央 =====
        print(f"  [链接位置] 目标窗口 '{target_key}' 不存在且无缓存，使用屏幕中央")
        return (self.screen_width // 2 - 200, self.screen_height // 2 - 70)

    def calculate_aligned_position_with_actual_size(self, position_info, actual_width, actual_height):
        """根据实际窗口尺寸重新计算对齐位置"""
        coords = position_info.get('align_coords', {})
        direction = coords.get('direction', '↖')

        try:
            offset_x = 0
            offset_y = 0

            coord_type = coords.get('coord_type', 'abs')
            if coord_type == 'abs':
                x_str = coords.get('x_abs', '0')
                y_str = coords.get('y_abs', '0')
                offset_x = int(x_str) if x_str and x_str.strip() != '' else 0
                offset_y = int(y_str) if y_str and y_str.strip() != '' else 0
            elif coord_type == 'rel':
                x_rel_str = coords.get('x_rel', '0')
                y_rel_str = coords.get('y_rel', '0')
                if x_rel_str and x_rel_str.strip() != '':
                    offset_x = int(float(x_rel_str))
                if y_rel_str and y_rel_str.strip() != '':
                    offset_y = int(float(y_rel_str))

            direction_map = {
                '↖': (0, 0), '←': (0, 1), '↙': (0, 2),
                '↑': (1, 0), '→': (2, 1), '↗': (2, 0),
                '↓': (1, 2), '↘': (2, 2), '•': (1, 1),
                '↔': (1, 0), '↕': (0, 1)
            }

            pos_x, pos_y = direction_map.get(direction, (0, 0))

            if pos_x == 0:
                x = offset_x
            elif pos_x == 1:
                x = (self.screen_width - actual_width) // 2 + offset_x
            else:
                x = self.screen_width - actual_width - offset_x

            if pos_y == 0:
                y = offset_y
            elif pos_y == 1:
                y = (self.screen_height - actual_height) // 2 + offset_y
            else:
                y = self.screen_height - actual_height - offset_y

            x = max(0, min(x, self.screen_width - actual_width))
            y = max(0, min(y, self.screen_height - actual_height))

            return (x, y)

        except Exception:
            return None

    def get_window_life_time(self, note):
        """获取窗口寿命时间 - 支持"使用音符块时长"属性"""
        if 'cze_makers' not in note:
            return None

        cze = note['cze_makers']
        if 'window_life' not in cze:
            return None

        window_life = cze['window_life']
        if not window_life.get('enabled', False):
            return None

        # ===== 检查是否使用音符块时长 =====
        use_note_duration = window_life.get('use_note_duration', False)
        if use_note_duration:
            # 直接使用音符的时长（秒 -> 毫秒）
            duration_s = note.get('duration_s', 0)
            # 将秒转换为毫秒
            return duration_s * 1000

        try:
            value_str = window_life.get('value', '1000')
            unit = window_life.get('unit', 'ms')
            value = float(value_str)

            if unit == 'ms':
                return value
            elif unit == 's':
                return value * 1000
            elif unit == 'min':
                return value * 1000 * 60
            else:
                return value
        except Exception:
            return None

    def play_system_sound(self, window_type, custom_sound=None):
        """播放系统提示音，支持自定义声音"""
        if sys.platform != 'win32':
            return

        # 如果指定了自定义声音且为"none"，则不播放
        if custom_sound == "none":
            return

        # 确定实际使用的声音类型
        sound_type_key = window_type
        if custom_sound and custom_sound != "default":
            # 英文键名直接映射
            sound_map = {
                "info": "info",
                "warning": "warning",
                "error": "error",
                "question": "question"
            }
            if custom_sound in sound_map:
                sound_type_key = sound_map[custom_sound]
            else:
                # 如果无法映射，使用窗口类型
                sound_type_key = window_type

        try:
            sound_constants = {
                'info': winsound.MB_ICONASTERISK,
                'warning': winsound.MB_ICONEXCLAMATION,
                'error': winsound.MB_ICONHAND,
                'question': winsound.MB_ICONQUESTION,
                'image': winsound.MB_ICONASTERISK,
                'notice': winsound.MB_ICONASTERISK
            }

            system_aliases = {
                'info': "SystemAsterisk",
                'warning': "SystemExclamation",
                'error': "SystemHand",
                'question': "SystemQuestion",
                'image': "SystemAsterisk",
                'notice': "SystemNotification"
            }

            sound_alias = system_aliases.get(sound_type_key, "SystemAsterisk")
            sound_type = sound_constants.get(sound_type_key, winsound.MB_ICONASTERISK)

            try:
                winsound.PlaySound(sound_alias, winsound.SND_ALIAS | winsound.SND_ASYNC)
            except:
                try:
                    winsound.MessageBeep(sound_type)
                except:
                    try:
                        beep_freqs = {
                            'info': 1000, 'warning': 800,
                            'error': 600, 'question': 1200,
                            'image': 1000, 'notice': 1000
                        }
                        frequency = beep_freqs.get(sound_type_key, 1000)
                        winsound.Beep(frequency, 200)
                    except:
                        pass

        except Exception:
            pass

    def create_window_now(self, note):
        """创建弹窗窗口 - 使用QTimer确保在主线程中执行"""
        print(">>> create_window_now 被调用 <<<")

        # 使用QTimer.singleShot将任务放入主线程事件队列
        # 使用functools.partial来捕获参数，避免lambda问题
        from functools import partial
        QTimer.singleShot(0, partial(self._do_create_window, note))

    def _do_create_window(self, note):
        """实际创建窗口的方法（在主线程中执行）"""
        import threading
        print(f"  _do_create_window 在主线程中执行, 线程: {threading.current_thread().name}")

        if 'cze_makers' not in note:
            print("  错误: note中没有cze_makers")
            return

        # ===== 确保 duration_s 字段存在（用于"使用音符块时长"） =====
        if 'duration_s' not in note:
            note['duration_s'] = 0

        if self.prevent_new_windows:
            print("  阻止创建新窗口")
            return

        cze = note['cze_makers']
        title = cze.get('window_title', '')
        content = cze.get('window_content', '')
        window_type = cze.get('window_type', 'info')
        window_group = cze.get('window_group', '')
        window_life_ms = self.get_window_life_time(note)
        window_class = cze.get('window_class', '')
        # 读取自定义声音
        window_sound = cze.get('window_sound', 'default')

        # ===== 增加调试信息 =====
        print(
            f"  [调试] 窗口信息: title='{title}', type='{window_type}', group='{window_group}', class='{window_class}'")
        print(f"  [调试] 当前已注册的编组列表: {list(self.command_executor.window_groups.keys())}")

        # ===== 镜像克隆编组：源编组弹出窗口时触发跟随克隆 =====
        # 注意：克隆体本身（_is_mirror_clone=True）不触发，避免死循环
        if not note.get('_is_mirror_clone', False):
            try:
                self.command_executor._trigger_mirror_clone_followers(note)
            except Exception as _e:
                print(f"  [镜像克隆] 触发跟随克隆失败: {_e}")
        # ===== 新增：获取销毁模式并存储到窗口属性 =====
        destroy_mode = cze.get('window_class_destroy_mode', 'destroy')
        # 存储到窗口的 _class_destroy_mode 属性
        # 注意：这个属性会在窗口关闭时被读取
        print(f"  创建弹窗: '{title}', 类型: '{window_type}', 内容长度: {len(content)}")

        # 播放声音，传入自定义设置
        self.play_system_sound(window_type, custom_sound=window_sound)

        # ===== 检查是否有对应的调整图层需要激活 =====
        if window_class and self.adjust_layers:
            self._activate_adjust_layers_for_class(window_class)

        try:
            # ===== 阵列接管：为被接管的编组分配槽位（提前到最前，让所有类型都能用） =====
            array_slot_info = None
            if self.array_runtime.is_group_captured(window_group):
                _tmp_popup_id = f"__array_pending_{id(note)}_{time.time_ns()}"
                _slot_idx, _slot_point = self.array_runtime.allocate_slot(
                    window_group, _tmp_popup_id
                )
                if _slot_point:
                    array_slot_info = (_slot_idx, _slot_point, _tmp_popup_id)
                    print(f"  [阵列] 编组 '{window_group}' 被阵列接管，"
                          f"槽位={_slot_idx}, 绿点={_slot_point}")

            # ===== 模类框判断：支持多种格式 =====
            # 1. 中文 "模类框"
            # 2. 英文 "class"
            # 3. 英文 "UIclass"（从CZEmakers.py 映射来的）
            if window_type in ('class', '模类框', 'UIclass'):
                print("  模类框类型，启动模类窗口")
                # 获取过渡配置并传递给模类窗口
                transition_config = note.get('transition') if isinstance(note, dict) else None
                self.create_class_popup(cze, window_life_ms, window_class, window_group,
                                        transition_config, array_slot_info=array_slot_info)
                return

            if window_type == 'notice':
                print("  气泡/通知类型，调用系统通知")
                # notice 没有独立窗口，无法被阵列接管 → 若已分配槽位立刻释放
                if array_slot_info is not None:
                    _tmp_pid = array_slot_info[2]
                    self.array_runtime.release_slot(_tmp_pid)
                self.create_windows_notification(cze, window_life_ms, window_class)
                return

            if window_type == 'video':
                print("  视频框类型，启动Pygame播放器")
                self.create_video_popup(cze, window_life_ms, window_class, window_group,
                                        array_slot_info=array_slot_info)
                return

            # ===== 阵列接管（图片/常规弹窗用）：array_slot_info 已在函数开头算好 =====
            array_position_override = None
            if array_slot_info is not None:
                array_position_override = (array_slot_info[1], array_slot_info[2])

            position = None
            link_target_class = None
            if array_position_override is not None:
                # 阵列接管：先用绿点作为"左上角"占位，窗口创建后会把真实尺寸套进去重新对齐
                # 这里给窗口一个近似位置，等窗口 close 时会释放槽位
                position = array_position_override[0]
            elif 'window_position' in cze:
                position_info = cze['window_position']
                position = self.calculate_position(position_info)
                if position_info.get('type') == 'link':
                    link_info = position_info.get('link_window', {})
                    link_target_class = link_info.get('window_class', '') or link_info.get('window_name', '')
                    # ===== 关键修复：链接窗口不应该把自己也注册成被链接者的类名 =====
                    # 旧逻辑是 `if link_target_class and not window_class: window_class = link_target_class`，
                    # 这会导致所有"链接到母窗口"的窗口最终都被注册进 '母窗口' 类名桶里，
                    # 使得 '窗口类名' 模式的移动操作会误伤到这些本无类名的链接窗口
                    # 正确做法：链接只影响位置计算，不影响类名注册。类名必须由音符自己声明
                    self._pending_link_target_class = link_target_class
                else:
                    self._pending_link_target_class = None

            if window_type == 'image':
                print("  创建图片框...")
                # 获取过渡配置
                transition_config = note.get('transition') if isinstance(note, dict) else None
                popup = ImagePopup(
                    self, cze, title, window_life_ms,
                    window_class, window_group, position,
                    transition_config=transition_config
                )
                # ===== 记录链接目标 key，供"累加堆叠"使用 =====
                if popup is not None and link_target_class:
                    popup._link_target_key = link_target_class
                # ===== 阵列接管：回填真实弹窗信息 =====
                if array_slot_info is not None:
                    _slot_idx, _slot_point, _tmp_pid = array_slot_info
                    # 用窗口实际尺寸把"中心对绿点"修正为"左上角"
                    real_w = popup.target_width if hasattr(popup, 'target_width') else popup.width()
                    real_h = popup.target_height if hasattr(popup, 'target_height') else popup.height()
                    real_x = int(_slot_point[0] - real_w / 2)
                    real_y = int(_slot_point[1] - real_h / 2)
                    if popup.hollow_enabled if hasattr(popup, 'hollow_enabled') else False:
                        pass
                    else:
                        # 非镂空：补偿标题栏
                        try:
                            style = popup.style()
                            tb = style.pixelMetric(style.PM_TitleBarHeight) if style else 30
                            if tb <= 0:
                                tb = 30
                            real_y += tb
                        except Exception:
                            pass
                    popup.move(real_x, real_y)
                    popup.target_x = real_x
                    popup.target_y = real_y
                    # ===== 关键修复：同步更新 _target_x/_target_y =====
                    # RegularPopup.__init__ 在设置滑动/弹跳/弹性/展开动画时，
                    # 会把当时的 target_x/target_y 复制到 _target_x/_target_y；
                    # 而动画播放器优先读 _target_x/_target_y。我们外部覆盖了
                    # target_x/target_y，必须一起更新 _target_x/_target_y，
                    # 否则动画会把窗口拉回旧的 link 位置
                    popup._target_x = real_x
                    popup._target_y = real_y
                    # 把临时 popup_id 换成真实 id，重新登记
                    self.array_runtime.popup_slot_map.pop(_tmp_pid, None)
                    slots = self.array_runtime.slots.get(window_group)
                    if slots and 0 <= _slot_idx < len(slots) and slots[_slot_idx] == _tmp_pid:
                        slots[_slot_idx] = id(popup)
                    self.array_runtime.popup_slot_map[id(popup)] = (window_group, _slot_idx)
                    popup._array_group_name = window_group
                    popup._array_slot_index = _slot_idx
                    print(f"  [阵列] 图片框已对齐绿点: ({real_x}, {real_y})")
                # ===== 增加调试：打印注册后的编组列表 =====
                print(f"  [调试] 图片框创建后，编组列表: {list(self.command_executor.window_groups.keys())}")
                self.check_pending_animations(popup, window_class, window_group)
                # ===== 绑定窗口关闭事件，停用对应的调整图层 =====
                if window_class:
                    QTimer.singleShot(0, lambda: self._bind_adjust_layer_cleanup(popup, window_class))
                print(f"  图片框创建完成: {title}")
            else:
                print(f"  创建常规弹窗: {window_type}")
                # 获取过渡配置
                transition_config = note.get('transition') if isinstance(note, dict) else None
                popup = RegularPopup(
                    self, cze, content, window_type,
                    window_life_ms, window_class, window_group,
                    transition_config=transition_config
                )
                # ===== 记录链接目标 key，供"累加堆叠"使用 =====
                if popup is not None and link_target_class:
                    popup._link_target_key = link_target_class
                # ===== 阵列接管：回填真实弹窗信息 =====
                if array_slot_info is not None:
                    _slot_idx, _slot_point, _tmp_pid = array_slot_info
                    real_w = popup.width()
                    real_h = popup.height()
                    real_x = int(_slot_point[0] - real_w / 2)
                    real_y = int(_slot_point[1] - real_h / 2)
                    try:
                        style = popup.style()
                        tb = style.pixelMetric(style.PM_TitleBarHeight) if style else 30
                        if tb <= 0:
                            tb = 30
                        real_y += tb
                    except Exception:
                        pass
                    popup.move(real_x, real_y)
                    # ===== 关键修复：同步更新 _target_x/_target_y =====
                    popup._target_x = real_x
                    popup._target_y = real_y
                    self.array_runtime.popup_slot_map.pop(_tmp_pid, None)
                    slots = self.array_runtime.slots.get(window_group)
                    if slots and 0 <= _slot_idx < len(slots) and slots[_slot_idx] == _tmp_pid:
                        slots[_slot_idx] = id(popup)
                    self.array_runtime.popup_slot_map[id(popup)] = (window_group, _slot_idx)
                    popup._array_group_name = window_group
                    popup._array_slot_index = _slot_idx
                    print(f"  [阵列] 常规弹窗已对齐绿点: ({real_x}, {real_y})")
                # ===== 增加调试：打印注册后的编组列表 =====
                print(f"  [调试] 常规弹窗创建后，编组列表: {list(self.command_executor.window_groups.keys())}")
                # ===== PR 剪辑思维：检查并订阅已存在的动画轨道 =====
                self.check_pending_animations(popup, window_class, window_group)
                # ===== 绑定窗口关闭事件，停用对应的调整图层 =====
                if window_class:
                    QTimer.singleShot(0, lambda: self._bind_adjust_layer_cleanup(popup, window_class))
                print(f"  常规弹窗创建完成: {title}")

        except Exception as e:
            print(f"  创建窗口失败: {e}")
            import traceback
            traceback.print_exc()

    def check_pending_animations(self, popup, window_class, window_group):
        """检查并执行待处理的动画（PR 剪辑思维：优先订阅已存在的轨道）"""

        def check():
            # ===== 新增：窗口已被 deleteLater 删除后不要再访问其 C++ 对象 =====
            try:
                popup.x()
            except RuntimeError:
                return
            except Exception:
                return

            try:
                # ===== ① 先尝试订阅正在跑的动画轨道 =====
                subscribed = False
                track_runtime = getattr(self, 'animation_track_runtime', None)
                if track_runtime is not None:
                    try:
                        init_x = getattr(popup, '_original_target_x', popup.x())
                        init_y = getattr(popup, '_original_target_y', popup.y())
                        init_w = popup.width()
                        init_h = popup.height()

                        # 优先按 group 匹配，再按 class 匹配
                        if window_group:
                            if track_runtime.subscribe_window(
                                    popup, 'group', window_group,
                                    init_x, init_y, init_w, init_h):
                                subscribed = True
                                print(f"  [动画轨道] 窗口通过 group '{window_group}' 订阅成功")

                        if not subscribed and window_class:
                            if track_runtime.subscribe_window(
                                    popup, 'class', window_class,
                                    init_x, init_y, init_w, init_h):
                                subscribed = True
                                print(f"  [动画轨道] 窗口通过 class '{window_class}' 订阅成功")

                        # ===== ② 镜像克隆组：没匹配到直接轨道时，尝试订阅源组的轨道 =====
                        # 需求：镜像克隆组也应用被克隆编组的窗口位移动画，
                        #      除非有专属动画；若用户开启反转编排，动画也要正确反转
                        if not subscribed and window_group:
                            try:
                                _mirror_map = getattr(self.command_executor, '_mirror_clone_group_map', {}) or {}
                                _mirror_info = _mirror_map.get(window_group)
                            except Exception:
                                _mirror_info = None

                            if _mirror_info is not None:
                                _source_group = _mirror_info.get('source_group', '')
                                _rearrange = _mirror_info.get('rearrange', {}) or {}
                                if _rearrange.get('enabled', False):
                                    _mode = _rearrange.get('mode', 'original')
                                else:
                                    _mode = 'original'
                                _rev_h = _mode in ('horizontal_reverse', 'full_reverse')
                                _rev_v = _mode in ('vertical_reverse', 'full_reverse')

                                # 找源组的轨道（含刚结束、仍在保留期内的）
                                _source_track = None
                                try:
                                    _source_track = track_runtime.find_track('group', _source_group)
                                except Exception:
                                    _source_track = None

                                if _source_track is not None:
                                    try:
                                        if _source_track.is_finished():
                                            # 轨道已走完：直接把窗口放到最终位置
                                            _source_track.add_subscriber(
                                                popup, init_x, init_y, init_w, init_h,
                                                reverse_h=_rev_h, reverse_v=_rev_v
                                            )
                                            _source_track._sync_window(id(popup), t=1.0)
                                            _source_track.remove_subscriber(popup)
                                            subscribed = True
                                            print(f"  [镜像克隆] 源轨道已走完，窗口直接放到终点 (反转模式={_mode})")
                                        else:
                                            # 轨道进行中：订阅并对齐到当前时刻
                                            _source_track.add_subscriber(
                                                popup, init_x, init_y, init_w, init_h,
                                                reverse_h=_rev_h, reverse_v=_rev_v
                                            )
                                            _elapsed = time.time() - _source_track.start_time
                                            _t = _elapsed / _source_track.duration if _source_track.duration > 0 else 1.0
                                            _source_track._sync_window(id(popup), t=_t)
                                            subscribed = True
                                            print(f"  [镜像克隆] 窗口订阅源组 '{_source_group}' 的轨道 "
                                                  f"(反转模式={_mode}, 进度={_t*100:.1f}%)")
                                    except Exception as _e:
                                        print(f"  [镜像克隆] 订阅源轨道失败: {_e}")
                                        import traceback
                                        traceback.print_exc()
                    except Exception as _e:
                        print(f"  [动画轨道] 订阅尝试失败: {_e}")
                        import traceback
                        traceback.print_exc()

                if subscribed:
                    return  # 已由轨道接管位置，无需再走旧逻辑

                # ===== ② 没有可用轨道：回退到旧的 pending_animations 逻辑 =====
                with self.command_executor.animation_lock:
                    pending_animations = self.command_executor.pending_animations.copy()

                print(
                    f"  [调试] check_pending_animations: window_class='{window_class}', window_group='{window_group}'")
                print(f"  [调试] pending_animations: {pending_animations}")
                print(f"  [调试] 当前已注册编组: {list(self.command_executor.window_groups.keys())}")

                for anim_task in pending_animations:
                    target_code = anim_task['target_code']
                    target_name = anim_task['target_name']
                    animations = anim_task['animations']

                    is_match = False
                    if target_code == 'group' and window_group == target_name:
                        is_match = True
                        print(
                            f"  [调试] 匹配成功! target_code=group, window_group='{window_group}' == target_name='{target_name}'")
                    elif target_code == 'class' and window_class == target_name:
                        is_match = True
                        print(
                            f"  [调试] 匹配成功! target_code=class, window_class='{window_class}' == target_name='{target_name}'")

                    if is_match:
                        print(f"  [调试] 执行动画! 目标: {target_code}:{target_name}")
                        self.command_executor.animation_executor.execute_animations_for_window(
                            popup, animations
                        )
                        break
                    else:
                        print(
                            f"  [调试] 不匹配: target={target_code}:{target_name}, 当前窗口 group='{window_group}', class='{window_class}'")
            except Exception as e:
                print(f"检查待执行动画失败: {e}")
                import traceback
                traceback.print_exc()

        QTimer.singleShot(100, check)

    def create_windows_notification(self, cze, window_life_ms, window_class):
        """创建Windows系统通知"""
        title = cze.get('notice_title') or cze.get('window_title') or 'xxdz_itoc  ♪(^∇^*)'
        message = cze.get('notice_content', '')
        timeout = 5

        if window_life_ms:
            timeout = min(int(window_life_ms / 1000), 30)

        notice_icon = cze.get('notice_icon', 'none')
        icon_type = notice_icon if notice_icon in ('info', 'warning', 'error', 'question') else None
        icon_path = self.icon_paths.get(icon_type) if icon_type else None

        print(f"发送Windows系统通知: {message}")

        try:
            from windows_toasts import WindowsToaster, Toast, ToastDisplayImage, ToastImagePosition, ToastScenario
            from winrt.windows.ui.notifications import ToastNotificationManager

            toast_tag = "runCZE_notice_tag"
            toast_group = "runCZE_notice_group"

            try:
                ToastNotificationManager.history.remove(toast_tag, toast_group)
                print("  [通知] 已移除旧通知")
            except Exception:
                pass

            # 将通知的应用名替换为用户设置的自定义标题
            toaster = WindowsToaster(title)
            toast = Toast()
            # 只保留消息内容，因为标题已经在应用名位置了
            toast.text_fields = [message]
            toast.tag = toast_tag
            toast.group = toast_group
            # 根据图标类型设置场景
            scenario_map = {
                'info': ToastScenario.Default,
                'warning': ToastScenario.Reminder,
                'question': ToastScenario.Reminder,
                'error': ToastScenario.Important,
            }
            toast.scenario = scenario_map.get(icon_type, ToastScenario.Default)

            # 添加 ico 图标作为左侧 AppLogo
            if icon_path and os.path.exists(icon_path):
                try:
                    img = ToastDisplayImage.fromPath(
                        icon_path,
                        position=ToastImagePosition.AppLogo
                    )
                    toast.AddImage(img)
                except Exception as e:
                    print(f"  [通知] 加载图标失败: {icon_path} -> {e}")

            toaster.show_toast(toast)
            print("  [通知] 新通知已发送")
            return
        except ImportError:
            print("  [通知] 未安装 windows-toasts 或 winrt 库，回退到系统原生通知")
        except Exception as e:
            print(f"  [通知] windows-toasts 发送失败: {e}")

        if NOTIFICATION_AVAILABLE:
            try:
                notify_kwargs = dict(
                    title=title,
                    message=message,
                    app_name="小小电子xxdz_itoc",
                    timeout=timeout,
                )
                if icon_path and os.path.exists(icon_path):
                    notify_kwargs['app_icon'] = icon_path
                notification.notify(**notify_kwargs)
                return
            except Exception as e:
                print(f"plyer通知失败: {e}")

        try:
            from win10toast import ToastNotifier
            toaster = ToastNotifier()
            toaster.show_toast(
                title, message,
                duration=timeout, threaded=True,
                icon_path=icon_path if icon_path and os.path.exists(icon_path) else None
            )
            return
        except ImportError:
            pass
        except Exception as e:
            print(f"win10toast失败: {e}")

        try:
            import win32api
            import win32con
            mb_icon = {
                'info': win32con.MB_ICONINFORMATION,
                'warning': win32con.MB_ICONWARNING,
                'error': win32con.MB_ICONERROR,
                'question': win32con.MB_ICONQUESTION,
            }.get(icon_type, win32con.MB_ICONINFORMATION)
            win32api.MessageBox(0, message, title,
                                win32con.MB_OK | mb_icon | win32con.MB_SETFOREGROUND)
            return
        except:
            pass

        print(f"通知: {title} - {message}")

    def _check_video_player(self):
        """检查视频播放器进程状态"""
        video_classes = getattr(self, '_video_window_classes', {})
        for class_name, info in list(video_classes.items()):
            proc = info.get('process')
            if proc and proc.poll() is not None:
                print(f"  视频进程已关闭 (PID: {proc.pid}, class: {class_name})")
                # ===== 阵列：释放槽位 =====
                try:
                    if class_name in self.named_windows:
                        _ph = self.named_windows[class_name]
                        if getattr(_ph, '_array_group_name', None):
                            self.array_runtime.release_slot(id(_ph))
                            print(f"  [阵列] 视频框释放槽位: group={_ph._array_group_name}, "
                                  f"slot={getattr(_ph, '_array_slot_index', None)}")
                except Exception as _e:
                    print(f"  [阵列] 视频框释放槽位失败: {_e}")
                del video_classes[class_name]
                if class_name in self.named_windows:
                    del self.named_windows[class_name]

        if self.video_player_process and self.video_player_process.poll() is not None:
            print("视频播放器已关闭")
            if hasattr(self, '_video_log_file'):
                try:
                    self._video_log_file.close()
                except:
                    pass
            self.video_player_process = None
            if self.video_monitor_timer:
                self.video_monitor_timer.stop()
                self.video_monitor_timer = None

        if not video_classes and not self.video_player_process:
            for class_name in list(self.named_windows.keys()):
                if hasattr(self.named_windows[class_name], '_is_video_window'):
                    del self.named_windows[class_name]

    def find_video_file(self, video_path):
        """查找视频文件"""
        if os.path.exists(video_path):
            return video_path

        filename = os.path.basename(video_path)
        possible_paths = [
            os.path.join(os.path.dirname(__file__), "video", filename),
            os.path.join(os.getcwd(), "video", filename),
            os.path.join(os.path.dirname(__file__), filename),
            os.path.join(os.getcwd(), filename),
            filename
        ]

        for path in possible_paths:
            if os.path.exists(path):
                return path

        return None
    def preheat_video_player(self):
        """旧版 pygame 视频播放器预热逻辑已废弃

        现在视频播放全部走 mpv，不再需要预热 pygame 和 OpenCV
        保留这个方法名是为了兼容可能的旧调用，调用后直接返回
        """
        self.video_preheated = True

    def execute_command(self, command_str):
        """直接执行全局命令"""
        if self.command_executor:
            self.command_executor.execute_command(command_str)
        else:
            print(f"  command_executor 为 None！")

    def stop_video_player(self, include_audio=True):
        """停止视频播放器 - 使用 _video_window_classes 追踪所有视频进程

        include_audio=False 时不杀音频 mpv，避免"关闭所有弹窗"命令把背景音乐也停了
        """
        print(f"  stop_video_player 被调用 (include_audio={include_audio})")

        # ===== 阵列：释放视频窗口占用的槽位 =====
        video_classes = getattr(self, '_video_window_classes', {})
        for _vc_name in list(video_classes.keys()):
            try:
                if _vc_name in self.named_windows:
                    _ph = self.named_windows[_vc_name]
                    if getattr(_ph, '_array_group_name', None):
                        self.array_runtime.release_slot(id(_ph))
                        print(f"  [阵列] 视频框释放槽位: group={_ph._array_group_name}, "
                              f"slot={getattr(_ph, '_array_slot_index', None)}")
            except Exception as _e:
                print(f"  [阵列] 视频框释放槽位失败: {_e}")

        # ===== 脱壳模式支持 - 在关闭视频进程前保存几何信息 =====
        video_classes = getattr(self, '_video_window_classes', {})
        for class_name, info in list(video_classes.items()):
            hwnd = info.get('hwnd')
            if hwnd:
                try:
                    import ctypes
                    from ctypes import wintypes
                    user32 = ctypes.windll.user32
                    rect = wintypes.RECT()
                    if user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
                        x = rect.left
                        y = rect.top
                        w = rect.right - rect.left
                        h = rect.bottom - rect.top
                        destroy_mode = 'destroy'
                        if class_name in self.named_windows:
                            win_obj = self.named_windows[class_name]
                            if hasattr(win_obj, '_class_destroy_mode'):
                                destroy_mode = win_obj._class_destroy_mode
                        if destroy_mode == 'shell':
                            self._class_geometry_cache[class_name] = {
                                'x': x,
                                'y': y,
                                'width': w,
                                'height': h
                            }
                            print(f"  [脱壳] 视频窗口 '{class_name}' 几何信息已保存: ({x}, {y}) {w}x{h}")
                except Exception as e:
                    print(f"  [脱壳] 获取视频窗口几何信息失败: {e}")

        if video_classes:
            print(f"  找到 {len(video_classes)} 个视频窗口需要关闭")
            _procs_to_kill = []
            for class_name, info in list(video_classes.items()):
                proc = info.get('process')
                if proc:
                    if proc.poll() is None:
                        _procs_to_kill.append(proc)
                    else:
                        print(f"  视频进程已自行退出 (PID: {proc.pid})")
            video_classes.clear()
            if _procs_to_kill:
                import threading
                def _async_kill_videos(procs):
                    for proc in procs:
                        try:
                            proc.terminate()
                            proc.wait(timeout=0.5)
                        except Exception:
                            try:
                                proc.kill()
                            except Exception:
                                pass
                threading.Thread(target=_async_kill_videos, args=(_procs_to_kill,), daemon=True).start()
        else:
            print(f"  没有找到视频窗口记录")

        if self.video_player_process:
            if self.video_player_process.poll() is None:
                print(f"  正在派发后台终止主视频进程 PID: {self.video_player_process.pid}")
                _main_proc = self.video_player_process
                import threading
                def _async_kill_main(p):
                    try:
                        p.terminate()
                        p.wait(timeout=0.5)
                    except Exception:
                        try:
                            p.kill()
                        except Exception:
                            pass
                threading.Thread(target=_async_kill_main, args=(_main_proc,), daemon=True).start()
            else:
                print(f"  主视频进程已自行退出 (返回码: {self.video_player_process.poll()})")
            self.video_player_process = None

        # ===== 关键补充：停止音频 mpv 进程（否则"结束运行/重启运行"后音频仍在响） =====
        # include_audio=False 时跳过，避免"关闭所有弹窗"把背景音乐也停了
        if include_audio:
            try:
                _audio_proc = getattr(self, '_audio_mpv_process', None)
                if _audio_proc is not None:
                    if _audio_proc.poll() is None:
                        print(f"  正在派发后台终止音频 mpv 进程 PID: {_audio_proc.pid}")
                        import threading
                        def _async_kill_audio(p):
                            try:
                                p.terminate()
                                p.wait(timeout=0.5)
                            except Exception:
                                try:
                                    p.kill()
                                except Exception:
                                    pass
                        threading.Thread(target=_async_kill_audio, args=(_audio_proc,), daemon=True).start()
                    else:
                        print(f"  音频 mpv 已自行退出 (返回码: {_audio_proc.poll()})")
                    self._audio_mpv_process = None
                    self._audio_mpv_ipc_pipe = None
                self.audio_started = False
            except Exception as _e:
                print(f"  停止音频 mpv 失败: {_e}")
        else:
            print(f"  [音频] include_audio=False，保留背景音乐 mpv 不杀")

        # ===== 关键补充：停止 mpv 视频壁纸进程 =====
        try:
            _wp_timer = getattr(self, '_mpv_wallpaper_lifetime_timer', None)
            if _wp_timer is not None:
                try:
                    _wp_timer.stop()
                except Exception:
                    pass
                self._mpv_wallpaper_lifetime_timer = None

            _wp_proc = getattr(self, '_mpv_wallpaper_process', None)
            if _wp_proc is not None:
                if _wp_proc.poll() is None:
                    print(f"  正在派发后台终止 mpv 视频壁纸进程 PID: {_wp_proc.pid}")
                    import threading
                    def _async_kill_wp(p):
                        try:
                            p.terminate()
                            p.wait(timeout=0.5)
                        except Exception:
                            try:
                                p.kill()
                            except Exception:
                                pass
                    threading.Thread(target=_async_kill_wp, args=(_wp_proc,), daemon=True).start()
                else:
                    print(f"  mpv 视频壁纸已自行退出 (返回码: {_wp_proc.poll()})")
                self._mpv_wallpaper_process = None
        except Exception as _e:
            print(f"  停止 mpv 视频壁纸失败: {_e}")

        if self.video_monitor_timer:
            self.video_monitor_timer.stop()
            self.video_monitor_timer = None

        for class_name in list(self.named_windows.keys()):
            if hasattr(self.named_windows[class_name], '_is_video_window'):
                del self.named_windows[class_name]

        print(f"  视频播放器停止完成")

    def _find_mpv_exe(self):
        """查找 mpv 可执行文件，按当前系统位数优先匹配
        规则（优先级从高到低）：
          ① 当前系统位数对应的 mpv：
             - 64 位系统 → 优先 64 位 mpv
             - 32 位系统 → 优先 32 位 mpv
          ② 位数不匹配时，回退到另一个位数的 mpv（宁可跑起来，也不要找不到）
          ③ 只有一个 mpv 目录时 → 就用那个，不看位数
          ④ 都没有 → 返回 None
        "某目录是 32 位还是 64 位"的判断规则：
          - 路径含 x86_64 / amd64 / v3 / -x64 / _x64 / 64bit → 64 位
          - 路径含 i686 / x86 / -x32 / _x32 / 32bit → 32 位（x86_64 除外）
          - 都不含（比如就叫 mpv）→ 默认按 64 位处理（因为 64 位更常见）
        扫描的 base_dir（去重后按优先级排序）：
          - __file__ 所在目录（脚本模式）
          - sys.executable 所在目录（PyInstaller exe 模式）
          - 当前工作目录
          - PyInstaller 的 _MEIPASS（解包目录）
        每个 base_dir 都检查：
          - base_dir 自身是否直接放着 mpv.exe / mpv.com
          - base_dir 下面的一级子目录
        """
        # ===== 缓存命中：运行期 mpv 路径不会变，避免每次启动视频/音频/壁纸都扫盘 =====
        # 约定：'' 表示"查过但没找到"，非空字符串表示找到的路径
        cached = getattr(self, '_mpv_exe_cache', None)
        if cached is not None:
            return cached or None

        base_dirs = []

        # ① __file__ 所在目录
        try:
            base_dirs.append(os.path.dirname(os.path.abspath(__file__)))
        except Exception:
            pass

        # ② sys.executable 所在目录（PyInstaller 打包后是 exe 所在目录）
        try:
            base_dirs.append(os.path.dirname(os.path.abspath(sys.executable)))
        except Exception:
            pass

        # ③ 当前工作目录
        try:
            base_dirs.append(os.getcwd())
        except Exception:
            pass

        # ④ PyInstaller 解包目录
        try:
            _meipass = getattr(sys, '_MEIPASS', None)
            if _meipass:
                base_dirs.append(_meipass)
        except Exception:
            pass

        # 去重（保留首次出现顺序）
        seen = set()
        uniq_dirs = []
        for d in base_dirs:
            if not d:
                continue
            try:
                norm = os.path.normcase(os.path.normpath(d))
            except Exception:
                continue
            if norm in seen:
                continue
            seen.add(norm)
            uniq_dirs.append(d)

        def _pick_in_dir(d):
            """目录内直接查找 mpv.exe / mpv.com。返回完整路径或 None。"""
            exe = os.path.join(d, "mpv.exe")
            com = os.path.join(d, "mpv.com")
            if os.path.isfile(exe):
                return exe
            if os.path.isfile(com):
                return com
            return None

        def _dir_arch(src_dir):
            """判断某个 mpv 源目录属于哪个架构

            返回：
              '64' → 明确是 64 位
              '32' → 明确是 32 位
              '64' → 无架构关键字时也按 64 位处理（默认 64 位）
            """
            low = src_dir.lower()

            # 先看 64 位关键字
            if ("x86_64" in low) or ("amd64" in low) or ("v3" in low) \
                    or ("-x64" in low) or ("_x64" in low) or ("64bit" in low):
                return "64"

            # 再看 32 位关键字
            if ("i686" in low) or ("-x32" in low) or ("_x32" in low) or ("32bit" in low):
                return "32"
            # 单独出现的 x86（不能是 x86_64，上面已经排除）
            import re as _re
            if _re.search(r'(^|[^a-z0-9])x86([^_a-z0-9]|$)', low):
                return "32"
            # 单独的 "32" 也算（比如 mpv32、mpv-32）
            if _re.search(r'(^|[^0-9])32([^0-9]|$)', low):
                return "32"

            # 都不含 → 默认按 64 位处理
            return "64"

        # ===== 当前系统位数 =====
        try:
            is_64bit_system = (sys.maxsize > 2 ** 32)
        except Exception:
            is_64bit_system = True

        # ===== 收集所有候选 =====
        # 每个候选记成 (mpv_exe_path, 源目录)
        candidates = []
        seen_src = set()

        def _add_candidate(f_path, src_dir):
            key = os.path.normcase(os.path.normpath(src_dir))
            if key in seen_src:
                return
            seen_src.add(key)
            candidates.append((f_path, src_dir))

        for d in uniq_dirs:
            # 自身
            f_direct = _pick_in_dir(d)
            if f_direct:
                _add_candidate(f_direct, d)
            # 一级子目录
            try:
                for name in os.listdir(d):
                    sub = os.path.join(d, name)
                    if not os.path.isdir(sub):
                        continue
                    f_sub = _pick_in_dir(sub)
                    if f_sub:
                        _add_candidate(f_sub, sub)
            except Exception:
                continue

        if not candidates:
            self._mpv_exe_cache = ''
            return None

        # ===== 只有一个 mpv：直接用，不看位数 =====
        if len(candidates) == 1:
            self._mpv_exe_cache = candidates[0][0]
            return candidates[0][0]

        # ===== 多个 mpv：按系统位数优先挑 =====
        target_arch = "64" if is_64bit_system else "32"
        other_arch = "32" if is_64bit_system else "64"

        preferred = [c for c in candidates if _dir_arch(c[1]) == target_arch]
        fallback = [c for c in candidates if _dir_arch(c[1]) == other_arch]

        pool = preferred if preferred else fallback
        if not pool:
            pool = candidates

        # 同池内排序：
        #   ① base_dir 自身（父目录在 uniq_dirs 里）优先
        #   ② 优先 mpv.exe 而不是 mpv.com
        #   ③ 路径字典序，稳定
        def _is_direct(src_dir):
            for d in uniq_dirs:
                try:
                    if os.path.normcase(os.path.normpath(src_dir)) == \
                       os.path.normcase(os.path.normpath(d)):
                        return 0
                except Exception:
                    continue
            return 1

        def _score(item):
            f_path, src_dir = item
            return (
                _is_direct(src_dir),
                0 if f_path.lower().endswith("mpv.exe") else 1,
                f_path,
            )

        pool.sort(key=_score)
        self._mpv_exe_cache = pool[0][0]
        return pool[0][0]

    def _apply_mpv_video_window_styles(self, hwnd, show_in_taskbar, resizable,
                                        window_opacity, window_control_detail,
                                        custom_size_enabled=False,
                                        custom_width=0, custom_height=0,
                                        pos_x=0, pos_y=0):
        """给 mpv 视频窗口应用样式（透明度、任务栏、控制按钮、尺寸）"""
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32

            GWL_STYLE = -16
            GWL_EXSTYLE = -20
            WS_CAPTION = 0x00C00000
            WS_SYSMENU = 0x00080000
            WS_MAXIMIZEBOX = 0x00010000
            WS_MINIMIZEBOX = 0x00020000
            WS_THICKFRAME = 0x00040000
            WS_EX_TOOLWINDOW = 0x00000080
            WS_EX_APPWINDOW = 0x00040000
            WS_EX_LAYERED = 0x00080000
            SWP_NOSIZE = 0x0001
            SWP_NOMOVE = 0x0002
            SWP_NOZORDER = 0x0004
            SWP_NOACTIVATE = 0x0010
            SWP_FRAMECHANGED = 0x0020
            LWA_ALPHA = 0x00000002

            # ===== 1) 任务栏显示/隐藏 =====
            ex_style = user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE)
            if not show_in_taskbar:
                ex_style = (ex_style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW
                print(f"  [视频] 已隐藏任务栏图标")
            else:
                ex_style = (ex_style | WS_EX_APPWINDOW) & ~WS_EX_TOOLWINDOW
                print(f"  [视频] 已显示任务栏图标")
            user32.SetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE, ex_style)
            user32.SetWindowPos(wintypes.HWND(hwnd), None, 0, 0, 0, 0,
                                SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_FRAMECHANGED)

            # ===== 1.5) 窗口置顶 / 取消置顶（Win32 兜底，mpv 版本有差异时也能生效） =====
            try:
                _vtopmost = bool(window_control_detail.get("topmost", True))
                # HWND_TOPMOST = -1, HWND_NOTOPMOST = -2
                # 注意：64 位下必须用 c_void_p 承载负值伪句柄，
                #       否则 wintypes.HWND(-1) 在部分 ctypes 版本会抛 OverflowError
                _insert_val = -1 if _vtopmost else -2
                _insert_after = ctypes.c_void_p(_insert_val & 0xFFFFFFFFFFFFFFFF)
                _res = user32.SetWindowPos(
                    wintypes.HWND(hwnd),
                    ctypes.cast(_insert_after, wintypes.HWND),
                    0, 0, 0, 0,
                    SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
                )
                if _vtopmost:
                    print(f"  [视频] 已置顶窗口 (hwnd=0x{hwnd:08X}, res={_res})")
                else:
                    print(f"  [视频] 已取消置顶窗口 (hwnd=0x{hwnd:08X}, res={_res})")
            except Exception as _e:
                print(f"  [视频] 置顶/取消置顶失败: {_e}")

            # ===== 2) 透明度（完全照搬"第三方窗口透明度设置.py"的可用做法） =====
            # 关键点：
            #   ① 必须用 GetWindowLongPtrW / SetWindowLongPtrW（64位），
            #      GetWindowLongW / SetWindowLongW 在 64 位下可能静默失败，
            #      导致 WS_EX_LAYERED 根本没加上，这是之前不生效的根本原因
            #   ② alpha 参数用 ctypes.c_ubyte 类型
            #   ③ 显式声明 argtypes / restype，让 ctypes 正确调用
            #   ④ 只调 SetLayeredWindowAttributes 就行，
            #      不需要 SWP_FRAMECHANGED，也不需要 RedrawWindow

            # 声明 SetLayeredWindowAttributes 签名
            user32.SetLayeredWindowAttributes.argtypes = [
                wintypes.HWND, wintypes.DWORD, ctypes.c_ubyte, wintypes.DWORD
            ]
            user32.SetLayeredWindowAttributes.restype = wintypes.BOOL

            # 按位数选 Get/Set 函数
            if ctypes.sizeof(ctypes.c_void_p) == 8:
                _get_long = user32.GetWindowLongPtrW
                _set_long = user32.SetWindowLongPtrW
                _get_long.restype = ctypes.c_ssize_t
                _set_long.restype = ctypes.c_ssize_t
                _get_long.argtypes = [wintypes.HWND, ctypes.c_int]
                _set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
            else:
                _get_long = user32.GetWindowLongW
                _set_long = user32.SetWindowLongW
                _get_long.restype = ctypes.c_long
                _set_long.restype = ctypes.c_long
                _get_long.argtypes = [wintypes.HWND, ctypes.c_int]
                _set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]

            if window_opacity < 1.0:
                alpha_byte = max(0, min(255, int(255 * window_opacity)))

                # ① 确保 WS_EX_LAYERED（用 64 位版本）
                ex = int(_get_long(wintypes.HWND(hwnd), GWL_EXSTYLE))
                if not (ex & WS_EX_LAYERED):
                    _set_long(wintypes.HWND(hwnd), GWL_EXSTYLE, ex | WS_EX_LAYERED)

                # ② 设置整体 alpha（c_ubyte 类型）
                ok = user32.SetLayeredWindowAttributes(
                    wintypes.HWND(hwnd), 0, ctypes.c_ubyte(alpha_byte), LWA_ALPHA
                )
                print(f"  [视频] SetLayeredWindowAttributes 返回: {bool(ok)}")
                print(f"  [视频] 透明度已设置为: {window_opacity*100:.0f}% (alpha={alpha_byte})")
            else:
                # 100% 不透明：移除 WS_EX_LAYERED（用 64 位版本）
                ex = int(_get_long(wintypes.HWND(hwnd), GWL_EXSTYLE))
                if ex & WS_EX_LAYERED:
                    _set_long(wintypes.HWND(hwnd), GWL_EXSTYLE, ex & ~WS_EX_LAYERED)
                print(f"  [视频] 透明度为 100%，不启用 layered")

            # ===== 3) 控制按钮 & 可调整大小（含无边框窗口处理） =====
            style = user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_STYLE)
            modified = False

            # ===== 读取窗口样式（由 CZEmakers 的"样式钮 → 设置"决定） =====
            _window_style = window_control_detail.get('window_style', 'normal_fixed')
            _is_borderless = (_window_style == 'borderless')

            if _is_borderless:
                # 无边框视频：移除全部标题栏相关样式位
                style &= ~(WS_CAPTION | WS_THICKFRAME | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX)
                modified = True
                print(f"  [视频] 无边框模式：已移除全部标题栏相关样式位")
            else:
                # 普通边框 / 工具窗：按 close / maximize / minimize 配参裁剪
                close_btn = window_control_detail.get('close', True)
                maximize_btn = window_control_detail.get('maximize', False)
                minimize_btn = window_control_detail.get('minimize', False)

                if not close_btn:
                    style &= ~WS_SYSMENU
                    modified = True
                    print(f"  [视频] 已移除关闭按钮")
                if not maximize_btn:
                    style &= ~WS_MAXIMIZEBOX
                    modified = True
                    print(f"  [视频] 已移除最大化按钮")
                if not minimize_btn:
                    style &= ~WS_MINIMIZEBOX
                    modified = True
                    print(f"  [视频] 已移除最小化按钮")
                if not resizable:
                    style &= ~WS_THICKFRAME
                    modified = True
                    print(f"  [视频] 已禁止调整窗口大小")

            if modified:
                user32.SetWindowLongW(wintypes.HWND(hwnd), GWL_STYLE, style)
                user32.SetWindowPos(wintypes.HWND(hwnd), None, 0, 0, 0, 0,
                                    SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_FRAMECHANGED)

            # ===== 4) 自定义尺寸（精确设置） =====
            if custom_size_enabled and custom_width > 0 and custom_height > 0:
                user32.MoveWindow(wintypes.HWND(hwnd), int(pos_x), int(pos_y),
                                  int(custom_width), int(custom_height), True)
                print(f"  [视频] 已强制窗口尺寸: {custom_width}x{custom_height} 位置: ({pos_x}, {pos_y})")

            print(f"  [视频] 窗口样式已应用完毕")
        except Exception as e:
            print(f"  [视频] 应用窗口样式失败: {e}")
            import traceback
            traceback.print_exc()

    def create_video_popup(self, cze, window_life_ms, window_class, window_group, array_slot_info=None):
        """创建视频弹窗（使用 mpv 播放器）"""
        video_path = cze.get('video_path', '')
        if not video_path:
            print("  错误: 未指定视频路径")
            return

        actual_path = self.find_video_file(video_path)
        if not actual_path:
            print(f"  错误: 视频文件未找到: {video_path}")
            return

        # 关掉上一个视频（如果还在跑）
        if self.video_player_process and self.video_player_process.poll() is None:
            try:
                self.video_player_process.terminate()
                self.video_player_process.wait(timeout=1)
            except Exception:
                try:
                    self.video_player_process.kill()
                except Exception:
                    pass
            self.video_player_process = None

        print(f"  启动视频播放器 (mpv): {actual_path}")

        # ===== 读取窗口配置 =====
        window_control_detail = cze.get('window_control_detail', {})
        show_in_taskbar = cze.get('show_in_taskbar', True)
        resizable = cze.get('resizable', False)
        window_opacity_str = cze.get('window_opacity', '100')
        try:
            window_opacity = float(window_opacity_str) / 100.0
            window_opacity = max(0.0, min(1.0, window_opacity))
        except Exception:
            window_opacity = 1.0

        window_position = cze.get('window_position', None)
        pos_x = None
        pos_y = None
        window_width = 800
        window_height = 630
        # ===== 提取链接目标 key（用于"链式堆叠"） =====
        _video_link_target_class = None

        if window_position:
            position = self.calculate_position(window_position)
            if position:
                pos_x = int(float(position[0]))
                pos_y = int(float(position[1]))
                print(f"  视频窗口位置: ({pos_x}, {pos_y})")
            else:
                screen = QApplication.primaryScreen()
                if screen:
                    screen_rect = screen.availableGeometry()
                    pos_x = (screen_rect.width() - window_width) // 2
                    pos_y = (screen_rect.height() - window_height) // 2

            # ===== 如果位置类型是 link，记录链接目标 key =====
            if isinstance(window_position, dict) and window_position.get('type') == 'link':
                _link_info = window_position.get('link_window', {}) or {}
                _video_link_target_class = (
                    _link_info.get('window_class', '')
                    or _link_info.get('window_name', '')
                )
                print(f"  [视频链接] 链接目标 key = '{_video_link_target_class}'")
        else:
            screen = QApplication.primaryScreen()
            if screen:
                screen_rect = screen.availableGeometry()
                pos_x = (screen_rect.width() - window_width) // 2
                pos_y = (screen_rect.height() - window_height) // 2

        if pos_x is None or pos_y is None:
            pos_x = 0
            pos_y = 0

        pos_x = int(pos_x)
        pos_y = int(pos_y)

        window_title = cze.get('window_title', '视频播放器')

        video_custom_enabled = cze.get('custom_size_enabled', False)
        video_scale_percent = cze.get('video_scale_percent', 100)
        video_custom_width = cze.get('custom_width', 0)
        video_custom_height = cze.get('custom_height', 0)
        print(f"  [视频调试] custom_size_enabled = {video_custom_enabled}")
        print(f"  [视频调试] custom_width = {video_custom_width}")
        print(f"  [视频调试] custom_height = {video_custom_height}")
        print(f"  [视频调试] scale_percent = {video_scale_percent}")

        # ===== 查找 mpv 可执行文件 =====
        mpv_path = self._find_mpv_exe()
        if not mpv_path:
            print("  错误: 找不到 mpv 可执行文件")
            print("  请到 shinchiro 的 SourceForge 下载 mpv，")
            print("  解压后把整个文件夹放到 runCZE\\ 目录下。")
            return

        # ===== 构建 mpv 命令 =====
        import random as _rnd
        pipe_name = f"itoc_video_{os.getpid()}_{_rnd.randint(1000, 9999)}"
        self._video_mpv_ipc_pipe = pipe_name

        # ===== 计算窗口尺寸 =====
        if video_custom_enabled and video_custom_width > 0 and video_custom_height > 0:
            win_w = int(video_custom_width)
            win_h = int(video_custom_height)
            print(f"  [视频] 使用自定义尺寸: {win_w}x{win_h}")
        elif video_custom_enabled and video_scale_percent != 100:
            win_w = 800
            win_h = 600
            print(f"  [视频] 使用缩放百分比 {video_scale_percent}% (默认 800x600)")
        else:
            win_w = 800
            win_h = 600
            print(f"  [视频] 使用自动尺寸 800x600")

        # ===== 阵列接管：用绿点覆盖位置 =====
        if array_slot_info is not None:
            _slot_idx, _slot_point, _tmp_pid = array_slot_info
            _real_x = int(_slot_point[0] - win_w / 2)
            _real_y = int(_slot_point[1] - win_h / 2)
            pos_x = _real_x
            pos_y = _real_y
            print(f"  [阵列] 视频框已对齐绿点: ({_real_x}, {_real_y}) 尺寸 {win_w}x{win_h}")

        # ===== 新增：link 类型用视频真实尺寸重算一次位置（阵列优先，占位则跳过）=====
        if array_slot_info is None and isinstance(window_position, dict) and window_position.get('type') == 'link':
            _relink_pos = self.calculate_position(window_position, actual_size=(win_w, win_h))
            if _relink_pos:
                pos_x = int(_relink_pos[0])
                pos_y = int(_relink_pos[1])
                print(f"  [视频链接] 用真实尺寸 {win_w}x{win_h} 重算位置: ({pos_x}, {pos_y})")

        # 保存目标尺寸和位置，供 window_animation 使用
        # 尺寸：mpv 用 --geometry=WxH 严格设置窗口大小
        # 位置：--geometry 指定的是"内容区"位置，GetWindowRect 读的是"整个窗口"
        #       位置，两者差边框偏移量，动画起点要用保存值才不闪
        self._video_target_size = (int(win_w), int(win_h))
        self._video_target_pos = (int(pos_x), int(pos_y))
        geometry_str = f"{win_w}x{win_h}+{pos_x}+{pos_y}"
        print(f"  [视频] --geometry = {geometry_str}")
        print(f"  [视频] 目标位置已保存: {self._video_target_pos}")
        print(f"  [视频] 目标尺寸已保存: {self._video_target_size}")

        # 读取视频音量 / 静音配置
        video_volume = cze.get('video_volume', 100)
        video_muted = cze.get('video_muted', False)
        try:
            video_volume = int(video_volume)
            video_volume = max(0, min(100, video_volume))
        except Exception:
            video_volume = 100
        if video_muted:
            video_volume = 0
        print(f"  [视频] 音量: {video_volume}%, 静音={video_muted}")

        # ===== 强制 mpv 使用 OpenGL(WGL) 后端 =====
        # 说明：
        #   ① mpv 默认用 D3D11 Flip 模型渲染，会绕过 Win32 分层合成，
        #      导致外部 SetLayeredWindowAttributes 设的透明度被忽略
        #   ② 改成 OpenGL(WGL) 后端后，mpv 窗口是标准 GDI 窗口，
        #      SetLayeredWindowAttributes 就能正常生效
        #   ③ 注意：不要加 --window-transparency，那个参数在你这个
        #      mpv 版本（2026年8月）已经被移除，加了会秒退
        #      --d3d11-flip=no 同样已被移除
        # ===== 读取窗口置顶配置（默认置顶，保持旧工程兼容） =====
        _video_topmost = bool(window_control_detail.get("topmost", True))
        # mpv 官方标志写法：置顶用 --ontop，取消置顶用 --no-ontop
        # （--ontop=yes / --ontop=no 在某些 mpv 版本上会被忽略，导致置顶失效）
        _video_ontop_arg = "--ontop" if _video_topmost else "--no-ontop"
        # ===== 窗口样式：无边框模式下必须用 mpv 原生的 --no-border =====
        # 说明：光靠事后 SetWindowLongW 移除 WS_CAPTION 在 OpenGL 后端 + DWM
        #       组合下不够，DWM 仍会画一层细边框。用 mpv 自己的 --no-border
        #       让它在创建窗口时就走无边框路径，最可靠
        _video_window_style = window_control_detail.get("window_style", "normal_fixed")
        if _video_window_style == 'borderless':
            _video_border_arg = "--no-border"
        elif _video_window_style == 'tool_fixed':
            # 视频框禁用了工具窗，理论上到不了这里；保险起见回退到普通边框
            _video_border_arg = "--border"
        else:
            _video_border_arg = "--border"
        print(f"  [视频置顶] topmost={_video_topmost}, mpv 参数={_video_ontop_arg}")
        print(f"  [视频样式] window_style={_video_window_style}, mpv 参数={_video_border_arg}")

        mpv_cmd = [
            mpv_path,
            "--force-window=yes",
            "--keep-open=yes",
            "--no-osc",
            "--no-input-default-bindings",
            "--no-input-cursor",
            "--cursor-autohide=no",
            "--hwdec=auto",
            "--loop=inf",
            # --no-keepaspect-window：严格按 --geometry 的宽高设置窗口
            "--no-keepaspect-window",
            # ===== 新增：强制走 OpenGL(WGL) 后端，绕开 D3D11 Flip =====
            "--gpu-api=opengl",
            "--gpu-context=win",
            # ===== 窗口置顶：由 CZEmakers 的"窗口置顶"复选框决定 =====
            _video_ontop_arg,
            # ===== 窗口边框：由 CZEmakers 的"窗口样式"决定 =====
            _video_border_arg,
            f"--volume={video_volume}",
            f"--title={window_title}",
            f"--geometry={geometry_str}",
            "--msg-level=all=info",
            f"--input-ipc-server=\\\\.\\pipe\\{pipe_name}",
            actual_path,
        ]

        print(f"  [视频] 启动 mpv: {' '.join(mpv_cmd)}")

        try:
            creationflags = 0
            if sys.platform == 'win32':
                creationflags = subprocess.CREATE_NO_WINDOW

            # 日志文件
            log_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
            if not os.path.exists(log_dir):
                os.makedirs(log_dir)
            log_file_path = os.path.join(log_dir, f"video_player_mpv_{int(time.time())}.log")
            log_file = open(log_file_path, 'w', encoding='utf-8')
            print(f"  日志文件: {log_file_path}")

            self.video_player_process = subprocess.Popen(
                mpv_cmd,
                creationflags=creationflags,
                shell=False,
                stdout=log_file,
                stderr=log_file,
            )
            self._video_log_file = log_file

            print(f"  【对了】 mpv 播放器已启动: {os.path.basename(actual_path)} "
                  f"位置: ({pos_x}, {pos_y}) PID: {self.video_player_process.pid}")

            # 注册到 video_window_classes
            # ===== 关键修复 =====
            # 即使 window_class 为空，也必须注册并启动 get_video_hwnd 线程，
            # 否则后面那段"等待窗口 + 应用透明度样式"的代码永远不会执行
            # 所以这里用一个虚拟 key（__video_noclass_<pid>）代替空 class
            if not hasattr(self, '_video_window_classes'):
                self._video_window_classes = {}
            _reg_class = window_class if window_class else f"__video_noclass_{self.video_player_process.pid if self.video_player_process else 'x'}"
            if True:
                current_process = self.video_player_process
                self._video_window_classes[_reg_class] = {
                    'process': current_process,
                    'path': actual_path,
                    'pid': current_process.pid if current_process else None,
                    'hwnd': None
                }
                print(f"  已注册视频窗口: '{_reg_class}' (PID: {current_process.pid})")

                current_pid = current_process.pid

                class VideoPlaceholder:
                    _is_video_window = True
                    _video_class = window_class
                    _player = None
                    _pid = None

                    def __init__(self, player_ref, class_name, pid):
                        self._player = player_ref
                        self._class_name = class_name
                        self._pid = pid
                        if player_ref:
                            self._proc = player_ref.video_player_process
                        # 视频框无边框，标记 hollow_enabled 让阵列计算不补偿标题栏
                        self.hollow_enabled = True

                    def close(self):
                        if self._player:
                            self._player.stop_video_player()

                    # ===== Qt 兼容接口：让阵列变换 / 链接位置计算能识别视频框 =====
                    def _get_hwnd(self):
                        """从 _video_window_classes 里取当前视频窗口的 HWND"""
                        try:
                            if self._player is None:
                                return None
                            vcs = getattr(self._player, '_video_window_classes', {})
                            for _info in vcs.values():
                                _h = _info.get('hwnd')
                                if _h:
                                    return _h
                        except Exception:
                            pass
                        return None

                    def isVisible(self):
                        try:
                            hwnd = self._get_hwnd()
                            if not hwnd:
                                return False
                            import ctypes
                            from ctypes import wintypes
                            return bool(ctypes.windll.user32.IsWindow(wintypes.HWND(hwnd)))
                        except Exception:
                            return False

                    def x(self):
                        try:
                            hwnd = self._get_hwnd()
                            if not hwnd:
                                return 0
                            import ctypes
                            from ctypes import wintypes
                            rect = wintypes.RECT()
                            ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
                            return rect.left
                        except Exception:
                            return 0

                    def y(self):
                        try:
                            hwnd = self._get_hwnd()
                            if not hwnd:
                                return 0
                            import ctypes
                            from ctypes import wintypes
                            rect = wintypes.RECT()
                            ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
                            return rect.top
                        except Exception:
                            return 0

                    def width(self):
                        try:
                            hwnd = self._get_hwnd()
                            if not hwnd:
                                return 0
                            import ctypes
                            from ctypes import wintypes
                            rect = wintypes.RECT()
                            ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
                            return rect.right - rect.left
                        except Exception:
                            return 0

                    def height(self):
                        try:
                            hwnd = self._get_hwnd()
                            if not hwnd:
                                return 0
                            import ctypes
                            from ctypes import wintypes
                            rect = wintypes.RECT()
                            ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
                            return rect.bottom - rect.top
                        except Exception:
                            return 0

                    def move(self, x, y):
                        """移动到 (x, y)（左上角像素）——只改位置，不改尺寸，也不改 z 序"""
                        try:
                            hwnd = self._get_hwnd()
                            if not hwnd:
                                return
                            import ctypes
                            from ctypes import wintypes
                            user32 = ctypes.windll.user32
                            SWP_NOSIZE = 0x0001
                            SWP_NOZORDER = 0x0004
                            SWP_NOACTIVATE = 0x0010
                            user32.SetWindowPos(
                                wintypes.HWND(hwnd), None,
                                int(x), int(y), 0, 0,
                                SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE
                            )
                        except Exception as _e:
                            print(f"  [视频占位符] move 失败: {_e}")

                    def __getattr__(self, name):
                        if name == '_class_destroy_mode':
                            return 'destroy'
                        if name == '_is_closing':
                            return False
                        raise AttributeError(name)

                class_placeholder = VideoPlaceholder(self, window_class, current_pid)
                destroy_mode = cze.get('window_class_destroy_mode', 'destroy')
                class_placeholder._class_destroy_mode = destroy_mode
                # ===== 挂上链接目标 key，让视频框也能作为链式堆叠的前一个基准 =====
                if _video_link_target_class:
                    class_placeholder._link_target_key = _video_link_target_class
                    print(f"  [视频链接] 已挂上 _link_target_key='{_video_link_target_class}'")
                # ===== 关键修复：视频框也标记目标透明度（供后续统一读取） =====
                try:
                    _vop = float(cze.get('window_opacity', '100')) / 100.0
                    _vop = max(0.0, min(1.0, _vop))
                except Exception:
                    _vop = 1.0
                class_placeholder.target_opacity = _vop
                # ===== 阵列：登记槽位到 placeholder =====
                if array_slot_info is not None:
                    _sid, _spoint, _tmp_pid = array_slot_info
                    self.array_runtime.popup_slot_map.pop(_tmp_pid, None)
                    _real_pid = id(class_placeholder)
                    slots = self.array_runtime.slots.get(window_group)
                    if slots and 0 <= _sid < len(slots) and slots[_sid] == _tmp_pid:
                        slots[_sid] = _real_pid
                    self.array_runtime.popup_slot_map[_real_pid] = (window_group, _sid)
                    class_placeholder._array_group_name = window_group
                    class_placeholder._array_slot_index = _sid
                if window_class:
                    self.named_windows[window_class] = class_placeholder
                if window_group:
                    self.command_executor.register_window_group(class_placeholder, window_group)
                if window_class:
                    self.command_executor.register_window_class(class_placeholder, window_class)
                print(f"  已在 named_windows 中注册: '{window_class}' (PID: {current_pid}) 销毁模式: {destroy_mode}")

                # 等待窗口出现 + 应用样式 + 保存几何
                def get_video_hwnd():
                    import win32gui
                    import win32process
                    import win32api
                    import win32con

                    print(f"  [视频] 开始查找窗口句柄: PID={current_pid}, title='{window_title}'")

                    # 从 3 秒（150×20ms）放宽到 6 秒（300×20ms），
                    # 给 mpv 首帧解析留更多时间（大视频/慢磁盘容易超时）
                    for attempt in range(300):
                        pid_hits = []
                        title_hits = []
                        proc_hits = []

                        def enum_callback(hwnd, _lparam):
                            try:
                                # 只看顶层窗口（有父窗口的一律跳过，避免误抓 mpv 内部辅助窗口）
                                try:
                                    if win32gui.GetParent(hwnd) != 0:
                                        return True
                                except Exception:
                                    pass

                                try:
                                    title = win32gui.GetWindowText(hwnd)
                                except Exception:
                                    title = ""

                                try:
                                    _, pid = win32process.GetWindowThreadProcessId(hwnd)
                                except Exception:
                                    pid = -1

                                # 策略1：PID 精确匹配（最可靠）
                                if pid == current_pid:
                                    pid_hits.append(hwnd)
                                    return True

                                # 策略2：标题精确匹配
                                if window_title and title == window_title:
                                    title_hits.append(hwnd)
                                    return True

                                # 策略3：进程名兜底（mpv 可能 fork 出子进程）
                                try:
                                    _hproc = win32api.OpenProcess(
                                        win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ,
                                        False, pid
                                    )
                                    if _hproc:
                                        try:
                                            _exe = win32process.GetModuleFileNameEx(_hproc, 0)
                                            if _exe and 'mpv' in _exe.lower():
                                                proc_hits.append(hwnd)
                                        finally:
                                            win32api.CloseHandle(_hproc)
                                except Exception:
                                    pass
                            except Exception:
                                pass
                            return True

                        try:
                            win32gui.EnumWindows(enum_callback, None)
                        except Exception as _e:
                            print(f"  [视频] EnumWindows 失败: {_e}")

                        # 优先级：PID匹配 > 标题匹配 > 进程名匹配
                        hwnds = pid_hits or title_hits or proc_hits
                        if hwnds:
                            hwnd = hwnds[0]
                            print(f"  [视频] 第 {attempt + 1} 次尝试命中句柄: 0x{hwnd:08X} "
                                  f"(PID匹配={bool(pid_hits)}, 标题匹配={bool(title_hits)}, "
                                  f"进程名匹配={bool(proc_hits)})")
                            self._video_window_classes[_reg_class]['hwnd'] = hwnd
                            print(f"  获取到视频窗口句柄: {hwnd} (PID: {current_pid})")

                            # 立刻应用一次样式（不再等 600ms）；
                            # 再在 300ms / 800ms / 1500ms 各补一次，
                            # 因为 mpv 在视频真正开始播放后可能会重建窗口
                            print(f"  [视频] 准备应用样式: window_opacity={window_opacity}, hwnd={hwnd}")
                            def _apply_styles_delayed(hwnd_=hwnd):
                                try:
                                    print(f"  [视频] 开始应用样式 (hwnd={hwnd_}, window_opacity={window_opacity})")
                                    self._apply_mpv_video_window_styles(
                                        hwnd_, show_in_taskbar, resizable,
                                        window_opacity, window_control_detail,
                                        video_custom_enabled,
                                        video_custom_width, video_custom_height,
                                        pos_x, pos_y
                                    )
                                    print(f"  [视频] 样式应用完成")

                                    # ===== 持久透明度维护定时器（用 64 位函数） =====
                                    # 有些 mpv 版本在视频真正开始播放后会重建窗口，
                                    # 导致之前设置的 WS_EX_LAYERED 丢失。这里每 500ms
                                    # 重设一次透明度，直到窗口关闭
                                    # 注意：必须用 GetWindowLongPtrW/SetWindowLongPtrW，
                                    #       用 32 位版本会静默失败
                                    if window_opacity < 1.0:
                                        import ctypes as _ct
                                        from ctypes import wintypes as _wt
                                        _u32 = _ct.windll.user32
                                        _GWL_EXSTYLE = -20
                                        _WS_EX_LAYERED = 0x00080000
                                        _LWA_ALPHA = 0x00000002

                                        _u32.SetLayeredWindowAttributes.argtypes = [
                                            _wt.HWND, _wt.DWORD, _ct.c_ubyte, _wt.DWORD
                                        ]
                                        _u32.SetLayeredWindowAttributes.restype = _wt.BOOL

                                        if _ct.sizeof(_ct.c_void_p) == 8:
                                            _glp = _u32.GetWindowLongPtrW
                                            _slp = _u32.SetWindowLongPtrW
                                            _glp.restype = _ct.c_ssize_t
                                            _slp.restype = _ct.c_ssize_t
                                            _glp.argtypes = [_wt.HWND, _ct.c_int]
                                            _slp.argtypes = [_wt.HWND, _ct.c_int, _ct.c_ssize_t]
                                        else:
                                            _glp = _u32.GetWindowLongW
                                            _slp = _u32.SetWindowLongW
                                            _glp.restype = _ct.c_long
                                            _slp.restype = _ct.c_long
                                            _glp.argtypes = [_wt.HWND, _ct.c_int]
                                            _slp.argtypes = [_wt.HWND, _ct.c_int, _ct.c_long]

                                        def _maintain_opacity():
                                            try:
                                                # 窗口已不存在 → 停止维护
                                                if not _u32.IsWindow(_wt.HWND(hwnd_)):
                                                    return
                                                cur_style = int(_glp(_wt.HWND(hwnd_), _GWL_EXSTYLE))
                                                if not (cur_style & _WS_EX_LAYERED):
                                                    _slp(
                                                        _wt.HWND(hwnd_),
                                                        _GWL_EXSTYLE,
                                                        cur_style | _WS_EX_LAYERED
                                                    )
                                                alpha_b = max(0, min(255, int(255 * window_opacity)))
                                                _u32.SetLayeredWindowAttributes(
                                                    _wt.HWND(hwnd_), 0, _ct.c_ubyte(alpha_b), _LWA_ALPHA
                                                )
                                            except Exception:
                                                pass
                                            # 500ms 后再检查一次
                                            QTimer.singleShot(500, _maintain_opacity)

                                        QTimer.singleShot(500, _maintain_opacity)

                                    def _refresh_geometry_cache():
                                        try:
                                            import ctypes
                                            from ctypes import wintypes
                                            user32 = ctypes.windll.user32
                                            rect = wintypes.RECT()
                                            if user32.GetWindowRect(wintypes.HWND(hwnd_), ctypes.byref(rect)):
                                                x = rect.left
                                                y = rect.top
                                                w = rect.right - rect.left
                                                h = rect.bottom - rect.top
                                                print(f"  [视频] 延迟后真实窗口几何: ({x}, {y}) {w}x{h}")
                                                if destroy_mode == 'shell' and window_class:
                                                    self._class_geometry_cache[window_class] = {
                                                        'x': x, 'y': y, 'width': w, 'height': h
                                                    }
                                        except Exception as e:
                                            print(f"  [视频] 刷新几何缓存失败: {e}")
                                    QTimer.singleShot(300, _refresh_geometry_cache)
                                except Exception as e:
                                    print(f"  [视频] 延迟应用样式失败: {e}")
                            # 立即应用一次（不延迟）
                            _apply_styles_delayed()
                            # 再补 4 次，防止 mpv 重建窗口把样式和置顶丢掉
                            # 说明：这里运行在子线程 get_video_hwnd() 里，
                            #       QTimer.singleShot 需要主线程事件循环才可靠，
                            #       改用子线程 sleep + 直接调用，确保 4 次重试真正执行
                            _retry_delays = (300, 800, 1500, 2500)
                            _last_ms = 0
                            for _delay_ms in _retry_delays:
                                _sleep_s = max(0.0, (_delay_ms - _last_ms) / 1000.0)
                                if _sleep_s > 0:
                                    time.sleep(_sleep_s)
                                _last_ms = _delay_ms
                                _apply_styles_delayed()

                            # 保存脱壳几何信息
                            try:
                                import ctypes
                                from ctypes import wintypes
                                user32 = ctypes.windll.user32
                                rect = wintypes.RECT()
                                if user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
                                    x = rect.left
                                    y = rect.top
                                    w = rect.right - rect.left
                                    h = rect.bottom - rect.top
                                    if destroy_mode == 'shell' and window_class:
                                        self._class_geometry_cache[window_class] = {
                                            'x': x, 'y': y, 'width': w, 'height': h
                                        }
                                        print(f"  [脱壳] 视频窗口 '{window_class}' 几何信息已保存: ({x}, {y}) {w}x{h}")
                            except Exception as e:
                                print(f"  [脱壳] 保存视频几何信息失败: {e}")

                            # 重试待处理动画
                            try:
                                with self.command_executor.animation_lock:
                                    pending = self.command_executor.pending_animations.copy()
                                for anim_task in pending:
                                    target_code = anim_task.get('target_code')
                                    target_name = anim_task.get('target_name')
                                    animations = anim_task.get('animations', [])
                                    if (target_code == 'group' and target_name == window_group) or \
                                            (target_code == 'class' and target_name == window_class):
                                        print(f"  [重试动画] 为 {target_code}:{target_name} 重试 {len(animations)} 个动画")
                                        self.command_executor.animation_executor.execute_animations_for_target(
                                            target_code, target_name, animations
                                        )
                                        with self.command_executor.animation_lock:
                                            if anim_task in self.command_executor.pending_animations:
                                                self.command_executor.pending_animations.remove(anim_task)
                                        break
                            except Exception as e:
                                print(f"  [重试动画] 失败: {e}")
                            return
                        time.sleep(0.02)
                    print(f"  警告: 未能获取视频窗口句柄 (PID: {current_pid})")

                threading.Thread(target=get_video_hwnd, daemon=True).start()

            # 生命周期自动关闭
            if window_life_ms and window_life_ms > 0:
                _proc_to_close = self.video_player_process

                def _close_after_life():
                    try:
                        if _proc_to_close and _proc_to_close.poll() is None:
                            print(f"  [视频] 寿命 {window_life_ms}ms 已到，关闭视频窗口")
                            _proc_to_close.terminate()
                            try:
                                _proc_to_close.wait(timeout=1)
                            except Exception:
                                _proc_to_close.kill()
                    except Exception:
                        pass

                QTimer.singleShot(int(window_life_ms), _close_after_life)

            # 启动监控
            if self.video_monitor_timer is None:
                self.video_monitor_timer = QTimer()
                self.video_monitor_timer.timeout.connect(self._check_video_player)
                self.video_monitor_timer.start(500)

        except Exception as e:
            print(f"  启动 mpv 播放器失败: {e}")
            import traceback
            traceback.print_exc()

    def _get_available_class_names(self):
        """获取所有可用的模类名称 - 只从工程内置模类中获取，不读取全局模类"""
        class_names = set()
        # 从工程内置模类中收集
        ui_class_data = getattr(self, 'ui_Class_data', None)
        class_data_project = getattr(self, 'class_data_project', {})
        if ui_class_data:
            print(f"  [_get_available_class_names] self.ui_Class_data 存在，共 {len(ui_class_data)} 项")
            for item in ui_class_data:
                display_name = None
                # 优先从 class_data_project 中获取
                class_data = class_data_project.get(item)
                if class_data and '_original_filename' in class_data:
                    display_name = class_data['_original_filename']
                else:
                    # 尝试从 item 中提取名称（去除哈希后缀）
                    import re
                    match = re.match(r'^(.*?)_[a-f0-9]{32}$', item)
                    if match:
                        display_name = match.group(1)
                    else:
                        display_name = item
                if display_name:
                    class_names.add(display_name)

        result = sorted(list(class_names)) if class_names else ["暂无模类"]
        print(f"  [_get_available_class_names] 找到模类: {result}")
        return result

    def _get_class_window_size(self, class_data):
        """从模类数据获取窗口尺寸，如果模类有自定义尺寸则使用，否则使用默认值"""
        width = class_data.get('width', 900)
        height = class_data.get('height', 400)
        return width, height

    def create_class_popup(self, cze, window_life_ms, window_class, window_group, transition_config=None,
                            array_slot_info=None):
        """创建模类框窗口（基于模类数据生成窗口）- 完全复刻 UI_class.py 的 run_UI_Class 逻辑"""
        selected_class_name = cze.get('selected_class_name', '')
        print(f"  [模类框] selected_class_name = '{selected_class_name}'")
        if not selected_class_name or selected_class_name == "暂无模类":
            print("  错误: 未选择有效的模类")
            return

        # 获取模类数据（使用内部方法）
        class_data = self._get_class_data_by_name(selected_class_name)
        print(f"  [模类框] class_data = {class_data is not None}")
        if not class_data:
            print(f"  错误: 未找到模类数据: {selected_class_name}")
            available = self._get_available_class_names()
            print(f"  可用模类: {available}")
            return

        # ===== 从模类数据中提取窗口属性（完全复刻 UI_class.py 的 run_UI_Class） =====
        class_name = class_data.get('name', selected_class_name)
        components = class_data.get('components', [])
        print(f"  [模类框] 模类名称: {class_name}, 组件数: {len(components)}")

        # ===== 读取窗口属性（首个版本：一律以模类数据为准，不再从配参读） =====
        minimize_btn = class_data.get('minimize_btn', True)
        maximize_btn = class_data.get('maximize_btn', True)
        close_btn = class_data.get('close_btn', True)
        help_btn = class_data.get('help_btn', False)
        taskbar_show = class_data.get('taskbar_show', True)
        esc_close = class_data.get('esc_close', True)
        close_btn_close = class_data.get('close_btn_close', True)
        resizable = class_data.get('resizable', True)

        # 新增：窗口样式 / 背景开关 / 亚克力 / 置顶 / 透明度 全部读模类
        window_style = class_data.get('window_style', 'normal_fixed')
        if window_style not in ('normal_fixed', 'tool_fixed', 'borderless'):
            window_style = 'normal_fixed'
        window_background = bool(class_data.get('window_background', True))
        window_material = bool(class_data.get('window_material', False))
        class_topmost = bool(class_data.get('window_topmost', True))
        try:
            window_opacity = max(0, min(100, int(class_data.get('window_opacity', 100)))) / 100.0
        except Exception:
            window_opacity = 1.0

        # 亚克力必须有背景（防御式处理）
        if window_material and not window_background:
            window_background = True

        # 读取窗口背景颜色（默认白色）
        bg_color_str = class_data.get('bg_color', '#FFFFFF')
        try:
            from PyQt5.QtGui import QColor
            bg_color = QColor(bg_color_str)
            if not bg_color.isValid():
                bg_color = QColor(255, 255, 255)
        except:
            bg_color = QColor(255, 255, 255)

        # 获取窗口尺寸
        window_width = class_data.get('width', 900)
        window_height = class_data.get('height', 400)

        # 获取窗口位置
        position = None
        app = QApplication.instance()
        if 'window_position' in cze:
            position_info = cze['window_position']
            # ★ 用模类的实际尺寸重算对齐位置
            position = self.calculate_position(
                position_info, actual_size=(window_width, window_height)
            )
            if position is None and app:
                screen = app.primaryScreen()
                if screen:
                    screen_rect = screen.availableGeometry()
                    position = ((screen_rect.width() - window_width) // 2,
                                (screen_rect.height() - window_height) // 2)
        else:
            if app:
                screen = app.primaryScreen()
                if screen:
                    screen_rect = screen.availableGeometry()
                    position = ((screen_rect.width() - window_width) // 2,
                                (screen_rect.height() - window_height) // 2)

        # ===== 阵列接管：用绿点覆盖位置 =====
        if array_slot_info is not None:
            _slot_idx, _slot_point, _tmp_pid = array_slot_info
            _real_x = int(_slot_point[0] - window_width / 2)
            _real_y = int(_slot_point[1] - window_height / 2)
            position = (_real_x, _real_y)
            print(f"  [阵列] 模类框已对齐绿点: ({_real_x}, {_real_y}) 尺寸 {window_width}x{window_height}")

        print(
            f"  [模类框] 窗口位置: {position}, 尺寸: {window_width}x{window_height}, 透明度: {window_opacity * 100:.0f}%")
        print(
            f"  [模类框] 控制钮: close={close_btn}, minimize={minimize_btn}, maximize={maximize_btn}, help={help_btn}")
        print(f"  [模类框] resizable={resizable}, taskbar_show={taskbar_show}, esc_close={esc_close}")

        # ===== 创建模类窗口 =====
        try:
            # 导入PyQt5模块
            from PyQt5.QtWidgets import (QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
                                         QLabel, QPushButton, QLineEdit, QRadioButton,
                                         QCheckBox, QProgressBar, QGroupBox, QTabWidget,
                                         QFrame)
            from PyQt5.QtCore import Qt, QTimer, QPoint, QEvent
            from PyQt5.QtGui import QIcon, QPixmap, QColor, QFont, QPainter, QPen, QPalette

            # ===== 判断是否所有按钮都为假 =====
            all_buttons_false = (not minimize_btn and not maximize_btn and not close_btn)

            # ===== 窗口置顶 / 窗口样式：均已在上方从 class_data 读取，直接复用 =====
            _class_topmost = class_topmost
            _class_window_style = window_style
            _class_is_borderless = (_class_window_style == 'borderless')
            _class_is_tool = (_class_window_style == 'tool_fixed')
            print(f"  [模类框] 窗口置顶 topmost={_class_topmost}, 窗口样式={_class_window_style}")

            # ===== 构建窗口标志（完全复刻 UI_class.py） =====
            if _class_is_borderless:
                # 无边框窗口：完全无标题栏无边框，忽略全部按钮配参
                flags = Qt.Window | Qt.FramelessWindowHint
                if _class_topmost:
                    flags |= Qt.WindowStaysOnTopHint
                if not taskbar_show:
                    flags |= Qt.Tool
                print(f"  [模类框] 窗口样式=无边框窗口 (Qt.FramelessWindowHint)")
            elif _class_is_tool:
                # 工具窗：矮标题栏，只保留关闭按钮，忽略最大化/最小化配参
                flags = Qt.Window | Qt.Tool
                if _class_topmost:
                    flags |= Qt.WindowStaysOnTopHint
                if close_btn or close_btn_close:
                    flags |= Qt.WindowCloseButtonHint
                print(f"  [模类框] 窗口样式=工具窗 (Qt.Tool)")
            elif all_buttons_false:
                flags = Qt.Window | Qt.CustomizeWindowHint | Qt.WindowTitleHint
                if _class_topmost:
                    flags |= Qt.WindowStaysOnTopHint
                if not taskbar_show:
                    flags |= Qt.Tool
            else:
                flags = Qt.Window
                if _class_topmost:
                    flags |= Qt.WindowStaysOnTopHint
                # 帮助按钮会占用最大化按钮的位置，所以启用帮助时自动禁用最大化
                if help_btn:
                    if minimize_btn:
                        flags |= Qt.WindowMinimizeButtonHint
                    if close_btn or close_btn_close:
                        flags |= Qt.WindowCloseButtonHint
                    flags |= Qt.WindowContextHelpButtonHint
                else:
                    if minimize_btn:
                        flags |= Qt.WindowMinimizeButtonHint
                    if maximize_btn:
                        flags |= Qt.WindowMaximizeButtonHint
                    if close_btn or close_btn_close:
                        flags |= Qt.WindowCloseButtonHint
                if not taskbar_show:
                    flags |= Qt.Tool

            # ===== 创建主窗口 =====
            class_window = QMainWindow()
            class_window.setWindowTitle(class_name)
            class_window.resize(window_width, window_height)
            if position:
                class_window.move(position[0], position[1])
            # ===== 添加置顶属性（按"窗口置顶"复选框配置处理） =====
            class_window.setWindowFlag(Qt.WindowStaysOnTopHint, bool(_class_topmost))

            # ===== 阵列：登记槽位到真实对象 =====
            if array_slot_info is not None:
                _sid, _spoint, _tmp_pid = array_slot_info
                self.array_runtime.popup_slot_map.pop(_tmp_pid, None)
                _real_pid = id(class_window)
                slots = self.array_runtime.slots.get(window_group)
                if slots and 0 <= _sid < len(slots) and slots[_sid] == _tmp_pid:
                    slots[_sid] = _real_pid
                self.array_runtime.popup_slot_map[_real_pid] = (window_group, _sid)
                class_window._array_group_name = window_group
                class_window._array_slot_index = _sid

            # ===== 应用窗口标志 =====
            class_window.setWindowFlags(flags)
            # 显式设置各个窗口标志（与 UI_class.py 保持一致）
            class_window.setWindowFlag(Qt.WindowMinimizeButtonHint, bool(flags & Qt.WindowMinimizeButtonHint))
            class_window.setWindowFlag(Qt.WindowMaximizeButtonHint, bool(flags & Qt.WindowMaximizeButtonHint))
            class_window.setWindowFlag(Qt.WindowCloseButtonHint, bool(flags & Qt.WindowCloseButtonHint))
            class_window.setWindowFlag(Qt.WindowContextHelpButtonHint, bool(flags & Qt.WindowContextHelpButtonHint))
            # 设置窗口是否可调整大小
            if not resizable:
                class_window.setFixedSize(window_width, window_height)
            else:
                class_window.resize(window_width, window_height)

            # ===== 应用透明度 =====
            class_window.setWindowOpacity(window_opacity)
            # ===== 关键修复：保存目标透明度，供过渡动画复用 =====
            class_window.target_opacity = window_opacity

            # ===== 应用窗口图标（如果模类有图标） =====
            icon_data_base64 = class_data.get('icon_data_base64', '')
            if icon_data_base64:
                try:
                    import base64
                    icon_bytes = base64.b64decode(icon_data_base64)
                    pixmap = QPixmap()
                    if pixmap.loadFromData(icon_bytes):
                        icon = QIcon(pixmap)
                        if not icon.isNull():
                            class_window.setWindowIcon(icon)
                except Exception as e:
                    print(f"  加载模类图标失败: {e}")

            # ===== 创建中心部件并应用背景颜色 =====
            # window_background / window_material 已在函数上方从 class_data 读取，这里直接使用

            # 判断是否无边框窗口（只有 borderless 才能用 WA_TranslucentBackground）
            _class_is_borderless_bg = (_class_window_style == 'borderless')

            central_widget = QWidget()
            if window_background:
                if window_material:
                    class_window.setAttribute(Qt.WA_TranslucentBackground, True)
                    class_window.setAttribute(Qt.WA_NoSystemBackground, True)
                    central_widget.setStyleSheet("background: transparent;")
                else:
                    palette = central_widget.palette()
                    palette.setColor(central_widget.backgroundRole(), bg_color)
                    central_widget.setPalette(palette)
                    central_widget.setAutoFillBackground(True)
            else:
                central_widget.setStyleSheet("background: transparent;")
            class_window.setCentralWidget(central_widget)

            # ===== 无背景透明处理（与 ImagePopup 对齐） =====
            # 规则：
            #   · borderless → WA_TranslucentBackground（Qt 真透明）
            #   · 其它样式（normal_fixed / tool_fixed）→ 色键透明
            class_window._use_qt_translucent = False
            class_window._use_colorkey_hollow = False
            if not window_background:
                if _class_is_borderless_bg:
                    class_window.setAttribute(Qt.WA_TranslucentBackground, True)
                    class_window.setAttribute(Qt.WA_NoSystemBackground, True)
                    class_window._use_qt_translucent = True
                    print(f"  [模类框] 无背景 + 无边框：启用 WA_TranslucentBackground")
                else:
                    class_window._use_colorkey_hollow = True
                    class_window._ck_applied = False

                    # 用"类定义 + 方法注入"的方式覆盖 paintEvent，
                    # 比直接 class_window.paintEvent = xxx 在 QMainWindow 上可靠得多
                    def _ck_paintEvent(event, cls=class_window):
                        from PyQt5.QtGui import QPainter, QColor
                        painter = QPainter(cls)
                        painter.fillRect(cls.rect(), QColor(1, 2, 3))
                        QMainWindow.paintEvent(cls, event)
                    class_window.paintEvent = _ck_paintEvent

                    def _ck_apply():
                        if sys.platform != 'win32':
                            return
                        try:
                            import ctypes
                            hwnd = int(class_window.winId())
                            GWL_EXSTYLE = -20
                            WS_EX_LAYERED = 0x00080000
                            LWA_COLORKEY = 0x00000001
                            ex = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                            ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED)
                            color_ref = (3 << 16) | (2 << 8) | 1
                            ctypes.windll.user32.SetLayeredWindowAttributes(hwnd, color_ref, 0, LWA_COLORKEY)
                            print(f"  [模类框/色键] 已应用色键透明 (hwnd={hwnd})")
                        except Exception as e:
                            print(f"  [模类框/色键] 应用失败: {e}")
                    class_window._apply_colorkey = _ck_apply

                    # 拖拽 / 尺寸变化 / raise 之后色键层属性可能丢失，重新应用
                    _orig_moveEvent = class_window.moveEvent
                    def _ck_moveEvent(event, cls=class_window):
                        try:
                            _orig_moveEvent(event)
                        except Exception:
                            pass
                        try:
                            if getattr(cls, '_use_colorkey_hollow', False) and getattr(cls, '_ck_applied', False):
                                cls._apply_colorkey()
                        except Exception:
                            pass
                    class_window.moveEvent = _ck_moveEvent

                    print(f"  [模类框] 无背景 + 带边框：走色键透明路径")

            # ===== 如果所有按钮都为假，禁用系统菜单 =====
            if all_buttons_false:
                original_event = class_window.event

                def custom_event(event):
                    if event.type() == event.Type.ContextMenu and event.reason() == event.Reason.Mouse:
                        return True
                    return original_event(event)

                class_window.event = custom_event

            # ===== 保存窗口引用以便关闭 =====
            class_window._is_class_window = True
            class_window._class_data = class_data
            class_window._class_name = selected_class_name

            # ===== 定义字体（需要在所有控件创建之前） =====
            font = QFont('宋体', 11)

            # ===== 第一步：创建所有容器控件（编组框、选项卡） =====
            # 存储编组框控件映射：{groupbox_id: QGroupBox}
            groupbox_widgets = {}
            # 存储选项卡控件映射：{tab_id: QTabWidget}
            tab_widgets = {}
            # 存储选项卡页面映射：{tab_id: {page_index: QWidget}}
            tab_pages = {}

            print(f"  [模类框] 第一步：创建容器控件（编组框、选项卡）")

            # 1.1 先创建所有选项卡控件
            for comp_data in components:
                comp_type = comp_data.get('type', '')
                comp_id = comp_data.get('id', 0)
                if comp_type == 'tabwidget':
                    x = comp_data.get('x', 50)
                    y = comp_data.get('y', 50)
                    w = comp_data.get('width', 200)
                    h = comp_data.get('height', 120)
                    tab_titles = comp_data.get('tab_titles', ['页面1', '页面2'])

                    # 检查选项卡是否链接到编组框
                    linked_groupbox_id = comp_data.get('linked_groupbox_id', None)
                    parent_widget = central_widget
                    if linked_groupbox_id is not None and linked_groupbox_id in groupbox_widgets:
                        parent_widget = groupbox_widgets[linked_groupbox_id]

                    widget = QTabWidget(parent_widget)
                    widget.setFont(font)
                    widget.setStyleSheet("""
                        QTabWidget::pane {
                            border: 1px solid #999;
                            background-color: #F8F8F8;
                        }
                        QTabBar::tab {
                            background-color: #E0E0E0;
                            padding: 4px 12px;
                            border: 1px solid #999;
                            border-bottom: none;
                            border-top-left-radius: 3px;
                            border-top-right-radius: 3px;
                        }
                        QTabBar::tab:selected {
                            background-color: #F8F8F8;
                        }
                    """)
                    for title in tab_titles:
                        page_widget = QWidget()
                        page_widget.setStyleSheet("background-color: #F8F8F8;")
                        widget.addTab(page_widget, title)
                    widget.setGeometry(x, y, w, h)
                    widget.show()
                    tab_widgets[comp_id] = widget
                    pages = {}
                    for i in range(widget.count()):
                        pages[i] = widget.widget(i)
                    tab_pages[comp_id] = pages
                    print(f"  [模类框] 创建选项卡 id={comp_id}, 位置=({x},{y}), 尺寸=({w},{h})")

            # 1.2 再创建所有编组框
            for comp_data in components:
                comp_type = comp_data.get('type', '')
                comp_id = comp_data.get('id', 0)
                if comp_type == 'groupbox':
                    x = comp_data.get('x', 50)
                    y = comp_data.get('y', 50)
                    w = comp_data.get('width', 200)
                    h = comp_data.get('height', 30)
                    text = comp_data.get('text', '')

                    linked_tab_id = comp_data.get('linked_tab_id', None)
                    linked_tab_page = comp_data.get('linked_tab_page', None)
                    linked_groupbox_id = comp_data.get('linked_groupbox_id', None)

                    parent_widget = central_widget
                    # 如果链接到选项卡页面
                    if linked_tab_id is not None and linked_tab_page is not None:
                        tab_widget = tab_widgets.get(linked_tab_id)
                        if tab_widget and isinstance(tab_widget, QTabWidget):
                            page_widget = tab_pages.get(linked_tab_id, {}).get(linked_tab_page)
                            if page_widget:
                                parent_widget = page_widget
                                print(
                                    f"  [模类框] 编组框 {comp_id} 链接到选项卡 {linked_tab_id} 页面 {linked_tab_page}")
                    # 如果链接到另一个编组框（嵌套编组框）
                    elif linked_groupbox_id is not None:
                        parent_groupbox = groupbox_widgets.get(linked_groupbox_id)
                        if parent_groupbox:
                            parent_widget = parent_groupbox
                            print(f"  [模类框] 编组框 {comp_id} 链接到编组框 {linked_groupbox_id}")

                    widget = QGroupBox(text, parent_widget)
                    widget.setFont(font)
                    widget.setStyleSheet("""
                        QGroupBox {
                            border: 1px solid #999;
                            border-radius: 4px;
                            margin-top: 10px;
                            background-color: #F8F8F8;
                        }
                        QGroupBox::title {
                            subcontrol-origin: margin;
                            left: 10px;
                            padding: 0 5px 0 5px;
                        }
                    """)
                    widget.setGeometry(x, y, w, h)
                    widget.show()
                    groupbox_widgets[comp_id] = widget
                    print(
                        f"  [模类框] 创建编组框 id={comp_id}, 父容器类型={type(parent_widget).__name__}, 位置=({x},{y}), 尺寸=({w},{h})")

            # ===== 第二步：创建所有非容器控件（完全复刻 UI_class.py） =====
            print(f"  [模类框] 第二步：创建非容器控件")

            progress_widgets = []
            label_widgets = []
            progress_id_map = {}
            focus_widget = None

            for comp_data in components:
                comp_type = comp_data.get('type', 'label')
                comp_id = comp_data.get('id', 0)

                # 跳过已经创建过的类型
                if comp_type in ['tabwidget', 'groupbox']:
                    continue

                x = comp_data.get('x', 50)
                y = comp_data.get('y', 50)
                w = comp_data.get('width', 100)
                h = comp_data.get('height', 30)
                text = comp_data.get('text', '')

                # 检查链接
                linked_tab_id = comp_data.get('linked_tab_id', None)
                linked_tab_page = comp_data.get('linked_tab_page', None)
                linked_groupbox_id = comp_data.get('linked_groupbox_id', None)

                parent_widget = central_widget

                # 如果链接到选项卡页面
                if linked_tab_id is not None and linked_tab_page is not None:
                    tab_widget = tab_widgets.get(linked_tab_id)
                    if tab_widget and isinstance(tab_widget, QTabWidget):
                        page_widget = tab_pages.get(linked_tab_id, {}).get(linked_tab_page)
                        if page_widget:
                            parent_widget = page_widget
                            print(f"  [模类框] 控件 {comp_id} 链接到选项卡 {linked_tab_id} 页面 {linked_tab_page}")
                # 如果链接到编组框
                elif linked_groupbox_id is not None:
                    groupbox_widget = groupbox_widgets.get(linked_groupbox_id)
                    if groupbox_widget and isinstance(groupbox_widget, QGroupBox):
                        parent_widget = groupbox_widget
                        print(f"  [模类框] 控件 {comp_id} 链接到编组框 {linked_groupbox_id}")

                widget = None

                try:
                    if comp_type == 'label':
                        widget = QLabel(text, parent_widget)
                        font_data = comp_data.get('font', {})
                        font_family = font_data.get('family', '宋体')
                        font_size = font_data.get('size', 11)
                        font_color = font_data.get('color', '#000000')
                        widget.setFont(QFont(font_family, font_size))
                        widget.setStyleSheet(f"background-color: transparent; color: {font_color};")
                        # 保存链接进度条信息
                        linked_id = comp_data.get('linked_progress_id', None)
                        if linked_id is not None:
                            widget._linked_progress_id = linked_id
                            widget._is_progress_label = True
                            label_widgets.append(widget)
                        else:
                            widget._is_progress_label = False
                        # 预览时支持悬浮文本和按下文本
                        hover_text = comp_data.get('hover_text', '')
                        pressed_text = comp_data.get('pressed_text', '')
                        if hover_text or pressed_text:
                            widget._normal_text = text
                            widget._hover_text = hover_text
                            widget._pressed_text = pressed_text
                            widget.setMouseTracking(True)

                            def preview_label_enter(e, w=widget, ht=hover_text, nt=text):
                                if ht:
                                    w.setText(ht)

                            def preview_label_leave(e, w=widget, nt=text):
                                w.setText(nt)

                            def preview_label_press(e, w=widget, pt=pressed_text, nt=text):
                                if pt:
                                    w.setText(pt)

                            def preview_label_release(e, w=widget, nt=text):
                                w.setText(nt)

                            widget.enterEvent = preview_label_enter
                            widget.leaveEvent = preview_label_leave
                            widget.mousePressEvent = preview_label_press
                            widget.mouseReleaseEvent = preview_label_release

                    elif comp_type == 'entry':
                        widget = QLineEdit(parent_widget)
                        font_data = comp_data.get('font', {})
                        font_family = font_data.get('family', '宋体')
                        font_size = font_data.get('size', 11)
                        font_color = font_data.get('color', '#000000')
                        widget.setFont(QFont(font_family, font_size))
                        # 虚占位符支持（直接使用文本内容作为占位符）
                        use_placeholder = comp_data.get('use_placeholder', True)
                        pal = widget.palette()
                        pal.setColor(widget.foregroundRole(), QColor(font_color))
                        pal.setColor(QPalette.PlaceholderText, QColor(128, 128, 128))
                        widget.setPalette(pal)
                        if use_placeholder and text:
                            widget.setPlaceholderText(text)
                            widget.setText('')
                        else:
                            widget.setText(text)
                        if comp_data.get('default_focus', False):
                            focus_widget = widget

                    elif comp_type == 'image':
                        widget = QLabel(parent_widget)
                        widget.setAlignment(Qt.AlignCenter)
                        image_data_base64 = comp_data.get('image_data_base64', '')
                        if image_data_base64:
                            try:
                                import base64
                                image_bytes = base64.b64decode(image_data_base64)
                                pixmap = QPixmap()
                                if pixmap.loadFromData(image_bytes):
                                    display_mode = comp_data.get('display_mode', '填充')
                                    if display_mode == '填充':
                                        scaled = pixmap.scaled(
                                            w - 10, h - 10,
                                            Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation
                                        )
                                        widget.setPixmap(scaled)
                                        widget.setScaledContents(False)
                                        widget.setAlignment(Qt.AlignCenter)
                                    elif display_mode == '适应':
                                        scaled = pixmap.scaled(
                                            w - 10, h - 10,
                                            Qt.KeepAspectRatio, Qt.SmoothTransformation
                                        )
                                        widget.setPixmap(scaled)
                                        widget.setScaledContents(False)
                                        widget.setAlignment(Qt.AlignCenter)
                                    elif display_mode == '拉伸':
                                        widget.setPixmap(pixmap)
                                        widget.setScaledContents(True)
                                    elif display_mode == '平铺':
                                        widget.setPixmap(pixmap)
                                        widget.setScaledContents(False)
                                    elif display_mode == '居中':
                                        widget.setPixmap(pixmap)
                                        widget.setScaledContents(False)
                                        widget.setAlignment(Qt.AlignCenter)
                            except Exception as e:
                                print(f"  加载模类图片失败: {e}")
                        else:
                            # 使用占位图
                            default_img_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "img", "MDI",
                                                            "imgUI.png")
                            try:
                                if os.path.exists(default_img_path):
                                    pixmap = QPixmap(default_img_path)
                                    if not pixmap.isNull():
                                        scaled = pixmap.scaled(
                                            w - 10, h - 10,
                                            Qt.KeepAspectRatio, Qt.SmoothTransformation
                                        )
                                        widget.setPixmap(scaled)
                                        widget.setScaledContents(False)
                                        widget.setAlignment(Qt.AlignCenter)
                            except:
                                pass
                        show_border = comp_data.get('show_border', False)
                        transparent = comp_data.get('transparent', True)
                        bg_color_widget = 'transparent' if transparent else '#E8E8E8'
                        border_style = '1px solid #999;' if show_border else 'none;'
                        widget.setStyleSheet(f"background-color: {bg_color_widget}; border: {border_style}")

                    elif comp_type == 'button':
                        # ===== 关键修复：使用标准 QPushButton，不添加任何自定义边框 =====
                        widget = QPushButton(text, parent_widget)
                        font_data = comp_data.get('font', {})
                        font_family = font_data.get('family', '宋体')
                        font_size = font_data.get('size', 11)
                        font_color = font_data.get('color', '#000000')
                        widget.setFont(QFont(font_family, font_size))
                        widget.setStyleSheet(f"color: {font_color};")
                        if comp_data.get('default_focus', False):
                            focus_widget = widget

                    elif comp_type == 'radio':
                        widget = QRadioButton(text, parent_widget)
                        font_data = comp_data.get('font', {})
                        font_family = font_data.get('family', '宋体')
                        font_size = font_data.get('size', 11)
                        font_color = font_data.get('color', '#000000')
                        widget.setFont(QFont(font_family, font_size))
                        widget.setStyleSheet(f"background-color: transparent; color: {font_color};")
                        if comp_data.get('default_focus', False):
                            focus_widget = widget

                    elif comp_type == 'checkbox':
                        widget = QCheckBox(text, parent_widget)
                        font_data = comp_data.get('font', {})
                        font_family = font_data.get('family', '宋体')
                        font_size = font_data.get('size', 11)
                        font_color = font_data.get('color', '#000000')
                        widget.setFont(QFont(font_family, font_size))
                        widget.setStyleSheet(f"background-color: transparent; color: {font_color};")
                        if comp_data.get('default_focus', False):
                            focus_widget = widget

                    elif comp_type == 'progress':
                        widget = QProgressBar(parent_widget)
                        widget.setFont(font)
                        widget.setFormat('')
                        widget.setTextVisible(False)
                        widget.setStyleSheet("QProgressBar::text { color: transparent; }")
                        initial_value = comp_data.get('initial_value', 50)
                        end_value = comp_data.get('end_value', 100)
                        duration = comp_data.get('duration', 5)
                        widget.setRange(0, 100)
                        widget.setValue(initial_value)
                        widget._progress_end_value = end_value
                        widget._progress_duration = duration
                        widget._progress_initial = initial_value
                        widget._progress_current = initial_value
                        widget._progress_timer = None
                        widget._progress_completed = False
                        progress_widgets.append(widget)
                        progress_id_map[comp_id] = widget
                        h = max(h, 25)

                    elif comp_type == 'rectangle':
                        widget = QLabel(parent_widget)
                        fill_color = comp_data.get('fill_color', '#F0F0F0')
                        border_color = comp_data.get('border_color', '#DFDFDF')
                        border_width = comp_data.get('border_width', 1)
                        show_border = comp_data.get('show_border', True)
                        hover_color = comp_data.get('hover_color', '')
                        pressed_color = comp_data.get('pressed_color', '')
                        border_style = f'{border_width}px solid {border_color};' if show_border else 'none;'
                        # 构建基础样式表（不包含文本样式，文本样式稍后追加）
                        base_style = f"""
                            background-color: {fill_color};
                            border: {border_style};
                            border-radius: 0px;
                        """
                        widget.setStyleSheet(base_style)
                        widget.setAlignment(Qt.AlignCenter)
                        if text:
                            widget.setText(text)
                            # 追加文本样式
                            widget.setStyleSheet(widget.styleSheet() + f"""
                                color: #000000;
                                font-family: 宋体;
                                font-size: 11px;
                            """)
                        # 保存颜色属性以便在闭包函数中使用
                        widget._rect_fill_color = fill_color
                        widget._rect_hover_color = hover_color
                        widget._rect_pressed_color = pressed_color
                        # 获取当前样式表作为初始样式（用于恢复）
                        initial_style = widget.styleSheet()
                        widget._rect_initial_style = initial_style
                        # 添加悬浮和按下效果（预览时）
                        if hover_color or pressed_color:
                            widget.setMouseTracking(True)

                            # 定义闭包函数，使用 widget 的属性来获取颜色值
                            def preview_rect_enter(e, w=widget, fc=fill_color, hc=hover_color,
                                                   init_style=initial_style):
                                if hc and hc != fc:
                                    # 替换填充颜色为悬浮颜色
                                    w.setStyleSheet(init_style.replace(fc, hc))

                            def preview_rect_leave(e, w=widget, fc=fill_color, init_style=initial_style):
                                # 恢复到初始样式
                                w.setStyleSheet(init_style)

                            def preview_rect_press(e, w=widget, fc=fill_color, pc=pressed_color,
                                                   init_style=initial_style):
                                if pc and pc != fc:
                                    # 替换填充颜色为按下颜色
                                    w.setStyleSheet(init_style.replace(fc, pc))

                            def preview_rect_release(e, w=widget, fc=fill_color, init_style=initial_style):
                                # 恢复到初始样式
                                w.setStyleSheet(init_style)

                            if hover_color:
                                widget.enterEvent = preview_rect_enter
                                widget.leaveEvent = preview_rect_leave
                            if pressed_color:
                                widget.mousePressEvent = preview_rect_press
                                widget.mouseReleaseEvent = preview_rect_release

                    if widget:
                        widget.setGeometry(x, y, w, h)
                        widget.show()

                except Exception as e:
                    print(f"  添加模类控件 {comp_id} 失败: {e}")

            # ===== 设置焦点（完全复刻 UI_class.py） =====
            if focus_widget is not None:
                focus_widget.setFocus()
                if isinstance(focus_widget, QLineEdit):
                    focus_widget.selectAll()
            # ===== 启动进度条动画（完全复刻 UI_class.py） =====
            if progress_widgets:
                for pbar in progress_widgets:
                    duration = pbar._progress_duration
                    end_value = pbar._progress_end_value
                    initial_value = pbar._progress_initial

                    total_steps = max(1, int(duration * 10))
                    step_increment = (end_value - initial_value) / total_steps

                    timer = QTimer()
                    timer.setInterval(int(duration * 1000 / total_steps))

                    def make_progress_update(pb, inc, end_val):
                        def update():
                            if pb._progress_completed:
                                return
                            current = pb._progress_current
                            if current < end_val:
                                new_val = min(current + inc, end_val)
                                pb.setValue(int(round(new_val)))
                                pb._progress_current = new_val
                            else:
                                pb._progress_completed = True
                                if pb._progress_timer:
                                    pb._progress_timer.stop()
                                    pb._progress_timer = None

                        return update

                    timer.timeout.connect(
                        make_progress_update(pbar, step_increment, end_value)
                    )
                    timer.start()
                    pbar._progress_timer = timer
                    pbar._progress_current = initial_value
                    pbar._progress_completed = False

            # ===== 启动标签链接进度条的定时器（完全复刻 UI_class.py） =====
            if label_widgets and progress_id_map:
                for label in label_widgets:
                    linked_id = getattr(label, '_linked_progress_id', None)
                    if linked_id is not None and linked_id in progress_id_map:
                        pbar = progress_id_map[linked_id]
                        label_timer = QTimer()
                        label_timer.timeout.connect(
                            lambda lbl=label, pb=pbar: lbl.setText(f"{pb.value()}%")
                        )
                        label_timer.start(100)
                        label._progress_timer = label_timer
                        current_value = pbar.value()
                        label.setText(f"{current_value}%")

            # ===== ESC键关闭 =====
            if esc_close:
                def custom_key_press_event(event):
                    if event.key() == Qt.Key_Escape:
                        class_window.close()
                    else:
                        QMainWindow.keyPressEvent(class_window, event)

                class_window.keyPressEvent = custom_key_press_event

            # ===== 设置关闭事件（带出场动画） =====
            def custom_close_event(event):
                # 如果已经设置了 _is_closing 标志，直接关闭
                if hasattr(class_window, '_is_closing') and class_window._is_closing:
                    event.accept()
                    return

                # 阻止默认关闭，改为播放动画
                event.ignore()

                # 调用带动画的关闭方法
                self._close_class_window_with_animation(class_window, transition_config)

            class_window.closeEvent = custom_close_event
            # ===== 注册到编组和类 =====
            if window_class:
                self.command_executor.register_window_class(class_window, window_class)
                self.named_windows[window_class] = class_window
                # ===== 新增：存储销毁模式到窗口属性 =====
                class_window._class_destroy_mode = cze.get('window_class_destroy_mode', 'destroy')
            if window_group:
                self.command_executor.register_window_group(class_window, window_group)

            self.current_windows.append(class_window)

            # ===== 显示窗口（完全复刻 UI_class.py） =====
            # ===== 获取过渡配置（从参数传入，不再从cze读取） =====
            if transition_config:
                print(f"  [模类框] 接收到过渡配置: {transition_config}")

            # ===== 如果有过渡配置，先设置初始状态再显示窗口 =====
            if transition_config and self.transition_manager:
                # 检查动画类型
                anim_type = None
                if isinstance(transition_config, dict):
                    if "enter" in transition_config:
                        enter_config = transition_config.get("enter")
                        if isinstance(enter_config, dict):
                            anim_type = enter_config.get("type")
                        elif isinstance(enter_config, str):
                            anim_type = enter_config
                    elif "type" in transition_config:
                        anim_type = transition_config.get("type")

                # 对于展开动画，必须最先处理，在显示窗口之前设置几何
                if anim_type and anim_type.startswith("expand_"):
                    # 展开动画：设置为起始几何（大小为0），直接调用 _animate_expand_in
                    anchor = anim_type.split("_")[1]
                    # 使用目标位置（position）来计算起始矩形，而不是窗口当前位置
                    if position:
                        target_x = position[0]
                        target_y = position[1]
                    else:
                        target_x = class_window.x()
                        target_y = class_window.y()
                    target_w = window_width
                    target_h = window_height

                    if anchor == "up":
                        start_rect = QRect(target_x + target_w // 2, target_y + target_h, 0, 0)
                    elif anchor == "down":
                        start_rect = QRect(target_x + target_w // 2, target_y, 0, 0)
                    elif anchor == "left":
                        start_rect = QRect(target_x + target_w, target_y, 0, target_h)
                    elif anchor == "right":
                        start_rect = QRect(target_x, target_y, 0, target_h)
                    elif anchor == "topleft":
                        start_rect = QRect(target_x, target_y, 0, 0)
                    elif anchor == "topright":
                        start_rect = QRect(target_x + target_w, target_y, 0, 0)
                    elif anchor == "bottomleft":
                        start_rect = QRect(target_x, target_y + target_h, 0, 0)
                    elif anchor == "bottomright":
                        start_rect = QRect(target_x + target_w, target_y + target_h, 0, 0)
                    else:
                        start_rect = QRect(target_x + target_w // 2, target_y + target_h // 2, 0, 0)
                    # 设置几何为收缩状态，限制最大尺寸
                    class_window.setGeometry(start_rect)
                    class_window.setMinimumSize(0, 0)
                    class_window.setMaximumSize(0, 0)
                    print(
                        f"  [模类框] 展开动画：设置起始几何为收缩状态 ({start_rect.x()}, {start_rect.y()}, {start_rect.width()}, {start_rect.height()})")
                    # 保存目标矩形（使用从 class_data 读取的窗口尺寸）
                    target_width = window_width
                    target_height = window_height
                    if position:
                        target_x = position[0]
                        target_y = position[1]
                    else:
                        # 如果没有 position，使用当前窗口位置（但尺寸用正确的值）
                        target_x = class_window.x()
                        target_y = class_window.y()
                    target_rect = QRect(target_x, target_y, target_width, target_height)
                    print(
                        f"  [模类框] 展开动画：目标矩形为 ({target_rect.x()}, {target_rect.y()}, {target_rect.width()}, {target_rect.height()})")
                    # 同时设置窗口的尺寸属性，以便后续使用
                    class_window._target_width = target_width
                    class_window._target_height = target_height
                    # 隐藏子控件
                    from PyQt5.QtWidgets import QLabel, QPushButton, QLineEdit, QRadioButton, QCheckBox, \
                        QProgressBar, \
                        QGroupBox, QTabWidget, QFrame
                    for child in class_window.findChildren(
                            (QLabel, QPushButton, QLineEdit, QRadioButton, QCheckBox,
                             QProgressBar, QGroupBox, QTabWidget, QFrame)):
                        try:
                            child.setVisible(False)
                        except:
                            pass
                    # 显示窗口
                    class_window.setAttribute(Qt.WA_DontShowOnScreen, True)
                    class_window.show()
                    class_window.setAttribute(Qt.WA_DontShowOnScreen, False)
                    QApplication.processEvents()
                    # ===== 关键修复：expand 动画分支会提前 return，
                    #       这里必须补上色键透明应用，否则无背景+带边框的模类框会露出色键色 =====
                    if getattr(class_window, '_use_colorkey_hollow', False) and not getattr(class_window, '_ck_applied', False):
                        class_window._ck_applied = True
                        QTimer.singleShot(0, class_window._apply_colorkey)
                        QTimer.singleShot(100, class_window._apply_colorkey)
                    # ===== 关键修复：如果开启了亚克力/云母，这里也要应用 =====
                    if window_background and window_material:
                        QTimer.singleShot(0, lambda: enable_acrylic(int(class_window.winId())))
                    # 直接调用 _animate_expand_in
                    self.transition_manager._animate_expand_in(class_window, anchor, 500,
                                                               QEasingCurve.InOutQuad,
                                                               target_rect)
                    print(f"  [模类框] 展开动画已启动")
                    if window_life_ms:
                        QTimer.singleShot(int(window_life_ms) + 600,
                                          lambda: self._close_class_window_with_animation(class_window,
                                                                                          transition_config))
                    return

                # 对于淡入动画，在显示前将透明度设为0
                if anim_type == "fade":
                    class_window.setWindowOpacity(0.0)
                    print(f"  [模类框] 淡入动画：初始透明度设为 0.0")
                # 对于滑动和弹跳动画，移动到起始位置再显示
                elif anim_type in ("slide_top", "slide_bottom", "slide_left", "slide_right",
                                   "bounce_top", "bounce_bottom", "bounce_left", "bounce_right"):
                    screen = QApplication.primaryScreen()
                    if screen:
                        screen_rect = screen.availableGeometry()
                        target_x, target_y = class_window.x(), class_window.y()
                        w, h = class_window.width(), class_window.height()
                        if anim_type == "slide_top" or anim_type == "bounce_top":
                            class_window.move(target_x, -h - 100)
                        elif anim_type == "slide_bottom" or anim_type == "bounce_bottom":
                            class_window.move(target_x, screen_rect.height() + 100)
                        elif anim_type == "slide_left" or anim_type == "bounce_left":
                            class_window.move(-w - 100, target_y)
                        elif anim_type == "slide_right" or anim_type == "bounce_right":
                            class_window.move(screen_rect.width() + 100, target_y)
                        print(f"  [模类框] 滑动/弹跳动画：移到起始位置 ({class_window.x()}, {class_window.y()})")

            # 如果展开动画已经处理了显示，跳过重复的 show()
            if hasattr(class_window, '_expand_anim_handled') and class_window._expand_anim_handled:
                # 展开动画已经显示了窗口，不需要再次调用 show()
                # 但需要播放动画
                pass
            else:
                # 显示窗口
                class_window.show()
                class_window.raise_()
                class_window.activateWindow()
                if getattr(class_window, '_use_colorkey_hollow', False) and not getattr(class_window, '_ck_applied', False):
                    class_window._ck_applied = True
                    QTimer.singleShot(0, class_window._apply_colorkey)
                    # 补一次延迟应用，避免某些机器上 show 之后 HWND 尚未完全就绪
                    QTimer.singleShot(100, class_window._apply_colorkey)

                # ===== 关键修复：直接使用函数上方从 class_data 读到的值，不要再从 cze 重复读 =====
                if window_background and window_material:
                    QTimer.singleShot(0, lambda: enable_acrylic(int(class_window.winId())))

            # 如果有过渡配置，播放入场动画（延迟执行，确保窗口已经完全显示）
            if transition_config and self.transition_manager:
                # 对于展开动画，需要计算目标矩形
                target_rect = None
                anchor = None
                if isinstance(transition_config, dict):
                    anim_type = transition_config.get("type", "")
                    if anim_type.startswith("expand_"):
                        anchor = anim_type.split("_")[1]
                        # 如果已经设置了 _target_rect，使用它
                        if hasattr(class_window, '_target_rect') and class_window._target_rect:
                            target_rect = class_window._target_rect
                        else:
                            target_rect = class_window.geometry()
                        # 隐藏子控件，展开完成后显示
                        for child in class_window.findChildren(
                                (QLabel, QPushButton, QLineEdit, QRadioButton, QCheckBox,
                                 QProgressBar, QGroupBox, QTabWidget, QFrame)):
                            try:
                                child.setVisible(False)
                            except:
                                pass

                # 延迟播放动画，确保窗口几何正确
                print(f"[模类框] 准备播放动画，transition_config = {transition_config}")

                # 对于展开动画，需要计算目标矩形
                target_rect = None
                anchor = None
                if isinstance(transition_config, dict):
                    anim_type = transition_config.get("type", "")
                    if anim_type.startswith("expand_"):
                        anchor = anim_type.split("_")[1]
                        # 如果已经设置了 _target_rect，使用它
                        if hasattr(class_window, '_target_rect') and class_window._target_rect:
                            target_rect = class_window._target_rect
                            print(f"[模类框] 使用 _target_rect: {target_rect}")
                        else:
                            target_rect = class_window.geometry()
                            print(f"[模类框] 使用当前 geometry: {target_rect}")

                def play_anim():
                    if not class_window:
                        print(f"[模类框] 【错了】 class_window 已销毁")
                        return
                    print(f"[模类框] 【对了】 执行 play_enter_animation")
                    print(f"[模类框] class_window.geometry() = {class_window.geometry()}")
                    print(f"[模类框] class_window.pos() = {class_window.pos()}")
                    print(f"[模类框] target_rect = {target_rect}, anchor = {anchor}")
                    result = self.transition_manager.play_enter_animation(class_window, transition_config,
                                                                          target_rect,
                                                                          anchor)
                    print(f"[模类框] play_enter_animation 返回: {result}")
                    # ===== 关键修复：入场动画播放后补一次色键应用 =====
                    # 动画过程中窗口会反复 move / resize，色键层属性容易丢失
                    if getattr(class_window, '_use_colorkey_hollow', False):
                        QTimer.singleShot(50, class_window._apply_colorkey)
                        QTimer.singleShot(200, class_window._apply_colorkey)

                QTimer.singleShot(50, play_anim)

                # 入场动画完成后重置 _animating（由 play_enter_animation 内部管理）
                # 不需要手动重置
            else:
                # 没有过渡配置，直接显示（已经显示了）
                pass

            # 延迟再次提升，确保覆盖
            QTimer.singleShot(50, lambda: (class_window.raise_(), class_window.activateWindow()))

            print(f"  【对了】 模类窗口创建完成: {selected_class_name}")

            # 如果有寿命，设置定时关闭
            if window_life_ms:
                QTimer.singleShot(int(window_life_ms),
                                  lambda: self._close_class_window_with_animation(class_window, transition_config))
        except Exception as e:
            print(f"  创建模类窗口失败: {e}")
            import traceback
            traceback.print_exc()

    def _close_class_window_with_animation(self, class_window, transition_config):
        """关闭模类窗口，带出场动画"""
        if not class_window:
            return
        if hasattr(class_window, '_is_closing') and class_window._is_closing:
            return
        class_window._is_closing = True

        # ===== 阵列：释放槽位 =====
        try:
            if getattr(class_window, '_array_group_name', None):
                self.array_runtime.release_slot(id(class_window))
                print(f"  [阵列] 模类框释放槽位: group={class_window._array_group_name}, "
                      f"slot={getattr(class_window, '_array_slot_index', None)}")
        except Exception as _e:
            print(f"  [阵列] 模类框释放槽位失败: {_e}")

        # ===== 关键修复：如果是 hard_flash 出场，标记硬闪中，
        #       防止 hide/show 触发的 showEvent 重播入场动画 =====
        try:
            exit_cfg = transition_config
            if isinstance(exit_cfg, dict) and "exit" in exit_cfg:
                exit_cfg = exit_cfg.get("exit")
            if isinstance(exit_cfg, str):
                exit_type = exit_cfg
            elif isinstance(exit_cfg, dict):
                exit_type = exit_cfg.get("type")
            else:
                exit_type = None
            if exit_type == "hard_flash":
                class_window._hard_flash_active = True
        except Exception:
            pass

        # 获取窗口的 class 和 group 信息用于清理
        window_class = getattr(class_window, '_class_name', None)
        window_group = None
        # 查找窗口所在的编组
        for group_name, windows in self.command_executor.window_groups.items():
            if class_window in windows:
                window_group = group_name
                break

        print(f"  [模类框关闭] window_class={window_class}, window_group={window_group}")

        if transition_config and self.transition_manager:
            def on_exit_complete():
                print(f"  [模类框关闭] 出场动画完成，执行清理和关闭")
                # ===== 清除硬闪标志 =====
                try:
                    class_window._hard_flash_active = False
                except Exception:
                    pass
                # 清理注册信息
                if window_class:
                    if window_class in self.command_executor.window_classes:
                        self.command_executor.window_classes.pop(window_class, None)
                    if window_class in self.named_windows:
                        self.named_windows.pop(window_class, None)
                if window_group:
                    if window_group in self.command_executor.window_groups:
                        if class_window in self.command_executor.window_groups[window_group]:
                            self.command_executor.window_groups[window_group].remove(class_window)
                        if not self.command_executor.window_groups[window_group]:
                            self.command_executor.window_groups.pop(window_group, None)
                if class_window in self.current_windows:
                    self.current_windows.remove(class_window)
                try:
                    class_window.close()
                except:
                    pass

            print(f"  [模类框关闭] 播放出场动画: {transition_config}")
            self.transition_manager.play_exit_animation(class_window, transition_config, on_exit_complete)
        else:
            print(f"  [模类框关闭] 无过渡配置，直接关闭")
            # 清理注册信息
            if window_class:
                if window_class in self.command_executor.window_classes:
                    self.command_executor.window_classes.pop(window_class, None)
                if window_class in self.named_windows:
                    self.named_windows.pop(window_class, None)
            if window_group:
                if window_group in self.command_executor.window_groups:
                    if class_window in self.command_executor.window_groups[window_group]:
                        self.command_executor.window_groups[window_group].remove(class_window)
                    if not self.command_executor.window_groups[window_group]:
                        self.command_executor.window_groups.pop(window_group, None)
            if class_window in self.current_windows:
                self.current_windows.remove(class_window)
            try:
                class_window.close()
            except:
                pass

    def init_audio(self):
        """初始化音频播放器（使用 mpv 播放器）"""
        print("初始化音频播放器 (mpv)...")
        try:
            # 查找音频文件（支持常见格式）
            audio_candidates = [
                "Audio.mp3", "audio.mp3", "AUDIO.MP3",
                "Audio.wav", "audio.wav",
                "Audio.flac", "audio.flac",
                "Audio.m4a", "audio.m4a",
                "Audio.ogg", "audio.ogg",
            ]
            audio_file = None
            for audio_name in audio_candidates:
                if os.path.exists(audio_name):
                    audio_file = audio_name
                    break

            if audio_file:
                self._audio_file_path = os.path.abspath(audio_file)
                self.audio_loaded = True
                print(f"  已找到音频文件: {self._audio_file_path}")
            else:
                self._audio_file_path = None
                self.audio_loaded = False
                print("  未找到音频文件 (Audio.mp3 / .wav / .flac 等)，跳过音频播放")

            self.audio_ready.set()
        except Exception as e:
            print(f"音频初始化失败: {e}")
            self._audio_file_path = None
            self.audio_loaded = False
            self.audio_ready.set()

    def start_audio_playback(self):
        """开始音频播放（使用 mpv 播放器）"""
        if not self.audio_loaded or self.audio_started:
            return
        audio_path = getattr(self, '_audio_file_path', None)
        if not audio_path or not os.path.exists(audio_path):
            print("  音频文件不存在，无法播放")
            return

        try:
            mpv_path = self._find_mpv_exe()
            if not mpv_path:
                print("  找不到 mpv 可执行文件，无法播放音频")
                print("  请到 shinchiro 的 SourceForge 下载 mpv，解压后放到 runCZE\\ 目录下。")
                return

            import random as _rnd
            pipe_name = f"itoc_audio_{os.getpid()}_{_rnd.randint(1000, 9999)}"
            self._audio_mpv_ipc_pipe = pipe_name

            mpv_cmd = [
                mpv_path,
                "--no-video",
                "--no-osc",
                "--no-input-default-bindings",
                "--no-input-cursor",
                "--cursor-autohide=no",
                "--audio-display=no",
                "--volume=100",
                f"--input-ipc-server=\\\\.\\pipe\\{pipe_name}",
                "--msg-level=all=info",
                audio_path,
            ]

            print(f"  [音频] 启动 mpv: {os.path.basename(audio_path)}")

            creationflags = 0
            if sys.platform == 'win32':
                creationflags = subprocess.CREATE_NO_WINDOW

            self._audio_mpv_process = subprocess.Popen(
                mpv_cmd,
                creationflags=creationflags,
                shell=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self.audio_started = True
            print(f"  开始播放音频 (PID: {self._audio_mpv_process.pid})")
        except Exception as e:
            print(f"音频播放失败: {e}")
            import traceback
            traceback.print_exc()

    def run_main_loop(self):
        """运行主事件循环"""
        self.ui_ready.set()
        print("UI准备就绪")

    def play(self):
        """播放所有音符事件"""
        if not self.notes:
            print("没有可播放的音符")
            return

        print("\n=== 准备开始播放 ===")
        print("UI和音频都已准备就绪")

        try:
            _seed = getattr(self, 'global_random_seed', None)
            if _seed is not None:
                random.seed(int(_seed))
                print(f"[随机种子] 已使用全局种子初始化 random: {_seed}")
            else:
                print("[随机种子] 未设置全局种子，使用系统随机")
        except Exception as _e:
            print(f"[随机种子] 初始化失败: {_e}")

        self._start_watchdog()

        # === 全面预热窗口系统 ===
        print("正在全面预热窗口系统...")
        warmup_cze = {
            'window_type': 'info',
            'window_title': 'xxdz Itoc',
            'window_content': '本弹窗程序开发工具使用 xxdz Itoc 开发~',
            'window_position': {'type': 'screen', 'screen_coords': {'coord_type': 'abs', 'x_abs': '0', 'y_abs': '0'}}
        }
        warmup_popup = RegularPopup(self, warmup_cze, '预加热', 'info', 100, '', '')
        QApplication.processEvents()
        time.sleep(0.05)
        QApplication.processEvents()
        warmup_popup.close()
        QApplication.processEvents()
        print("预热完成。")

        if DEBUG_SHOW_ARRAY_LINES and self.array_runtime.arrays:
            _any_debug = False
            for _a in self.array_runtime.arrays:
                if isinstance(_a, dict) and _a.get('debug_line', False):
                    _any_debug = True
                    break
            if _any_debug:
                try:
                    self.array_debug_overlay = ArrayLineDebugOverlay(self, self.array_runtime)
                    self.array_debug_overlay.show()
                    self.array_debug_overlay.raise_()
                except Exception as _e:
                    print(f"[阵列调试] 显示失败: {_e}")
                    self.array_debug_overlay = None

        _enabled_notes = []
        _disabled_note_count = 0
        for _n in self.notes:
            if isinstance(_n, dict) and _n.get('disabled', False) is True:
                _disabled_note_count += 1
                continue
            _enabled_notes.append(_n)

        _enabled_commands = []
        _disabled_cmd_count = 0
        for _c in self.global_commands:
            if isinstance(_c, dict) and _c.get('disabled', False) is True:
                _disabled_cmd_count += 1
                continue
            _enabled_commands.append(_c)

        sorted_notes = sorted(_enabled_notes, key=lambda x: x.get('start_s', 0))
        all_events = []

        for i, note in enumerate(sorted_notes, 1):
            if 'cze_makers' in note:
                start_s = note.get('start_s', 0)
                duration_s = note.get('duration_s', 0)
                cze = note['cze_makers']
                window_type = cze.get('window_type', 'info')
                window_title = cze.get('window_title', '')
                note['duration_s'] = duration_s
                all_events.append({
                    'type': 'note',
                    'index': i,
                    'start_s': start_s,
                    'title': window_title,
                    'note': note,
                    'window_type': window_type,
                    'trigger_time': start_s,
                })

        for i, cmd in enumerate(_enabled_commands, 1):
            all_events.append({
                'type': 'command',
                'index': i,
                'start_s': cmd.get('time_s', 0),
                'command': cmd.get('command', ''),
                'description': cmd.get('description', '全局命令'),
                'trigger_time': cmd.get('time_s', 0)
            })

        all_events.sort(key=lambda x: x['start_s'])
        print(f"总共 {len(all_events)} 个事件\n=== 开始同步播放 ===")

        # ===== 关键修复：先立刻启动音频，让音乐尽早发声 =====
        self.start_audio_playback()

        # 给 mpv 几十毫秒的时间去初始化音频输出并起播，然后再记录时间基准，确保弹窗不抢跑
        time.sleep(0.15)

        self.start_time = time.time()

        def event_scheduler():
            try:
                for event in all_events:
                    if not self.running:
                        return

                    wait_time = event['trigger_time']
                    if wait_time > 0:
                        elapsed = time.time() - self.start_time
                        sleep_time = max(0, wait_time - elapsed)
                        if sleep_time > 0:
                            time.sleep(sleep_time)

                    if not self.running:
                        return

                    elapsed_time = time.time() - self.start_time

                    if event['type'] == 'note':
                        print(f"[音符 {event['index']}] 在 {elapsed_time:.3f} 秒显示弹窗 (标题: {event['title']})")
                        from functools import partial
                        QTimer.singleShot(0, partial(self.create_window_now, event['note']))

                    elif event['type'] == 'command':
                        print(f"[命令 {event['index']}] 在 {elapsed_time:.3f} 秒执行全局命令")
                        from functools import partial
                        QTimer.singleShot(0, partial(self.execute_command, event['command']))

                if self.running:
                    print("\n=== Itoc播放完成 ===")

            except Exception as e:
                if self.running:
                    print(f"事件调度器出错: {e}")

        scheduler_thread = threading.Thread(target=event_scheduler, daemon=True)
        scheduler_thread.start()

    def _start_watchdog(self):
        """启动看门狗进程：主程序死亡后清理其启动的 mpv 子进程"""
        if sys.platform != 'win32':
            return
        try:
            import ctypes
            kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
            kernel32.CreateMutexW.restype = ctypes.c_void_p
            kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            self._watchdog_mutex_name = f"itoc_wd_{os.getpid()}_{random.randint(100000, 999999)}"
            self._watchdog_mutex = kernel32.CreateMutexW(None, False, self._watchdog_mutex_name)
            if not self._watchdog_mutex:
                return
            if getattr(sys, 'frozen', False):
                cmd = [sys.executable, '--itoc-watchdog', self._watchdog_mutex_name, str(os.getpid())]
            else:
                cmd = [sys.executable, os.path.abspath(__file__), '--itoc-watchdog',
                       self._watchdog_mutex_name, str(os.getpid())]
            self._watchdog_process = subprocess.Popen(
                cmd, creationflags=subprocess.CREATE_NO_WINDOW,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
        except Exception:
            self._watchdog_process = None

    def exit_program(self):
        """退出程序"""
        self.running = False
        self.stop_video_player()
        try:
            self._kill_all_mpv_processes()
        except Exception:
            pass
        self._clear_all_effect_layers()
        if self.adjust_layer_timer:
            self.adjust_layer_timer.stop()
            self.adjust_layer_timer = None

        try:
            if self.array_debug_overlay:
                self.array_debug_overlay.close()
                self.array_debug_overlay.deleteLater()
                self.array_debug_overlay = None
        except Exception:
            pass

        try:
            audio_proc = getattr(self, '_audio_mpv_process', None)
            if audio_proc is not None and audio_proc.poll() is None:
                audio_proc.terminate()
                try:
                    audio_proc.wait(timeout=2)
                except Exception:
                    try:
                        audio_proc.kill()
                    except Exception:
                        pass
            self._audio_mpv_process = None
            self._audio_mpv_ipc_pipe = None
        except Exception:
            pass

        if self.command_executor:
            self.command_executor.execute_close_all_popups("sequential=True")
            for _ in range(10):
                QApplication.processEvents()
                time.sleep(0.05)

        self.current_windows.clear()
        self.named_windows.clear()
        self.command_executor.window_groups.clear()
        self.command_executor.window_classes.clear()

        try:
            wp = getattr(self, '_watchdog_process', None)
            if wp is not None and wp.poll() is None:
                wp.terminate()
                try:
                    wp.wait(timeout=2)
                except Exception:
                    wp.kill()
            self._watchdog_process = None
            m = getattr(self, '_watchdog_mutex', None)
            if m:
                import ctypes
                k32 = ctypes.WinDLL('kernel32', use_last_error=True)
                k32.CloseHandle.argtypes = [ctypes.c_void_p]
                k32.CloseHandle(ctypes.c_void_p(m))
                self._watchdog_mutex = None
        except Exception:
            pass

        QTimer.singleShot(200, QApplication.quit)

    # ==================== 调整图层系统方法 ====================

    def _start_adjust_layer_timer(self):
        if self.adjust_layer_timer is None:
            self.adjust_layer_timer = QTimer()
            self.adjust_layer_timer.timeout.connect(self._check_adjust_layers)
            self.adjust_layer_timer.start(100)

    def _check_adjust_layers(self):
        if not self.adjust_layers or not self.start_time:
            return
        current_time = time.time() - self.start_time
        to_activate = []
        to_deactivate = []
        for layer in self.adjust_layers:
            if isinstance(layer, dict) and layer.get('disabled', False) is True:
                continue
            layer_id = layer.get('id')
            start_s = layer.get('start_s', 0)
            duration_s = layer.get('duration_s', 0)
            end_s = start_s + duration_s if duration_s > 0 else start_s + 999999
            is_active = layer_id in self.active_effect_layers
            if start_s <= current_time <= end_s:
                if not is_active:
                    to_activate.append(layer)
            else:
                if is_active:
                    to_deactivate.append(layer_id)
        for layer in to_activate:
            self._activate_effect_layer(layer)
        for layer_id in to_deactivate:
            self._deactivate_effect_layer(layer_id)

    def _activate_adjust_layers_for_class(self, window_class):
        if not self.adjust_layers:
            return
        for layer in self.adjust_layers:
            if isinstance(layer, dict) and layer.get('disabled', False) is True:
                continue
            target_class = layer.get('target_class', '')
            if target_class and target_class == window_class:
                layer_id = layer.get('id')
                if layer_id not in self.active_effect_layers:
                    self._activate_effect_layer(layer)

    def _activate_effect_layer(self, layer):
        try:
            layer_id = layer.get('id')
            if layer_id in self.active_effect_layers:
                return
            effect_params = layer.get('effect_params', {})
            from PyQt5.QtWidgets import QApplication
            from PyQt5.QtCore import QRect
            import random
            EffectLayerClass = globals().get('EffectLayer')
            if EffectLayerClass is None:
                return
            effect_layer = EffectLayerClass()
            effect_layer.setAttribute(Qt.WA_TranslucentBackground)
            effect_layer.setStyleSheet("background: transparent;")
            mode = effect_params.get('mode', '故障')
            effect_layer.effect_mode = mode
            effect_layer.glitch_strength = effect_params.get('glitch_strength', 10)
            effect_layer.pixel_size = effect_params.get('pixel_size', 8)
            effect_layer.intensity = effect_params.get('intensity', 5)
            effect_layer.use_local_effect = effect_params.get('local_enabled', True)

            border_enabled = effect_params.get('border_enabled', True)
            intercept_enabled = effect_params.get('intercept_enabled', False)
            effect_layer.set_border_enabled(border_enabled)
            effect_layer.set_intercept_enabled(intercept_enabled)

            try:
                from PyQt5.QtGui import QColor
                color = QColor(effect_params.get('color', '#00FF00'))
                if color.isValid():
                    h = color.hue()
                    s = color.saturation()
                    v = color.value()
                    if s < 30:
                        offset_color = QColor.fromHsv((h + 30) % 360, 200, min(255, v + 50))
                        block_color = QColor.fromHsv((h + 180) % 360, 200, min(255, v + 50))
                    else:
                        offset_color = QColor.fromHsv((h + 30) % 360, s, min(255, v + 50))
                        block_color = QColor.fromHsv((h + 180) % 360, s, min(255, v + 50))
                    effect_layer.set_glitch_colors(color, offset_color, block_color)
                else:
                    effect_layer.set_glitch_colors(QColor(0, 255, 0), QColor(255, 0, 255), QColor(0, 255, 255))
            except Exception:
                from PyQt5.QtGui import QColor
                effect_layer.set_glitch_colors(QColor(0, 255, 0), QColor(255, 0, 255), QColor(0, 255, 255))

            screen = QApplication.primaryScreen()
            if screen:
                screen_w = screen.geometry().width()
                screen_h = screen.geometry().height()
                if effect_params.get('local_enabled', True):
                    w_pct = max(0, min(100, effect_params.get('area_width', 30)))
                    h_pct = max(0, min(100, effect_params.get('area_height', 30)))
                    x_pct = max(0, min(100, effect_params.get('area_x', 0)))
                    y_pct = max(0, min(100, effect_params.get('area_y', 0)))
                    if w_pct == 0 or h_pct == 0:
                        w_pct, h_pct = 30, 30
                        x_pct, y_pct = random.randint(0, 70), random.randint(0, 70)
                    effect_layer.set_effect_rect_percent(x_pct, y_pct, w_pct, h_pct)
                else:
                    effect_layer.set_effect_rect_percent(0, 0, 100, 100)
            _final_geometry = screen.geometry() if screen else QRect(0, 0, 1920, 1080)
            effect_layer.setGeometry(_final_geometry)
            effect_layer.screen_width = screen_w if screen else 1920
            effect_layer.screen_height = screen_h if screen else 1080

            _transition = layer.get("transition", {})
            _initial_applied = False
            if _transition and self.transition_manager:
                _initial_applied = self.transition_manager.apply_enter_initial_state(
                    effect_layer, _transition, _final_geometry, 1.0
                )
            if not _initial_applied:
                effect_layer.setWindowOpacity(1.0)

            effect_layer.show()
            effect_layer.raise_()

            try:
                layer_class = layer.get('window_class', '').strip() if isinstance(layer.get('window_class', ''), str) else ''
                layer_group = layer.get('window_group', '').strip() if isinstance(layer.get('window_group', ''), str) else ''
                if layer_class:
                    effect_layer._class_name = layer_class
                effect_layer._class_destroy_mode = layer.get('window_class_destroy_mode', effect_params.get('window_class_destroy_mode', 'destroy'))
                effect_layer._is_effect_layer = True
                if layer_class:
                    self.command_executor.register_window_class(effect_layer, layer_class)
                    self.named_windows[layer_class] = effect_layer
                if layer_group:
                    self.command_executor.register_window_group(effect_layer, layer_group)
            except Exception:
                pass

            self.active_effect_layers[layer_id] = effect_layer
            if not hasattr(effect_layer, '_timer_started'):
                effect_layer._timer_started = True
                effect_layer.timer = QTimer(effect_layer)
                effect_layer.timer.timeout.connect(effect_layer.update_animation)
                effect_layer.timer.start(50)

            try:
                transition = layer.get("transition", {})
                if transition and isinstance(transition, dict) and "enter" in transition:
                    enter_config = transition.get("enter")
                    if isinstance(enter_config, str):
                        enter_config = {"type": enter_config}
                    if enter_config and isinstance(enter_config, dict):
                        anim_type = enter_config.get("type", "")
                        effect_layer._target_x = effect_layer.x()
                        effect_layer._target_y = effect_layer.y()
                        target_rect = effect_layer.geometry()
                        anchor = anim_type.split("_")[1] if anim_type.startswith("expand_") else None
                        if self.transition_manager:
                            self.transition_manager.play_enter_animation(effect_layer, enter_config, target_rect, anchor)
            except Exception:
                pass
        except Exception as e:
            print(f"[调整图层] 激活特效层失败: {e}")

    def _deactivate_effect_layer(self, layer_id):
        try:
            if layer_id not in self.active_effect_layers:
                return
            effect_layer = self.active_effect_layers[layer_id]
            if not effect_layer:
                del self.active_effect_layers[layer_id]
                return
            exit_config = None
            for layer in getattr(self, 'adjust_layers', []):
                if isinstance(layer, dict) and layer.get('id') == layer_id:
                    transition = layer.get('transition', {})
                    if isinstance(transition, dict) and 'exit' in transition:
                        exit_config = transition.get('exit')
                    break
            try:
                for cls_name, wins in list(self.command_executor.window_classes.items()):
                    if effect_layer in wins:
                        wins.remove(effect_layer)
                        if not wins:
                            del self.command_executor.window_classes[cls_name]
                for grp_name, wins in list(self.command_executor.window_groups.items()):
                    if effect_layer in wins:
                        wins.remove(effect_layer)
                        if not wins:
                            del self.command_executor.window_groups[grp_name]
                for name, win in list(self.named_windows.items()):
                    if win is effect_layer:
                        del self.named_windows[name]
                if effect_layer in self.current_windows:
                    self.current_windows.remove(effect_layer)
            except Exception:
                pass
            del self.active_effect_layers[layer_id]

            def _finalize_close():
                try:
                    if hasattr(effect_layer, 'timer') and effect_layer.timer:
                        effect_layer.timer.stop()
                    effect_layer.close()
                    effect_layer.deleteLater()
                except Exception:
                    pass

            if exit_config and self.transition_manager:
                if isinstance(exit_config, str):
                    exit_config = {"type": exit_config}
                if isinstance(exit_config, dict):
                    self.transition_manager.play_exit_animation(effect_layer, exit_config, _finalize_close)
                    return
            _finalize_close()
        except Exception:
            pass

    def _clear_all_effect_layers(self):
        for layer_id in list(self.active_effect_layers.keys()):
            self._deactivate_effect_layer(layer_id)
        self.active_effect_layers.clear()

    def _create_effect_layer_class(self):
        return EffectLayer

    def _bind_adjust_layer_cleanup(self, popup, window_class):
        if not popup:
            return
        original_close = getattr(popup, 'closeEvent', None)

        def wrapped_close(event):
            self._deactivate_adjust_layers_for_class(window_class)
            if original_close:
                original_close(event)
            else:
                event.accept()

        popup.closeEvent = wrapped_close

    def _deactivate_adjust_layers_for_class(self, window_class):
        if not self.adjust_layers:
            return
        for layer in self.adjust_layers:
            target_class = layer.get('target_class', '')
            if target_class == window_class:
                layer_id = layer.get('id')
                if layer_id in self.active_effect_layers:
                    self._deactivate_effect_layer(layer_id)

    def run(self):
        print("=" * 50)
        print("检查 launch_info.json 信号文件...")
        signal_data = self._try_load_from_signal_file()
        if signal_data is not None:
            if self._apply_czedata_dict(signal_data):
                self._start_playback()
                return

        print("信号文件未命中，检查 CZEDATA_CONTENT 占位符...")
        global CZEDATA_CONTENT
        if CZEDATA_CONTENT is not None:
            if self.load_czedata(None):
                self._start_playback()
                return

        filename = "runcze.CzeData"
        if not os.path.exists(filename):
            alt_names = ["runcze.CzeData", "runcze.czedata", "RUNCZE.CZEDATA"]
            for alt_name in alt_names:
                if os.path.exists(alt_name):
                    filename = alt_name
                    break

        print(f"从文件加载: {filename}")
        if self.load_czedata(filename):
            self._start_playback()
        else:
            print("请确保文件存在且格式正确")
            preload_thread = threading.Thread(target=self.preload_images, daemon=True)
            preload_thread.start()
            audio_thread = threading.Thread(target=self.init_audio, daemon=True)
            audio_thread.start()
            video_preheat_thread = threading.Thread(target=self.preheat_video_player, daemon=True)
            video_preheat_thread.start()
            QTimer.singleShot(0, self._start_adjust_layer_timer)
            QTimer.singleShot(0, self.run_main_loop)
            self.ui_ready.wait(timeout=5.0)
            self.audio_ready.wait(timeout=5.0)
            preload_thread.join(timeout=5.0)
            self.play()

    def _start_playback(self):
        try:
            _md = getattr(self, 'metadata', None) or {}
            if _md:
                print("=" * 50)
                print("[作品信息] 作品名称:", _md.get('work_name', '') or '（未设置）')
                print("[作品信息] 作者:", _md.get('author', '') or '（未设置）')
                print("[作品信息] 制作时间:", _md.get('created_time', '') or '（未设置）')
                print("[作品信息] 版权:", _md.get('copyright', '') or '（未设置）')
                print("=" * 50)
            else:
                print("[作品信息] 该作品未设置元数据")
        except Exception:
            pass
        preload_thread = threading.Thread(target=self.preload_images, daemon=True)
        preload_thread.start()
        audio_thread = threading.Thread(target=self.init_audio, daemon=True)
        audio_thread.start()
        QTimer.singleShot(0, self._start_adjust_layer_timer)
        QTimer.singleShot(0, self.run_main_loop)
        self.ui_ready.wait(timeout=5.0)
        self.audio_ready.wait(timeout=5.0)
        preload_thread.join(timeout=5.0)
        self.play()


def _run_watchdog(mutex_name, parent_pid):
    if sys.platform != 'win32':
        return
    import ctypes
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.OpenMutexW.restype = ctypes.c_void_p
    kernel32.OpenMutexW.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_wchar_p]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    try:
        while True:
            time.sleep(3)
            h = kernel32.OpenMutexW(0x00100000, False, mutex_name)
            if h:
                kernel32.CloseHandle(h)
                continue
            if ctypes.get_last_error() == 2:
                break
    except Exception:
        pass
    try:
        result = subprocess.run(
            ['wmic', 'process', 'where', f"name='mpv.exe' and ParentProcessId={parent_pid}", 'get', 'ProcessId'],
            capture_output=True, text=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW
        )
        for line in result.stdout.splitlines():
            line = line.strip()
            if line.isdigit():
                subprocess.run(['taskkill', '/F', '/PID', line], capture_output=True, timeout=5,
                               creationflags=subprocess.CREATE_NO_WINDOW)
    except Exception:
        pass


from PyQt5.QtCore import QObject, pyqtSignal


class _AvatarDownloader(QObject):
    finished = pyqtSignal(object)

    def __init__(self, url):
        super().__init__()
        self.url = url

    def start(self):
        import threading
        threading.Thread(target=self._worker, daemon=True).start()

    def _worker(self):
        data = None
        req_url = self.url
        if req_url.endswith(".avif"):
            req_url = req_url[:-5] + ".jpg"
        if req_url.startswith("http://"):
            req_url = "https://" + req_url[7:]

        try:
            import urllib.request
            import urllib.error
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Referer": "https://www.bilibili.com/"
            }
            req = urllib.request.Request(req_url, headers=headers)
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = resp.read(5 * 1024 * 1024)
        except Exception as e:
            print(f"[关于该作品] 下载失败: {e}")

        from PyQt5.QtGui import QPixmap
        pixmap = QPixmap()
        if data and pixmap.loadFromData(data):
            _AVATAR_CACHE[self.url] = pixmap
            self.finished.emit(pixmap)
        else:
            _AVATAR_CACHE[self.url] = None
            self.finished.emit(None)


_AVATAR_CACHE = {}


def _download_avatar_async(url, callback):
    if url in _AVATAR_CACHE:
        from PyQt5.QtCore import QTimer
        QTimer.singleShot(0, lambda: callback(_AVATAR_CACHE[url]))
        return
    if not hasattr(_download_avatar_async, "_active_downloaders"):
        _download_avatar_async._active_downloaders = []
    dl = _AvatarDownloader(url)
    _download_avatar_async._active_downloaders.append(dl)

    def on_finish(pixmap):
        callback(pixmap)
        if dl in _download_avatar_async._active_downloaders:
            _download_avatar_async._active_downloaders.remove(dl)

    dl.finished.connect(on_finish)
    dl.start()


def show_about_work_dialog(player):
    try:
        from PyQt5.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel,
                                     QPushButton, QWidget, QFormLayout, QGroupBox, QScrollArea, QFrame)
        from PyQt5.QtCore import Qt, QTimer
        from PyQt5.QtGui import QPixmap, QFont

        metadata = getattr(player, "metadata", None) or {}
        dlg = QDialog(None)
        dlg.setWindowTitle("关于该作品")
        dlg.setMinimumWidth(520)

        # 关键 1：加上 WindowContextHelpButtonHint，让右上角出现 ? 按钮
        dlg.setWindowFlags(dlg.windowFlags() | Qt.WindowStaysOnTopHint | Qt.WindowContextHelpButtonHint)
        dlg.setFont(QFont("Microsoft YaHei", 9))

        # 关键 2：设置整个窗口的“这是什么”提示文本
        dlg.setWhatsThis("本软件使用 xxdz_Itoc 开发~")

        main_layout = QVBoxLayout(dlg)
        main_layout.setContentsMargins(16, 16, 16, 16)
        main_layout.setSpacing(12)

        top_layout = QHBoxLayout()
        top_layout.setSpacing(16)

        avatar_label = QLabel(dlg)
        avatar_label.setFixedSize(96, 96)
        avatar_label.setAlignment(Qt.AlignCenter)
        avatar_label.setStyleSheet(
            "background-color: #f5f5f5; border: 1px solid #ddd; color: #888; border-radius: 4px;")
        avatar_label.setText("无头像")

        avatar_mode = metadata.get("avatar_mode", "none") or "none"
        avatar_value = metadata.get("avatar_value", "") or ""

        if avatar_mode == "local" and avatar_value:
            local_path = player.find_image_file(avatar_value) if hasattr(player, 'find_image_file') else avatar_value
            if local_path and os.path.exists(local_path):
                pix = QPixmap(local_path)
                if not pix.isNull():
                    pix = pix.scaled(96, 96, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                    avatar_label.setPixmap(pix)
                    avatar_label.setStyleSheet("background: transparent; border: none;")
                else:
                    avatar_label.setText("图片损坏")
            else:
                avatar_label.setText("文件丢失")
        elif avatar_mode == "url" and avatar_value:
            if avatar_value in _AVATAR_CACHE:
                pix = _AVATAR_CACHE[avatar_value]
                if pix:
                    pix = pix.scaled(96, 96, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                    avatar_label.setPixmap(pix)
                    avatar_label.setStyleSheet("background: transparent; border: none;")
                else:
                    avatar_label.setText("加载失败")
            else:
                avatar_label.setText("加载中...")

                def on_download_done(pixmap):
                    if pixmap:
                        pix = pixmap.scaled(96, 96, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                        avatar_label.setPixmap(pix)
                        avatar_label.setStyleSheet("background: transparent; border: none;")
                    else:
                        avatar_label.setText("加载失败")

                _download_avatar_async(avatar_value, on_download_done)

        top_layout.addWidget(avatar_label, 0, Qt.AlignTop)

        form_widget = QWidget(dlg)
        form_layout = QFormLayout(form_widget)
        form_layout.setContentsMargins(0, 0, 0, 0)
        form_layout.setLabelAlignment(Qt.AlignRight | Qt.AlignTop)
        form_layout.setSpacing(6)

        def _add_row(label_text, value_text, is_link=False):
            if not value_text:
                value_text = "（未填写）"
            lbl_val = QLabel(value_text)
            lbl_val.setWordWrap(True)
            if is_link and value_text.startswith("http"):
                lbl_val.setTextFormat(Qt.RichText)
                lbl_val.setText(
                    f"<a href='{value_text}' style='color: #0078D7; text-decoration: none;'>{value_text}</a>")
                lbl_val.setOpenExternalLinks(True)
            form_layout.addRow(f"<b>{label_text}：</b>", lbl_val)

        _add_row("作品名称", metadata.get("work_name", ""))
        _add_row("作者", metadata.get("author", ""))
        _add_row("个人主页", metadata.get("homepage", ""), is_link=True)

        ALLOW_LABELS = {"pending": "待定", "yes": "是", "no": "否"}
        _add_row("是否允许二创", ALLOW_LABELS.get(metadata.get("allow_second_creation", "pending"), "待定"))
        _add_row("是否允许商用", ALLOW_LABELS.get(metadata.get("allow_commercial", "pending"), "待定"))
        _add_row("版权", metadata.get("copyright", ""))
        _add_row("制作时间", metadata.get("created_time", ""))

        top_layout.addWidget(form_widget, 1)
        main_layout.addLayout(top_layout)

        extra_links = metadata.get("extra_links", []) or []
        valid_links = [(item.get("name", "").strip(), item.get("url", "").strip()) for item in extra_links if
                       isinstance(item, dict)]

        if valid_links:
            links_group = QGroupBox("附加链接", dlg)
            links_layout = QVBoxLayout(links_group)
            for lname, lurl in valid_links:
                display_name = lname or lurl
                if lurl:
                    lbl = QLabel(f"<a href='{lurl}' style='color: #0078D7; text-decoration: none;'>{display_name}</a>")
                    lbl.setTextFormat(Qt.RichText)
                    lbl.setOpenExternalLinks(True)
                else:
                    lbl = QLabel(f"<b>{lname}</b>")
                lbl.setWordWrap(True)
                links_layout.addWidget(lbl)
            main_layout.addWidget(links_group)

        desc = metadata.get("description", "") or ""
        desc_group = QGroupBox("作品简介", dlg)
        desc_layout = QVBoxLayout(desc_group)

        if desc:
            desc_lbl = QLabel(desc)
            desc_lbl.setWordWrap(True)
            desc_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            desc_scroll = QScrollArea()
            desc_scroll.setWidgetResizable(True)
            desc_scroll.setFrameShape(QFrame.NoFrame)
            desc_scroll.setWidget(desc_lbl)
            desc_scroll.setMinimumHeight(60)
            desc_scroll.setMaximumHeight(120)
            desc_scroll.setStyleSheet("background: transparent;")
            desc_layout.addWidget(desc_scroll)
        else:
            lbl = QLabel("（未填写）")
            lbl.setStyleSheet("color: #888;")
            desc_layout.addWidget(lbl)

        main_layout.addWidget(desc_group)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        ok_btn = QPushButton("关闭", dlg)
        ok_btn.setFixedWidth(96)
        ok_btn.setDefault(True)
        ok_btn.clicked.connect(dlg.accept)
        btn_row.addWidget(ok_btn)
        main_layout.addLayout(btn_row)

        dlg.exec_()
    except Exception as e:
        print(f"[关于该作品] 打开窗口失败: {e}")
        import traceback
        traceback.print_exc()


def main():
    """主函数"""
    try:
        if getattr(sys, 'frozen', False):
            _app_dir = os.path.dirname(os.path.abspath(sys.executable))
        else:
            _app_dir = os.path.dirname(os.path.abspath(__file__))
        os.chdir(_app_dir)
    except Exception:
        pass

    if len(sys.argv) >= 4 and sys.argv[1] == '--itoc-watchdog':
        _run_watchdog(sys.argv[2], int(sys.argv[3]))
        return

    def global_exception_hook(exc_type, exc_value, exc_tb):
        import traceback
        traceback.print_exception(exc_type, exc_value, exc_tb)

    sys.excepthook = global_exception_hook

    mutex_name = "CzeData_Itoc_Player_SingleInstance_Mutex"
    try:
        mutex = win32event.CreateMutex(None, False, mutex_name)
        if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
            return
    except Exception:
        mutex = None

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    try:
        icon_path = os.path.join("ico", "zhanwei.ico")
        if os.path.exists(icon_path):
            app.setWindowIcon(QIcon(icon_path))
    except:
        pass

    player = CzePlayer()

    try:
        if sys.platform == 'win32':
            tray_icon = QSystemTrayIcon(app)
            try:
                icon_path = os.path.join("ico", "RUNcze.ico")
                if os.path.exists(icon_path):
                    tray_icon.setIcon(QIcon(icon_path))
                else:
                    tray_icon.setIcon(app.style().standardIcon(QStyle.SP_ComputerIcon))
            except:
                tray_icon.setIcon(app.style().standardIcon(QStyle.SP_ComputerIcon))

            tray_icon.setToolTip("xxdz Itoc 弹窗程序")

            menu = QMenu()
            info_action = QAction("本程序使用 xxdz Itoc 编写", None)
            info_action.triggered.connect(lambda: webbrowser.open("https://xxdz-official.github.io/xxdz-Itoc/OwO.html"))
            menu.addAction(info_action)

            about_work_action = QAction("关于该作品", None)
            about_work_action.triggered.connect(lambda: show_about_work_dialog(player))
            menu.addAction(about_work_action)

            menu.addSeparator()

            exit_action = QAction("退出", None)
            exit_action.triggered.connect(lambda: (player.exit_program(), app.quit()))
            menu.addAction(exit_action)

            tray_icon.setContextMenu(menu)
            tray_icon.show()
    except Exception:
        pass

    player.run()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()