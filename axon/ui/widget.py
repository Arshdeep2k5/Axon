"""
axon/ui/widget.py
─────────────────
Axon — Apple-grade UI. One window, two states.

ORB     56 × 56 px  deep-glass sphere with specular highlight, always-on-top
        hover → chain pills bloom in a gentle arc
        click → morphs into chat panel

CHAT    380 × 560 px  frosted glass panel anchored to orb corner
        iMessage-style bubbles  ·  floating input pill  ·  macOS traffic lights
        Esc or ⌃ button → morphs back to orb

Design language
  • Colours    macOS Ventura / iOS 17 dark palette
  • Motion     OutQuart expand (280 ms), InQuart collapse (220 ms),
               OutBack bloom per item (300 ms, 35 ms stagger)
  • Surfaces   near-black glass (#16161e, 94% opaque) + 18/255 white border
  • Typography SF Pro Text / Segoe UI, medium weight
  • Bubbles    user = #0a84ff pill  ·  agent = #1c1c2e pill
"""
from __future__ import annotations

import logging, math, queue, threading
from typing import Callable

from PyQt6.QtCore import (
    Qt, QTimer, QPropertyAnimation, QEasingCurve,
    QPoint, QPointF, QRectF, QRect,
    pyqtProperty, pyqtSignal, QObject, QSize,
)
from PyQt6.QtGui import (
    QColor, QPainter, QPainterPath, QFont, QFontMetrics, QFontDatabase,
    QRadialGradient, QLinearGradient, QPen, QBrush,
    QTextCursor, QTextCharFormat, QTextBlockFormat,
)
from PyQt6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QScrollArea,
    QTextEdit, QLabel, QPushButton, QFrame, QDialog, QLineEdit,
    QSizePolicy, QSpacerItem,
)

from config import AGENT_NAME, USER_NAME
from axon.core.llm    import select_best_model, set_model, is_running
from axon.core.memory import ConversationMemory
from axon.core.monitor import SystemMonitor
from axon.tools.base   import ToolRegistry
from axon.tools.chains import load_chains, match_chain, list_chains, save_chain
from axon.tools.system import (
    AppOpen, AppClose, FileOpen, FileCreate, FileDelete,
    FolderCreate, FolderOpen, BrowserOpen, BrowserSearch,
    KeyboardType, KeyboardHotkey, MouseClick,
    ShellRun, SpotifyPlay, SpotifyPause, SpotifyVolume,
    PcPerformance, PcBalanced, PcKillProcess, Notify, Screenshot,
)
from axon.tools.search  import WebSearch, DeepResearch
from axon.agent.prompt  import build_system_prompt
from axon.agent.loop    import (
    AgentLoop, TokenEvent, ToolStartEvent, ToolResultEvent,
    ApprovalRequestEvent, ErrorEvent, FinalReplyEvent,
)
from axon.agent.parser import ToolCall

log = logging.getLogger("axon.ui")

# ── Palette ────────────────────────────────────────────────────────────────────
_BG          = QColor("#0d0d10")
_GLASS       = QColor(20, 20, 28, 242)
_GLASS_LIGHT = QColor(30, 30, 42, 200)
_GLASS_INPUT = QColor(26, 26, 36, 230)
_BORDER      = QColor(255, 255, 255, 18)
_BORDER_MED  = QColor(255, 255, 255, 28)
_TEXT        = QColor("#f2f2f7")
_TEXT2       = QColor("#8e8e93")
_TEXT3       = QColor("#48484a")
_BLUE        = QColor("#0a84ff")
_BLUE_L      = QColor("#409cff")
_GREEN       = QColor("#30d158")
_ORANGE      = QColor("#ff9f0a")
_RED         = QColor("#ff453a")
_USER_BG     = QColor(10, 132, 255, 255)
_AGENT_BG    = QColor(28, 28, 44, 255)
_TOOL_FG     = QColor("#30d158")
_SPEC        = QColor(255, 255, 255, 75)

# ── Orb geometry ───────────────────────────────────────────────────────────────
_ORB_R     = 28
_ITEM_R    = 20
_ADD_R     = 15
_ORBIT     = 90
_PILL_W    = 130    # max pill extension px (grows leftward from dot)

# Canvas: orb at right, items fan left. Wide enough for pill extensions.
_OW        = 300    # canvas width  (pill can extend ~130px left of dot)
_OH        = 280    # canvas height (160° arc needs ~260px vertical span)
_OCX       = 248    # orb centre x — right side
_OCY       = 140    # orb centre y — vertically centred

_ARC_S     = 100.0  # top item (upper-left)
_ARC_E     = 260.0  # bottom item (lower-left)

_HOVER_MS  = 130
_FOLD_MS   = 170
_BLOOM_MS  = 310
_STAGGER   = 38

# ── Chat geometry ──────────────────────────────────────────────────────────────
_CW        = 380
_CH        = 560
_EXPAND_MS = 260
_COLLAP_MS = 200

QMAX = 16777215


# ══════════════════════════════════════════════════════════════════════════════
# Tiny float animator
# ══════════════════════════════════════════════════════════════════════════════

class _FA(QObject):
    def __init__(self, repaint: Callable, parent=None):
        super().__init__(parent)
        self._v = 0.0; self._cb = repaint
        self._a = QPropertyAnimation(self, b"v", self)

    def _gv(self): return self._v
    def _sv(self, x):
        self._v = max(0.0, min(1.0, x)); self._cb()
    v = pyqtProperty(float, fget=_gv, fset=_sv)

    def to(self, end: float, ms: int, ease: QEasingCurve.Type, delay=0):
        def go():
            self._a.stop()
            self._a.setEasingCurve(ease)
            self._a.setDuration(ms)
            self._a.setStartValue(self._v)
            self._a.setEndValue(end)
            self._a.start()
        QTimer.singleShot(delay, go)

    def bloom(self, delay=0):
        self.to(1.0, _BLOOM_MS, QEasingCurve.Type.OutBack, delay)

    def fold(self, delay=0):
        self.to(0.0, 160, QEasingCurve.Type.InCubic, delay)


# ══════════════════════════════════════════════════════════════════════════════
# iMessage-style bubble widget
# ══════════════════════════════════════════════════════════════════════════════

class _Bubble(QWidget):
    """Single message bubble — user (right, blue) or agent/tool (left, dark)."""

    def __init__(self, text: str, role: str, parent=None):
        super().__init__(parent)
        self._role = role   # "user" | "agent" | "tool" | "system" | "warn"
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(12, 3, 12, 3)
        outer.setSpacing(0)

        lbl = QLabel(text)
        lbl.setWordWrap(True)
        lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lbl.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)

        if role == "user":
            lbl.setStyleSheet(
                "color:#ffffff;"
                "font-family:'SF Pro Text','Segoe UI';font-size:13px;"
                "background:transparent;padding:8px 12px;"
            )
            lbl.setMaximumWidth(280)
            outer.addStretch()
            outer.addWidget(lbl)
            self._is_right = True
        elif role == "agent":
            lbl.setStyleSheet(
                f"color:{_TEXT.name()};"
                "font-family:'SF Pro Text','Segoe UI';font-size:13px;"
                "background:transparent;padding:8px 12px;"
            )
            lbl.setMaximumWidth(300)
            outer.addWidget(lbl)
            outer.addStretch()
            self._is_right = False
        elif role == "tool":
            lbl.setStyleSheet(
                f"color:{_TOOL_FG.name()};"
                "font-family:'SF Mono','Consolas';font-size:11px;"
                "background:transparent;padding:3px 14px;"
            )
            lbl.setMaximumWidth(340)
            outer.addWidget(lbl)
            outer.addStretch()
            self._is_right = False
        elif role == "warn":
            lbl.setStyleSheet(
                f"color:{_RED.name()};"
                "font-family:'SF Pro Text','Segoe UI';font-size:12px;"
                "background:transparent;padding:4px 14px;"
            )
            lbl.setMaximumWidth(340)
            outer.addWidget(lbl)
            outer.addStretch()
            self._is_right = False
        else:   # system / dim
            lbl.setStyleSheet(
                f"color:{_TEXT3.name()};"
                "font-family:'SF Pro Text','Segoe UI';font-size:11px;"
                "background:transparent;padding:2px 14px;"
            )
            lbl.setMaximumWidth(340)
            outer.addWidget(lbl)
            outer.addStretch()
            self._is_right = False

        self._lbl = lbl

    def append(self, text: str):
        self._lbl.setText(self._lbl.text() + text)

    def paintEvent(self, ev):
        if self._role not in ("user", "agent"):
            return   # tool/system/warn: no bubble, just coloured text
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        lbl_geom = self._lbl.geometry()
        r = QRectF(lbl_geom.x() - (0 if not self._is_right else 0),
                   lbl_geom.y(),
                   lbl_geom.width(),
                   lbl_geom.height())
        path = QPainterPath()
        path.addRoundedRect(r, 16, 16)
        fill = _USER_BG if self._role == "user" else _AGENT_BG
        p.fillPath(path, QBrush(fill))
        if self._role == "agent":
            p.setPen(QPen(_BORDER, 0.7))
            p.drawPath(path)
        p.end()


# ══════════════════════════════════════════════════════════════════════════════
# Scroll area that contains the bubbles
# ══════════════════════════════════════════════════════════════════════════════

class _BubbleView(QScrollArea):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet("""
            QScrollArea { background: transparent; border: none; }
            QScrollBar:vertical {
                background: transparent; width: 4px; margin: 0;
            }
            QScrollBar::handle:vertical {
                background: rgba(255,255,255,0.10);
                border-radius: 2px; min-height: 20px;
            }
            QScrollBar::add-line:vertical,
            QScrollBar::sub-line:vertical { height: 0; }
        """)
        self._container = QWidget()
        self._container.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._layout = QVBoxLayout(self._container)
        self._layout.setContentsMargins(0, 12, 0, 8)
        self._layout.setSpacing(2)
        self._layout.addStretch()
        self.setWidget(self._container)
        self._last_bubble: _Bubble | None = None

    def add_bubble(self, text: str, role: str) -> _Bubble:
        b = _Bubble(text, role)
        self._layout.addWidget(b)
        self._last_bubble = b
        QTimer.singleShot(0, self._scroll_bottom)
        return b

    def append_to_last(self, text: str):
        if self._last_bubble:
            self._last_bubble.append(text)
            QTimer.singleShot(0, self._scroll_bottom)

    def _scroll_bottom(self):
        sb = self.verticalScrollBar()
        sb.setValue(sb.maximum())


# ══════════════════════════════════════════════════════════════════════════════
# Thinking indicator — three bouncing dots
# ══════════════════════════════════════════════════════════════════════════════

class _ThinkDots(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(40, 24)
        self._phase = 0.0
        self._t = QTimer(self); self._t.timeout.connect(self._tick); self._t.start(48)

    def _tick(self):
        self._phase = (self._phase + 0.14) % (math.pi * 2)
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(3):
            y_off = math.sin(self._phase + i * 1.05) * 3.5
            a     = int(90 + 90 * (math.sin(self._phase + i * 1.05) + 1) / 2)
            p.setBrush(QBrush(QColor(142, 142, 147, a)))
            p.drawEllipse(QPointF(7 + i * 13, 12 - y_off), 3.8, 3.8)
        p.end()


class _ThinkBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedHeight(36)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 0, 16, 0); lay.setSpacing(8)
        self._lbl = QLabel("Thinking")
        self._lbl.setStyleSheet(
            f"color:{_TEXT3.name()};font-family:'SF Pro Text','Segoe UI';"
            "font-size:12px;background:transparent;"
        )
        lay.addWidget(self._lbl)
        self._dots = _ThinkDots(self)
        lay.addWidget(self._dots)
        lay.addStretch()

    def set_text(self, t: str): self._lbl.setText(t)


# ══════════════════════════════════════════════════════════════════════════════
# Approval bar
# ══════════════════════════════════════════════════════════════════════════════

class _ApprBar(QWidget):
    allow = pyqtSignal()
    deny  = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedHeight(52)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 8, 16, 8); lay.setSpacing(10)
        self._lbl = QLabel("")
        self._lbl.setStyleSheet(
            f"color:{_ORANGE.name()};font-family:'SF Pro Text','Segoe UI';"
            "font-size:11px;background:transparent;"
        )
        self._lbl.setWordWrap(True)
        lay.addWidget(self._lbl, 1)

        for text, sig, bg, bg_h in [
            ("Deny",  self.deny,  "rgba(255,69,58,0.18)",  "rgba(255,69,58,0.32)"),
            ("Allow", self.allow, _BLUE.name(),             _BLUE_L.name()),
        ]:
            b = QPushButton(text); b.setFixedHeight(28)
            b.setStyleSheet(f"""
                QPushButton {{
                    background:{bg}; color:{'white' if 'ff' in bg else _TEXT2.name()};
                    border:none; border-radius:7px;
                    font-family:'SF Pro Text','Segoe UI';
                    font-size:12px; font-weight:600; padding:0 16px;
                }}
                QPushButton:hover {{ background:{bg_h}; color:white; }}
            """)
            b.clicked.connect(sig); lay.addWidget(b)

    def set_reason(self, t: str): self._lbl.setText(f"⚠  {t}")

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QBrush(QColor(36, 26, 0, 140)))
        p.setPen(QPen(QColor(255, 159, 10, 35), 0.7))
        p.drawLine(0, 0, self.width(), 0)
        p.end()


# ══════════════════════════════════════════════════════════════════════════════
# Input pill
# ══════════════════════════════════════════════════════════════════════════════

class _InputPill(QWidget):
    send       = pyqtSignal()
    screenshot = pyqtSignal()
    clear      = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedHeight(72)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 8, 12, 10); outer.setSpacing(0)

        self._pill = QWidget()
        self._pill.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        pl = QHBoxLayout(self._pill)
        pl.setContentsMargins(14, 4, 6, 4); pl.setSpacing(6)

        self._edit = QTextEdit()
        self._edit.setFixedHeight(46)
        self._edit.setPlaceholderText("Message Axon…")
        self._edit.setFrameShape(QFrame.Shape.NoFrame)
        self._edit.setStyleSheet(f"""
            QTextEdit {{
                background:transparent; color:{_TEXT.name()};
                border:none;
                font-family:'SF Pro Text','Segoe UI'; font-size:13px;
                padding:4px 0;
            }}
        """)
        self._edit.installEventFilter(self)
        pl.addWidget(self._edit, 1)

        for icon, sig in [("📸", self.screenshot), ("🗑", self.clear)]:
            b = QPushButton(icon); b.setFixedSize(30, 30)
            b.setStyleSheet("""
                QPushButton { background:transparent; border:none; font-size:14px; border-radius:8px; }
                QPushButton:hover { background:rgba(255,255,255,0.07); }
            """)
            b.clicked.connect(sig); pl.addWidget(b)

        up = QPushButton("↑"); up.setFixedSize(30, 30)
        up.setStyleSheet(f"""
            QPushButton {{
                background:{_BLUE.name()}; color:white;
                border:none; border-radius:10px;
                font-size:15px; font-weight:bold;
            }}
            QPushButton:hover {{ background:{_BLUE_L.name()}; }}
            QPushButton:pressed {{ background:#005fcc; }}
        """)
        up.clicked.connect(self.send); pl.addWidget(up)
        outer.addWidget(self._pill)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        g = QLinearGradient(0, 0, 0, self.height())
        g.setColorAt(0.0, QColor(14, 14, 20, 0))
        g.setColorAt(0.4, QColor(14, 14, 20, 180))
        g.setColorAt(1.0, QColor(14, 14, 20, 240))
        p.fillRect(self.rect(), QBrush(g))
        pr  = QRectF(self._pill.x(), self._pill.y(),
                     self._pill.width(), self._pill.height())
        path = QPainterPath(); path.addRoundedRect(pr, 14, 14)
        p.fillPath(path, QBrush(_GLASS_INPUT))
        p.setPen(QPen(_BORDER_MED, 0.8)); p.drawPath(path)
        p.end()

    def take(self) -> str:
        t = self._edit.toPlainText().strip()
        self._edit.clear(); return t

    def eventFilter(self, obj, ev):
        from PyQt6.QtCore import QEvent
        if obj is self._edit and ev.type() == QEvent.Type.KeyPress:
            if (ev.key() == Qt.Key.Key_Return
                    and not (ev.modifiers() & Qt.KeyboardModifier.ShiftModifier)):
                self.send.emit(); return True
        return super().eventFilter(obj, ev)


# ══════════════════════════════════════════════════════════════════════════════
# Chat panel
# ══════════════════════════════════════════════════════════════════════════════

class ChatPanel(QWidget):
    send_requested     = pyqtSignal(str)
    collapse_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._pending = []
        self._busy    = False
        self._wsecs   = 0
        self._wdots   = 0
        self._agent_bubble: _Bubble | None = None
        self._token_buf: list[str] = []
        self._build()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0); root.setSpacing(0)

        # Title bar
        bar = QWidget(); bar.setFixedHeight(52)
        bar.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        bl = QHBoxLayout(bar); bl.setContentsMargins(18, 0, 14, 0)

        # Traffic lights
        tl = QHBoxLayout(); tl.setSpacing(7)
        for c, fn in [("#ff5f57", None), ("#febc2e", None), ("#28c840", self.collapse_requested)]:
            d = QPushButton(); d.setFixedSize(12, 12)
            d.setStyleSheet(f"""
                QPushButton {{
                    background:{c}; border-radius:6px; border:none;
                }}
                QPushButton:hover {{ opacity:0.85; }}
            """)
            if fn: d.clicked.connect(fn)
            tl.addWidget(d)
        bl.addLayout(tl); bl.addSpacing(14)

        title = QLabel("Axon")
        title.setStyleSheet(
            f"color:{_TEXT.name()};font-family:'SF Pro Display','Segoe UI';"
            "font-size:14px;font-weight:600;background:transparent;"
        )
        bl.addWidget(title); bl.addStretch()

        self._model_lbl = QLabel("")
        self._model_lbl.setStyleSheet(
            f"color:{_TEXT3.name()};font-family:'SF Pro Text','Segoe UI';"
            "font-size:11px;background:transparent;"
        )
        bl.addWidget(self._model_lbl); bl.addSpacing(10)

        self._dot = QLabel("●")
        self._dot.setStyleSheet(f"color:{_GREEN.name()};font-size:8px;background:transparent;")
        bl.addWidget(self._dot); bl.addSpacing(10)

        self._stats = QLabel("")
        self._stats.setStyleSheet(
            f"color:{_TEXT3.name()};font-family:'SF Mono','Consolas';"
            "font-size:10px;background:transparent;"
        )
        bl.addWidget(self._stats)

        root.addWidget(bar)

        # Divider
        div = QFrame(); div.setFixedHeight(1)
        div.setStyleSheet("background:rgba(255,255,255,0.06);")
        root.addWidget(div)

        # Bubbles
        self._view = _BubbleView(self)
        root.addWidget(self._view, 1)

        # Thinking bar
        self._think = _ThinkBar(self)
        self._think.hide()
        root.addWidget(self._think)

        # Approval bar
        self._appr = _ApprBar(self)
        self._appr.allow.connect(self._allow)
        self._appr.deny.connect(self._deny)
        self._appr.hide()
        root.addWidget(self._appr)

        # Input pill
        self._inp = _InputPill(self)
        self._inp.send.connect(self._send)
        self._inp.screenshot.connect(lambda: self._pw()._do_screenshot())
        self._inp.clear.connect(self._clear)
        root.addWidget(self._inp)

        # Timers
        self._wt = QTimer(); self._wt.setInterval(1000); self._wt.timeout.connect(self._tw)
        self._dt = QTimer(); self._dt.setInterval(380);  self._dt.timeout.connect(self._td)

    def paintEvent(self, ev):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath(); path.addRoundedRect(QRectF(self.rect()), 16, 16)
        p.fillPath(path, QBrush(_GLASS))
        # Specular top edge
        p.setPen(QPen(QColor(255, 255, 255, 38), 0.7))
        p.drawLine(16, 0, self.width() - 16, 0)
        # Outer border
        p.setPen(QPen(_BORDER, 0.8)); p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.end()

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            self.collapse_requested.emit()
        super().keyPressEvent(ev)

    # ── Public API ─────────────────────────────────────────────────────────────

    def add_user(self, text: str):
        self._agent_bubble = None
        self._token_buf.clear()
        self._view.add_bubble(text, "user")

    def start_agent(self) -> _Bubble:
        b = self._view.add_bubble("", "agent")
        self._agent_bubble = b
        # Flush any tokens that arrived before the bubble was created
        if self._token_buf:
            b.append("".join(self._token_buf))
            self._token_buf.clear()
            self._view._scroll_bottom()
        return b

    def append_token(self, token: str):
        if self._agent_bubble:
            self._agent_bubble.append(token)
            self._view._scroll_bottom()
        else:
            # Bubble not created yet — buffer the token
            self._token_buf.append(token)

    def add_tool(self, text: str):
        self._agent_bubble = None
        self._view.add_bubble(text, "tool")

    def add_warn(self, text: str):
        self._agent_bubble = None
        self._view.add_bubble(text, "warn")

    def add_system(self, text: str):
        self._agent_bubble = None
        self._view.add_bubble(text, "system")

    def set_busy(self, busy: bool):
        self._busy = busy
        self._dot.setStyleSheet(
            f"color:{(_ORANGE if busy else _GREEN).name()};font-size:8px;background:transparent;"
        )
        if busy:
            self._wsecs = 0; self._wdots = 0
            self._think.set_text("Thinking")
            self._think.show()
            self._wt.start(); self._dt.start()
        else:
            self._wt.stop(); self._dt.stop(); self._think.hide()

    def first_token(self):
        self._dt.stop(); self._think.hide()

    def set_model(self, n: str):
        self._model_lbl.setText(n.split(":")[0] if ":" in n else n)

    def set_stats(self, t: str):
        parts = t.split("·")
        self._stats.setText(" · ".join(p.strip() for p in parts[:2]) if len(parts) >= 2 else t)

    def show_approval(self, reason: str, pending):
        self._pending = pending
        self._appr.set_reason(reason)
        self._appr.show()

    def hide_approval(self):
        self._appr.hide(); self._pending = []

    # ── Internal ───────────────────────────────────────────────────────────────

    def _tw(self):
        self._wsecs += 1
        if self._wsecs >= 4:
            self._think.set_text(f"Loading model  {self._wsecs}s")

    def _td(self):
        self._wdots = (self._wdots % 3) + 1
        if self._wsecs < 4:
            self._think.set_text("Thinking" + " ·" * self._wdots)

    def _send(self):
        t = self._inp.take()
        if t: self.send_requested.emit(t)

    def _allow(self):
        app = list(self._pending); self.hide_approval()
        self.add_tool("✓  Allowed")
        self._pw()._resume(app)

    def _deny(self):
        self.hide_approval(); self.add_warn("✗  Denied.")

    def _clear(self):
        for i in reversed(range(self._view._layout.count())):
            w = self._view._layout.itemAt(i).widget()
            if w: w.deleteLater()
        self._view._layout.addStretch()
        w = self._pw()
        if w: w._memory.clear()

    def _pw(self):
        w = self.parent()
        while w and not isinstance(w, AxonWindow): w = w.parent()
        return w


# ══════════════════════════════════════════════════════════════════════════════
# Toast — Apple notification card
# ══════════════════════════════════════════════════════════════════════════════

class _Toast(QWidget):
    def __init__(self, name: str, parent=None):
        super().__init__(parent,
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.Tool |
            Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setFixedWidth(256)

        lay = QVBoxLayout(self); lay.setContentsMargins(14, 11, 14, 11); lay.setSpacing(5)

        hdr = QHBoxLayout()
        self._dot = QLabel("●")
        self._dot.setStyleSheet(f"color:{_ORANGE.name()};font-size:6px;background:transparent;")
        ttl = QLabel(name.title())
        ttl.setStyleSheet(
            f"color:{_TEXT.name()};font-family:'SF Pro Text','Segoe UI';"
            "font-size:13px;font-weight:600;background:transparent;"
        )
        hdr.addWidget(self._dot); hdr.addSpacing(6); hdr.addWidget(ttl); hdr.addStretch()
        lay.addLayout(hdr)

        self._lbl = QLabel("Starting…")
        self._lbl.setStyleSheet(
            f"color:{_TEXT2.name()};font-family:'SF Pro Text','Segoe UI';"
            "font-size:11px;background:transparent;"
        )
        self._lbl.setWordWrap(True); lay.addWidget(self._lbl)

        track = QFrame(); track.setFixedHeight(2)
        track.setStyleSheet("background:rgba(255,255,255,0.07);border-radius:1px;")
        lay.addWidget(track)
        self._bar = QFrame(track); self._bar.setFixedHeight(2)
        self._bar.setStyleSheet(f"background:{_BLUE.name()};border-radius:1px;")
        self._bar.setFixedWidth(0)
        self._tw = track.width() or 228
        self.adjustSize()

    def set_step(self, lbl: str, n: int, total: int):
        self._lbl.setText(lbl)
        self._bar.setFixedWidth(max(0, int(228 * n / max(1, total))))
        self.adjustSize()

    def mark_done(self, _=""):
        self._dot.setStyleSheet(f"color:{_GREEN.name()};font-size:6px;background:transparent;")
        self._lbl.setText("Done")
        self._bar.setFixedWidth(228)
        self._bar.setStyleSheet(f"background:{_GREEN.name()};border-radius:1px;")
        self.adjustSize(); QTimer.singleShot(3000, self.close)

    def mark_error(self, msg: str):
        self._dot.setStyleSheet(f"color:{_RED.name()};font-size:6px;background:transparent;")
        self._lbl.setText(msg[:70])
        self._bar.setStyleSheet(f"background:{_RED.name()};border-radius:1px;")
        self.adjustSize(); QTimer.singleShot(5000, self.close)

    def show_near(self, orb_rect: QRect):
        screen = QApplication.primaryScreen().availableGeometry()
        self.adjustSize()
        x = max(screen.left() + 8,
                min(orb_rect.left() - self.width() - 16,
                    screen.right() - self.width() - 8))
        y = max(screen.top() + 8,
                min(orb_rect.top() + (orb_rect.height() - self.height()) // 2,
                    screen.bottom() - self.height() - 8))
        self.move(x, y); self.show(); self.raise_()

    def paintEvent(self, ev):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath(); path.addRoundedRect(QRectF(self.rect()), 13, 13)
        p.fillPath(path, QBrush(QColor(22, 22, 30, 245)))
        p.setPen(QPen(_BORDER, 0.8)); p.drawPath(path)
        p.setPen(QPen(QColor(255, 255, 255, 28), 0.6))
        p.drawLine(13, 0, self.width() - 13, 0)
        p.end()


# ══════════════════════════════════════════════════════════════════════════════
# New chain dialog
# ══════════════════════════════════════════════════════════════════════════════

class _ChainDlg(QDialog):
    saved = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent,
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedWidth(316)

        lay = QVBoxLayout(self); lay.setContentsMargins(22, 22, 22, 22); lay.setSpacing(14)

        ttl = QLabel("New Chain")
        ttl.setStyleSheet(
            f"color:{_TEXT.name()};font-family:'SF Pro Display','Segoe UI';"
            "font-size:17px;font-weight:700;background:transparent;"
        )
        lay.addWidget(ttl)

        self._fields = {}
        for key, label, ph in [
            ("name",  "Name",        "e.g. study mode"),
            ("open",  "Open apps",   "chrome, notepad"),
            ("close", "Close apps",  "spotify  (optional)"),
        ]:
            lbl = QLabel(label)
            lbl.setStyleSheet(
                f"color:{_TEXT2.name()};font-family:'SF Pro Text','Segoe UI';"
                "font-size:12px;background:transparent;"
            )
            lay.addWidget(lbl)
            e = QLineEdit(); e.setPlaceholderText(ph); e.setFixedHeight(36)
            e.setStyleSheet(f"""
                QLineEdit {{
                    background:rgba(255,255,255,0.05);
                    color:{_TEXT.name()};
                    border:1px solid rgba(255,255,255,0.10);
                    border-radius:9px;
                    font-family:'SF Pro Text','Segoe UI'; font-size:13px;
                    padding:0 12px;
                }}
                QLineEdit:focus {{ border-color:{_BLUE.name()}; }}
            """)
            self._fields[key] = e; lay.addWidget(e)

        self._err = QLabel("")
        self._err.setStyleSheet(f"color:{_RED.name()};font-size:11px;background:transparent;")
        self._err.setWordWrap(True); lay.addWidget(self._err)

        btns = QHBoxLayout(); btns.setSpacing(10)
        for text, fn, bg, tc in [
            ("Cancel", self.reject, "rgba(255,255,255,0.06)", _TEXT2.name()),
            ("Save",   self._save,  _BLUE.name(),             "white"),
        ]:
            b = QPushButton(text); b.setFixedHeight(34)
            b.setStyleSheet(f"""
                QPushButton {{
                    background:{bg}; color:{tc};
                    border:none; border-radius:9px;
                    font-family:'SF Pro Text','Segoe UI';
                    font-size:13px; font-weight:600; padding:0 18px;
                }}
                QPushButton:hover {{ opacity:0.85; }}
            """)
            b.clicked.connect(fn); btns.addWidget(b)
        lay.addLayout(btns)

    def _save(self):
        name = self._fields["name"].text().strip()
        if not name: self._err.setText("Name is required."); return
        steps = []
        for a in [x.strip() for x in self._fields["open"].text().split(",") if x.strip()]:
            steps.append({"tool": "app_open", "args": {"name": a}})
        for a in [x.strip() for x in self._fields["close"].text().split(",") if x.strip()]:
            steps.append({"tool": "app_close", "args": {"name": a}})
        if not steps: self._err.setText("Add at least one app."); return
        ok, err = save_chain(name, steps)
        if ok: self.saved.emit(); self.accept()
        else:  self._err.setText(err)

    def paintEvent(self, ev):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath(); path.addRoundedRect(QRectF(self.rect()), 16, 16)
        p.fillPath(path, QBrush(QColor(22, 22, 32, 252)))
        p.setPen(QPen(_BORDER, 0.8)); p.drawPath(path)
        p.setPen(QPen(QColor(255, 255, 255, 25), 0.6))
        p.drawLine(16, 0, self.width() - 16, 0)
        p.end()


# ══════════════════════════════════════════════════════════════════════════════
# Main window
# ══════════════════════════════════════════════════════════════════════════════

class AxonWindow(QWidget):

    def __init__(self):
        super().__init__()

        # Agent core
        self._reg   = _build_registry()
        self._mem   = ConversationMemory(build_system_prompt(self._reg.system_prompt_block()))
        self._mem.load()
        self._agent = AgentLoop(self._mem, self._reg)
        self._mon   = SystemMonitor(on_alert=self._alert)
        self._busy  = False
        self._q: queue.Queue = queue.Queue()

        # Orb state
        self._state   = "orb"
        self._bloomed = False
        self._hov_i   = -1
        self._orb_hov = False
        self._pulse   = 0.0
        self._pd      = 1.0
        self._drag    = None

        # Radial slots
        self._chains: list[tuple[str, list]] = []
        self._anims:  list[_FA]              = []
        self._angles: list[float]            = []
        self._expand: list[_FA]              = []   # per-item pill expansion 0→1
        self._slots()

        # Window flags
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMouseTracking(True)

        # Chat panel
        self._cp = ChatPanel(self)
        self._cp.send_requested.connect(self._send)
        self._cp.collapse_requested.connect(self.to_orb)
        self._cp.hide()

        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._cp)

        # Morph animation
        self._morph = QPropertyAnimation(self, b"geometry", self)
        self._morph.setEasingCurve(QEasingCurve.Type.OutQuart)

        # Timers
        self._bt = QTimer(self); self._bt.setSingleShot(True); self._bt.timeout.connect(self._bloom)
        self._ft = QTimer(self); self._ft.setSingleShot(True); self._ft.timeout.connect(self._fold)
        self._pt = QTimer(self); self._pt.timeout.connect(self._pulse_tick); self._pt.start(32)
        self._st = QTimer(self); self._st.timeout.connect(self._stats);      self._st.start(3000)
        self._qt = QTimer(self); self._qt.timeout.connect(self._drain);      self._qt.start(40)

        # Position
        screen = QApplication.primaryScreen().availableGeometry()
        self._op = QPoint(screen.right() - _OW - 16, screen.bottom() - _OH - 16)
        self.setFixedSize(_OW, _OH)
        self.move(self._op)
        self.show()

        QApplication.instance().installEventFilter(self)

        # Boot
        model = select_best_model(); set_model(model)
        self._cp.set_model(model)
        online = is_running()
        self._cp.add_system(
            f"Axon  ·  {USER_NAME}  ·  {model}\n"
            f"{'Online' if online else '⚠ Ollama offline — run: ollama serve'}"
        )
        self._mon.start()

    # ── State transitions ──────────────────────────────────────────────────────

    def to_chat(self):
        if self._state == "chat": return
        self._state = "chat"; self._fold()
        scr  = QApplication.primaryScreen().availableGeometry()
        br_x = self._op.x() + _OW
        br_y = self._op.y() + _OH
        tx   = max(scr.left() + 8, br_x - _CW)
        ty   = max(scr.top()  + 8, br_y - _CH)
        self._cp.show()
        self.setFixedSize(QMAX, QMAX)
        try: self._morph.finished.disconnect()
        except: pass
        self._morph.setDuration(_EXPAND_MS)
        self._morph.finished.connect(self._expand_done)
        self._morph.stop()
        self._morph.setStartValue(self.geometry())
        self._morph.setEndValue(QRect(tx, ty, _CW, _CH))
        self._morph.start()

    def to_orb(self):
        if self._state == "orb": return
        self._state = "orb"
        try: self._morph.finished.disconnect()
        except: pass
        self._morph.setDuration(_COLLAP_MS)
        self._morph.setEasingCurve(QEasingCurve.Type.InQuart)
        self._morph.finished.connect(self._collapse_done)
        self._morph.stop()
        self._morph.setStartValue(self.geometry())
        self._morph.setEndValue(QRect(self._op.x(), self._op.y(), _OW, _OH))
        self._morph.start()
        self._cp.hide()

    def _expand_done(self):
        try: self._morph.finished.disconnect()
        except: pass
        self._morph.setEasingCurve(QEasingCurve.Type.OutQuart)
        self.setFixedSize(_CW, _CH)
        self._cp.setFocus()

    def _collapse_done(self):
        try: self._morph.finished.disconnect()
        except: pass
        self._morph.setEasingCurve(QEasingCurve.Type.OutQuart)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet("")
        self.setFixedSize(_OW, _OH)
        self._op = self.pos(); self.update()

    # ── Radial slots ───────────────────────────────────────────────────────────

    def _slots(self):
        items = list(load_chains().items())[:6]
        self._chains = items
        self._anims  = [_FA(self.update, self) for _ in items]
        self._expand = [_FA(self.update, self) for _ in items]
        n = len(items)
        if n == 0:   self._angles = []
        elif n == 1: self._angles = [180.0]
        else:
            step = (_ARC_E - _ARC_S) / (n - 1)
            self._angles = [_ARC_S + i * step for i in range(n)]

    def _bloom(self):
        self._bloomed = True
        for i, a in enumerate(self._anims): a.bloom(i * _STAGGER)

    def _fold(self):
        self._bloomed = False; self._hov_i = -1
        for a in self._anims: a.fold()
        for a in self._expand: a.fold()
        self.update()

    # ── Mouse ──────────────────────────────────────────────────────────────────

    def eventFilter(self, obj, ev):
        from PyQt6.QtCore import QEvent
        if self._state == "chat" and ev.type() == QEvent.Type.MouseButtonPress:
            try:
                if not self.geometry().contains(ev.globalPosition().toPoint()):
                    self.to_orb()
            except AttributeError:
                pass
        return False

    def _oh(self, p): return math.hypot(p.x()-_OCX, p.y()-_OCY) <= _ORB_R + 6

    def _ih(self, pos, idx):
        n = len(self._chains)
        if idx >= n: return False
        pr = self._anims[idx].v
        if pr < 0.15: return False
        c  = _item_pos(_OCX, _OCY, self._angles[idx], _ORBIT * pr)
        cx, cy = int(c.x()), int(c.y())
        ex  = self._expand[idx].v
        ext = int(_PILL_W * ex)
        in_dot  = math.hypot(pos.x() - cx, pos.y() - cy) <= _ITEM_R + 6
        in_pill = (ext > 4 and
                   pos.x() >= cx - _ITEM_R - ext and pos.x() <= cx + _ITEM_R and
                   abs(pos.y() - cy) <= _ITEM_R + 4)
        return in_dot or in_pill

    def enterEvent(self, ev):
        if self._state != "orb": return
        self._ft.stop()
        if not self._bloomed: self._bt.start(_HOVER_MS)

    def leaveEvent(self, ev):
        if self._state != "orb": return
        self._bt.stop(); self._orb_hov = False; self._hov_i = -1
        if self._bloomed: self._ft.start(_FOLD_MS)
        self.update()

    def mouseMoveEvent(self, ev):
        if self._state != "orb": return
        pos = ev.pos()
        if self._drag is not None:
            np = ev.globalPosition().toPoint() - self._drag
            self.move(np); self._op = np; return
        po, pi = self._orb_hov, self._hov_i
        self._orb_hov = self._oh(pos)
        self._hov_i   = -1
        for i in range(len(self._chains)):
            if self._ih(pos, i): self._hov_i = i; break
        # Drive expand animations
        for i in range(len(self._chains)):
            target = 1.0 if self._hov_i == i else 0.0
            if abs(self._expand[i].v - target) > 0.01:
                self._expand[i].to(target, 200, QEasingCurve.Type.OutCubic)
        if po != self._orb_hov or pi != self._hov_i: self.update()

    def mousePressEvent(self, ev):
        if self._state != "orb": return
        pos = ev.pos()
        if ev.button() == Qt.MouseButton.LeftButton:
            for i in range(len(self._chains)):
                if self._ih(pos, i): self._fire(i); ev.accept(); return
            if self._oh(pos): self.to_chat(); ev.accept(); return
            self._drag = ev.globalPosition().toPoint() - self.frameGeometry().topLeft()
            ev.accept()

    def mouseReleaseEvent(self, ev):
        if self._drag is not None: self._op = self.pos()
        self._drag = None

    # ── Chain ──────────────────────────────────────────────────────────────────

    def _fire(self, idx: int):
        name, steps = self._chains[idx]; self._fold()
        toast = _Toast(name); toast.show_near(self.geometry())
        threading.Thread(target=self._chain_thread,
                         args=(steps, toast), daemon=True).start()

    def _chain_thread(self, steps, toast):
        reg = ToolRegistry()
        reg.register_many(AppOpen(), AppClose(), KeyboardHotkey(),
                          SpotifyPlay(), SpotifyPause(), SpotifyVolume(),
                          PcPerformance(), PcBalanced(), PcKillProcess(), Notify())
        errors = []; total = len(steps)
        for i, step in enumerate(steps):
            tn = step.get("tool", ""); args = step.get("args", {})
            lbl = tn + (" " + " ".join(f"{k}={v}" for k, v in args.items()) if args else "")
            self._post(toast.set_step, lbl, i + 1, total)
            r = reg.run(tn, **args)
            if not r.success: errors.append(r.message)
        if errors: self._post(toast.mark_error, errors[0])
        else:      self._post(toast.mark_done)

    def _new_chain(self):
        dlg = _ChainDlg()
        dlg.saved.connect(self._slots); dlg.saved.connect(self.update)
        geo = self.geometry()
        dlg.move(geo.left() - dlg.width() - 14, geo.top())
        dlg.exec()

    # ── Agent ──────────────────────────────────────────────────────────────────

    def _send(self, text: str):
        self._cp.add_user(text)
        chain_name, chain_steps = match_chain(text)
        if chain_steps:
            threading.Thread(target=self._chat_chain,
                             args=(chain_name, chain_steps), daemon=True).start()
            return
        self._set_busy(True)
        threading.Thread(target=self._run, args=(text, None), daemon=True).start()

    def _chat_chain(self, name, steps):
        self._post(self._set_busy, True)
        self._post(self._cp.add_tool, f"⚡  {name}")
        for step in steps:
            tn = step.get("tool", ""); args = step.get("args", {})
            self._post(self._cp.add_tool, f"  {tn}")
            r = self._reg.run(tn, **args)
            icon = "✓" if r.success else "✗"
            self._post(self._cp.add_tool, f"  {icon}  {r.message}")
        self._post(self._set_busy, False)

    def _run(self, text: str, approved):
        first = True
        try:
            for ev in self._agent.run(text, approved_calls=approved):
                if isinstance(ev, TokenEvent):
                    if first:
                        self._post(self._cp.first_token)
                        self._post(self._cp.start_agent)
                        first = False
                    self._post(self._cp.append_token, ev.token)
                elif isinstance(ev, ToolStartEvent):
                    c = ev.call
                    self._post(self._cp.add_tool,
                               f"  {c.name}" + (
                                   "  " + "  ".join(f"{k}={v}" for k, v in c.args.items())
                                   if c.args else ""))
                elif isinstance(ev, ToolResultEvent):
                    icon = "✓" if ev.result.success else "✗"
                    self._post(self._cp.add_tool, f"  {icon}  {ev.result.message}")
                elif isinstance(ev, ApprovalRequestEvent):
                    reasons = ", ".join(c.name for c in ev.pending)
                    self._post(self._cp.show_approval, f"Permission needed: {reasons}", ev.pending)
                    self._post(self._set_busy, False); return
                elif isinstance(ev, FinalReplyEvent):
                    pass   # bubble already populated via tokens
                elif isinstance(ev, ErrorEvent):
                    self._post(self._cp.add_warn, ev.message)
        except Exception as e:
            log.error(f"Agent: {e}", exc_info=True)
            self._post(self._cp.add_warn, str(e))
        finally:
            self._post(self._set_busy, False)
            self._post(self._mem.save)

    def _resume(self, approved):
        self._set_busy(True)
        threading.Thread(target=self._run, args=("", approved), daemon=True).start()

    def _do_screenshot(self):
        self._cp.add_system("Capturing screen…")
        self._set_busy(True)
        def task():
            from axon.core.screen import capture
            from axon.core.llm    import vision
            try:
                b64 = capture()
                self._post(self._cp.add_system, "Analysing…")
                reply = vision(b64, "Describe this screen concisely. What is visible?")
                self._mem.add_assistant(f"[Screen: {reply}]")
                b = self._cp.start_agent()
                self._post(lambda: b.__setattr__("_lbl", b._lbl) or
                           b._lbl.setText(reply) or self._cp._view._scroll_bottom())
            except Exception as e:
                self._post(self._cp.add_warn, str(e))
            finally:
                self._post(self._set_busy, False)
        threading.Thread(target=task, daemon=True).start()

    # ── Helpers ────────────────────────────────────────────────────────────────

    def _post(self, fn, *args): self._q.put((fn, args))

    def _drain(self):
        try:
            while True:
                fn, args = self._q.get_nowait(); fn(*args)
        except queue.Empty:
            pass

    def _set_busy(self, busy: bool):
        self._busy = busy; self._cp.set_busy(busy)

    def _stats(self): self._cp.set_stats(self._mon.status_line())

    def _alert(self, msg: str):
        self._post(self._cp.add_warn, msg)

    def _pulse_tick(self):
        self._pulse += 0.015 * self._pd
        if self._pulse >= 1.0:   self._pd = -1.0
        elif self._pulse <= 0.0: self._pd =  1.0
        if self._state == "orb": self.update()

    # ── Paint ──────────────────────────────────────────────────────────────────

    def paintEvent(self, ev):
        if self._state != "orb": return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        hov = self._hov_i

        # Layer 1: all inactive pills
        for i, (name, _) in enumerate(self._chains):
            if i == hov: continue
            pv = self._anims[i].v
            if pv < 0.01: continue
            c  = _item_pos(_OCX, _OCY, self._angles[i], _ORBIT * pv)
            _draw_pill(p, c, _ITEM_R, pv, name, False, self._expand[i].v)

        # Layer 2: all inactive dots
        for i, (name, _) in enumerate(self._chains):
            if i == hov: continue
            pv = self._anims[i].v
            if pv < 0.01: continue
            c  = _item_pos(_OCX, _OCY, self._angles[i], _ORBIT * pv)
            _draw_dot(p, c, _ITEM_R, pv, name, False, self._expand[i].v)

        # Layer 3: orb
        _draw_orb(p, _OCX, _OCY, _ORB_R, self._orb_hov, self._pulse)

        # Layer 4: hovered item — pill then dot — always on top
        if 0 <= hov < len(self._chains):
            pv = self._anims[hov].v
            if pv >= 0.01:
                c  = _item_pos(_OCX, _OCY, self._angles[hov], _ORBIT * pv)
                name = self._chains[hov][0]
                _draw_pill(p, c, _ITEM_R, pv, name, True, self._expand[hov].v)
                _draw_dot(p,  c, _ITEM_R, pv, name, True, self._expand[hov].v)

        p.end()

    def closeEvent(self, ev):
        self._mem.save(); self._mon.stop(); ev.accept()


# ══════════════════════════════════════════════════════════════════════════════
# Paint helpers
# ══════════════════════════════════════════════════════════════════════════════

def _item_pos(cx, cy, deg, dist):
    """Position of an item given orb centre, angle in degrees, distance."""
    r = math.radians(deg)
    return QPointF(cx + dist * math.cos(r), cy + dist * math.sin(r))

# Keep _orb as alias for backwards compat
def _orb(centre, deg, dist):
    cx, cy = centre
    r = math.radians(deg)
    return QPointF(cx + dist * math.cos(r), cy - dist * math.sin(r))


def _draw_pill(p: QPainter, c: QPointF, item_r: int,
               prog: float, name: str, hov: bool, ex: float):
    """Draw the horizontal pill extending LEFT from the dot."""
    if ex < 0.02: return
    cx, cy = int(c.x()), int(c.y())
    dotR  = int(item_r * (0.3 + 0.7 * prog))
    ext   = int(_PILL_W * ex)
    if ext < 4: return

    left  = cx - dotR - ext
    right = cx + dotR
    r     = dotR

    path = QPainterPath()
    path.moveTo(left + r, cy - r)
    path.lineTo(right - r, cy - r)
    path.arcTo(QRectF(right - r*2, cy - r, r*2, r*2), 90, -180)
    path.lineTo(left + r, cy + r)
    path.arcTo(QRectF(left, cy - r, r*2, r*2), 270, -180)
    path.closeSubpath()

    p.setPen(QPen(QColor(64, 156, 255, int(180 * ex)) if hov
                 else QColor(255, 255, 255, int(38 * ex)), 0.8))
    p.setBrush(QBrush(QColor(10, 132, 255, int(238 * ex)) if hov
                      else QColor(20, 20, 34, int(245 * ex))))
    p.drawPath(path)

    # Label centred in the extension region — always upright
    if ex > 0.35:
        fs   = max(9, int(11 * min(1.0, ex * 1.4)))
        font = QFont("SF Pro Text", fs, QFont.Weight.Medium) \
               if _fe("SF Pro Text") else QFont("Segoe UI", fs, QFont.Weight.Medium)
        p.setFont(font)
        p.setPen(QColor(242, 242, 247, int(255 * min(1.0, (ex - 0.35) / 0.65))))
        fm   = QFontMetrics(font)
        lx   = left + ext // 2
        p.drawText(lx - fm.horizontalAdvance(name) // 2,
                   cy + fm.ascent() - fm.height() // 2, name)


def _draw_dot(p: QPainter, c: QPointF, item_r: int,
              prog: float, name: str, hov: bool, ex: float):
    """Draw the item dot (always on top of pill)."""
    cx, cy = int(c.x()), int(c.y())
    r     = int(item_r * (0.3 + 0.7 * prog))
    alpha = int(255 * min(1.0, prog * 1.4))

    fill = QColor(10, 132, 255, alpha) if hov else QColor(22, 22, 38, alpha)
    ring = QColor(64, 156, 255, min(alpha, 200)) if hov \
           else QColor(255, 255, 255, int(50 * prog))
    p.setPen(QPen(ring, 0.8)); p.setBrush(QBrush(fill))
    p.drawEllipse(QPoint(cx, cy), r, r)

    # Specular
    if r >= 12:
        sg = QRadialGradient(cx - r*0.28, cy - r*0.32, r*0.65)
        sg.setColorAt(0, QColor(255, 255, 255, 55 if not hov else 75))
        sg.setColorAt(1, QColor(255, 255, 255, 0))
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QBrush(sg))
        p.drawEllipse(QPoint(cx, cy), r, r)

    # Short label on dot — fades out as pill expands
    if r >= 9 and ex < 0.55:
        words = name.split()
        lines = [words[0][:6]] if len(words) == 1 else [words[0][:6], words[1][:5]]
        fs    = max(6, int(r * 0.32))
        font  = QFont("SF Pro Text", fs, QFont.Weight.Medium) \
                if _fe("SF Pro Text") else QFont("Segoe UI", fs, QFont.Weight.Medium)
        fade  = int(255 * (1.0 - ex / 0.55) * min(1.0, prog * 1.4))
        p.setFont(font); p.setPen(QColor(225, 225, 242, fade))
        fm = QFontMetrics(font); lh = fm.height()
        y0 = cy - (lh * len(lines)) // 2 + fm.ascent()
        for li, line in enumerate(lines):
            p.drawText(cx - fm.horizontalAdvance(line) // 2, y0 + li * lh, line)


# ── Kept for add-slot (unchanged) ─────────────────────────────────────────────

def _add_pill(p: QPainter, c: QPointF, r: int, hov: bool, prog: float):
    cx, cy = int(c.x()), int(c.y())
    a  = int(255 * min(1.0, prog * 1.4))
    p.setPen(QPen(QColor(255, 255, 255, 30 if not hov else 60), 0.7))
    p.setBrush(QBrush(QColor(255, 255, 255, 12 if not hov else 28)))
    p.drawEllipse(QPoint(cx, cy), r, r)
    if r >= 8:
        font = QFont("Segoe UI", max(8, int(r * 0.52)), QFont.Weight.Light)
        p.setFont(font); p.setPen(QColor(255, 255, 255, min(180, a)))
        fm = QFontMetrics(font)
        p.drawText(cx - fm.horizontalAdvance("+") // 2,
                   cy + fm.ascent() - fm.height() // 2, "+")


def _draw_orb(p: QPainter, cx: int, cy: int, r: int, hov: bool, pulse: float):
    # Ambient glow
    gr = r + 18 + int(9 * pulse)
    g  = QRadialGradient(float(cx), float(cy), float(gr))
    a  = 28 + int(16 * pulse) + (12 if hov else 0)
    g.setColorAt(0.0, QColor(180, 190, 255, a))
    g.setColorAt(0.55, QColor(100, 120, 220, a // 3))
    g.setColorAt(1.0, QColor(0, 0, 0, 0))
    p.setPen(Qt.PenStyle.NoPen); p.setBrush(QBrush(g))
    p.drawEllipse(QPoint(cx, cy), gr, gr)

    # Body — deep tinted glass
    rr = r + (1 if hov else 0)
    bg = QRadialGradient(float(cx), float(cy + rr // 5), float(rr * 1.15))
    if hov:
        bg.setColorAt(0, QColor(44, 44, 60)); bg.setColorAt(1, QColor(18, 18, 28))
    else:
        bg.setColorAt(0, QColor(36, 36, 52)); bg.setColorAt(1, QColor(14, 14, 22))
    p.setBrush(QBrush(bg))
    p.setPen(QPen(QColor(255, 255, 255, 28 if not hov else 40), 0.8))
    p.drawEllipse(QPoint(cx, cy), rr, rr)

    # Specular highlight
    sg = QRadialGradient(float(cx - rr*0.27), float(cy - rr*0.31), float(rr*0.72))
    sg.setColorAt(0.0, QColor(255, 255, 255, 85 + int(28 * pulse)))
    sg.setColorAt(0.45, QColor(255, 255, 255, 18))
    sg.setColorAt(1.0, QColor(255, 255, 255, 0))
    p.setPen(Qt.PenStyle.NoPen); p.setBrush(QBrush(sg))
    p.drawEllipse(QPoint(cx, cy), rr, rr)

    # Monogram
    font = QFont("SF Pro Display", 14, QFont.Weight.Light) \
        if _fe("SF Pro Display") else QFont("Segoe UI", 13, QFont.Weight.Normal)
    p.setFont(font)
    p.setPen(QColor(245, 245, 250, 195 + int(28 * pulse)))
    fm = QFontMetrics(font)
    p.drawText(cx - fm.horizontalAdvance("A") // 2,
               cy + fm.ascent() - fm.height() // 2, "A")


def _fe(name: str) -> bool:
    return name in QFontDatabase.families()


def _build_registry() -> ToolRegistry:
    reg = ToolRegistry()
    reg.register_many(
        AppOpen(), AppClose(), FileOpen(), FileCreate(), FileDelete(),
        FolderCreate(), FolderOpen(), BrowserOpen(), BrowserSearch(),
        KeyboardType(), KeyboardHotkey(), MouseClick(), ShellRun(),
        SpotifyPlay(), SpotifyPause(), SpotifyVolume(),
        PcPerformance(), PcBalanced(), PcKillProcess(), Notify(), Screenshot(),
        WebSearch(), DeepResearch(),
    )
    return reg

