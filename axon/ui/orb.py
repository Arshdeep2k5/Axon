"""
axon/ui/orb.py — Single-canvas radial orb launcher.
One QWidget, one paintEvent. No child widget conflicts.
"""
from __future__ import annotations
import math, threading
from dataclasses import dataclass
from typing import Callable
from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QPainter,
                          QPainterPath, QPen, QRadialGradient)
from PyQt6.QtWidgets import (QApplication, QDialog, QFrame, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QVBoxLayout,
                               QWidget)

C_ACCENT   = QColor("#4fc3f7")
C_ACCENT_D = QColor("#1a4a60")
C_TEXT     = QColor("#e8e8e8")
C_TEXT_DIM = QColor("#555555")
C_BORDER   = QColor("#1e1e1e")
C_SUCCESS  = QColor("#69f0ae")
C_WARN     = QColor("#ff5252")
C_PENDING  = QColor("#ffb300")

ORB_R          = 36
ITEM_R         = 20
ITEM_ORBIT     = 90
ADD_ANGLE      = 350.0
ARC_START      = 200.0
ARC_END        = 340.0
HOVER_DELAY    = 160
FOLD_DELAY     = 220
ANIM_MS        = 300
STAGGER_MS     = 35
CANVAS         = (ORB_R + ITEM_ORBIT + ITEM_R + 20) * 2
TOAST_LIFE     = 4500

@dataclass
class Item:
    name:    str
    angle:   float
    is_add:  bool  = False
    t:       float = 0.0
    hovered: bool  = False

    def center(self) -> QPointF:
        cx = cy = CANVAS / 2
        rad = math.radians(self.angle)
        tx  = cx + ITEM_ORBIT * math.cos(rad)
        ty  = cy - ITEM_ORBIT * math.sin(rad)
        return QPointF(cx + (tx - cx) * self.t, cy + (ty - cy) * self.t)

    def hit(self, pos: QPointF) -> bool:
        if self.t < 0.3: return False
        c = self.center()
        return math.hypot(pos.x() - c.x(), pos.y() - c.y()) <= ITEM_R * 1.3

    def label(self) -> str:
        if self.is_add: return "+"
        words = self.name.split()
        if len(words) == 1: return words[0][:7]
        return f"{words[0][:6]}\n{words[1][:4]}"

def _ease_out_back(t: float) -> float:
    c1 = 1.70158; c3 = c1 + 1
    return max(0.0, 1 + c3*(t-1)**3 + c1*(t-1)**2)

class AxonOrb(QWidget):
    open_chat = pyqtSignal()

    def __init__(self, run_chain_fn: Callable, parent=None):
        super().__init__(parent)
        self._run_chain    = run_chain_fn
        self._items: list[Item] = []
        self._bloomed      = False
        self._pulse        = 0.0
        self._pulse_dir    = 1.0
        self._orb_hovered  = False
        self._drag_pos     = None
        self._anim_targets: dict[int, float] = {}

        self._anim_timer = QTimer(self); self._anim_timer.setInterval(12)
        self._anim_timer.timeout.connect(self._tick_anims)
        self._pulse_timer = QTimer(self); self._pulse_timer.setInterval(30)
        self._pulse_timer.timeout.connect(self._tick_pulse); self._pulse_timer.start()
        self._bloom_timer = QTimer(self); self._bloom_timer.setSingleShot(True)
        self._bloom_timer.timeout.connect(self._do_bloom)
        self._fold_timer  = QTimer(self); self._fold_timer.setSingleShot(True)
        self._fold_timer.timeout.connect(self._do_fold)

        self.setWindowFlags(Qt.WindowType.FramelessWindowHint |
                            Qt.WindowType.WindowStaysOnTopHint |
                            Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(CANVAS, CANVAS)
        self.setMouseTracking(True)
        self._rebuild_items()

    def _rebuild_items(self) -> None:
        from axon.tools.chains import load_chains
        chains = load_chains(); names = list(chains.keys())[:6]; n = len(names)
        self._items = []
        if n > 0:
            angles = ([(ARC_START + ARC_END) / 2] if n == 1
                      else [ARC_START + i * (ARC_END - ARC_START) / (n-1) for i in range(n)])
            for name, angle in zip(names, angles):
                self._items.append(Item(name=name, angle=angle))
        self._items.append(Item(name="+", angle=ADD_ANGLE, is_add=True))
        self.update()

    def _do_bloom(self) -> None:
        self._bloomed = True
        for i in range(len(self._items)):
            QTimer.singleShot(i * STAGGER_MS, lambda idx=i: self._animate_to(idx, 1.0))

    def _do_fold(self) -> None:
        self._bloomed = False
        for i in range(len(self._items)):
            QTimer.singleShot(i * (STAGGER_MS//2), lambda idx=i: self._animate_to(idx, 0.0))

    def _animate_to(self, idx: int, target: float) -> None:
        self._anim_targets[idx] = target
        if not self._anim_timer.isActive(): self._anim_timer.start()

    def _tick_anims(self) -> None:
        speed = 12 / ANIM_MS; done = True
        for idx, target in list(self._anim_targets.items()):
            if idx >= len(self._items): del self._anim_targets[idx]; continue
            item = self._items[idx]; diff = target - item.t
            if abs(diff) < 0.005:
                item.t = target; del self._anim_targets[idx]
            else:
                item.t += diff * min(1.0, speed * 8); done = False
        if done and not self._anim_targets: self._anim_timer.stop()
        self.update()

    def _tick_pulse(self) -> None:
        self._pulse += 0.015 * self._pulse_dir
        if self._pulse >= 1.0: self._pulse_dir = -1.0
        elif self._pulse <= 0.0: self._pulse_dir = 1.0
        self.update()

    def enterEvent(self, ev):
        self._fold_timer.stop()
        if not self._bloomed: self._bloom_timer.start(HOVER_DELAY)

    def leaveEvent(self, ev):
        self._bloom_timer.stop()
        self._orb_hovered = False
        for item in self._items: item.hovered = False
        if self._bloomed: self._fold_timer.start(FOLD_DELAY)
        self.update()

    def mouseMoveEvent(self, ev):
        pos = QPointF(ev.position()); cx = cy = CANVAS / 2
        orb_hit = math.hypot(pos.x()-cx, pos.y()-cy) <= ORB_R
        if orb_hit != self._orb_hovered:
            self._orb_hovered = orb_hit; self.update()
        changed = False
        for item in self._items:
            h = item.hit(pos)
            if h != item.hovered: item.hovered = h; changed = True
        if changed: self.update()
        if self._drag_pos is not None and ev.buttons() & Qt.MouseButton.LeftButton:
            self.move(ev.globalPosition().toPoint() - self._drag_pos)

    def mousePressEvent(self, ev):
        if ev.button() != Qt.MouseButton.LeftButton: return
        pos = QPointF(ev.position()); cx = cy = CANVAS / 2
        for item in self._items:
            if item.hit(pos):
                if item.is_add: self._open_new_chain_dialog()
                else: self._fire_chain(item.name)
                ev.accept(); return
        if math.hypot(pos.x()-cx, pos.y()-cy) <= ORB_R:
            self.open_chat.emit(); ev.accept(); return
        self._drag_pos = ev.globalPosition().toPoint() - self.frameGeometry().topLeft()
        ev.accept()

    def mouseReleaseEvent(self, ev): self._drag_pos = None

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        cx = cy = CANVAS / 2
        for item in self._items:
            if item.t > 0.01: self._draw_item(p, item)
        self._draw_orb(p, cx, cy)
        p.end()

    def _draw_orb(self, p, cx, cy):
        r = ORB_R + (3 if self._orb_hovered else 0)
        gr = r + 18 + int(8 * self._pulse)
        g  = QRadialGradient(cx, cy, gr)
        a  = 50 + int(25*self._pulse) + (15 if self._orb_hovered else 0)
        g.setColorAt(0, QColor(79,195,247,a)); g.setColorAt(0.5, QColor(79,195,247,a//3))
        g.setColorAt(1, QColor(0,0,0,0))
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QBrush(g))
        p.drawEllipse(QPointF(cx,cy), gr, gr)
        bg = QRadialGradient(cx-r*0.25, cy-r*0.25, r*1.3)
        if self._orb_hovered:
            bg.setColorAt(0, QColor("#8de8ff")); bg.setColorAt(1, QColor("#1a6080"))
        else:
            bg.setColorAt(0, QColor("#4fc3f7")); bg.setColorAt(1, QColor("#0d3d52"))
        p.setBrush(QBrush(bg)); p.setPen(QPen(C_ACCENT, 1.5))
        p.drawEllipse(QPointF(cx,cy), r, r)
        f = QFont("Segoe UI", 14, QFont.Weight.Bold); p.setFont(f)
        p.setPen(QColor("#050e14"))
        p.drawText(QRectF(cx-r, cy-r, r*2, r*2), Qt.AlignmentFlag.AlignCenter, "A")

    def _draw_item(self, p, item):
        c = item.center(); r = ITEM_R * _ease_out_back(item.t)
        if r < 2: return
        if item.is_add:
            fill = QColor("#0e0e0e")
            ring = C_TEXT if item.hovered else C_TEXT_DIM
            tc   = C_TEXT if item.hovered else C_TEXT_DIM
        elif item.hovered:
            fill = C_ACCENT; ring = C_ACCENT; tc = QColor("#050e14")
        else:
            fill = QColor("#141414"); ring = QColor("#2a2a2a"); tc = QColor("#aaaaaa")
        p.setBrush(QBrush(fill)); p.setPen(QPen(ring, 1.2))
        p.drawEllipse(c, r, r)
        label = item.label(); lines = label.split("\n")
        f = QFont("Segoe UI", 7); p.setFont(f); p.setPen(tc)
        fm = QFontMetrics(f); lh = fm.height(); total = lh * len(lines)
        for i, line in enumerate(lines):
            lw = fm.horizontalAdvance(line)
            p.drawText(QPointF(c.x()-lw/2, c.y()-total/2+i*lh+fm.ascent()), line)

    def _fire_chain(self, name: str) -> None:
        self._do_fold()
        from axon.tools.chains import load_chains
        steps = load_chains().get(name)
        if not steps: return
        toast = ToastCard(name)
        toast.show_near(self.geometry())
        threading.Thread(target=self._exec_chain, args=(name,steps,toast), daemon=True).start()

    def _exec_chain(self, name, steps, toast):
        from axon.tools.base import ToolRegistry
        from axon.tools.system import (AppOpen, AppClose, FileCreate, FolderCreate,
            KeyboardHotkey, SpotifyPlay, SpotifyPause, SpotifyVolume,
            PcPerformance, PcBalanced, PcKillProcess, Notify)
        reg = ToolRegistry()
        reg.register_many(AppOpen(), AppClose(), FileCreate(), FolderCreate(),
            KeyboardHotkey(), SpotifyPlay(), SpotifyPause(), SpotifyVolume(),
            PcPerformance(), PcBalanced(), PcKillProcess(), Notify())
        errors = []
        for i, step in enumerate(steps):
            tn = step.get("tool",""); args = step.get("args",{})
            lbl = tn + (" " + " ".join(f"{k}={v}" for k,v in args.items()) if args else "")
            QTimer.singleShot(0, lambda l=lbl,n=i+1,t=len(steps): toast.set_step(l,n,t))
            res = reg.run(tn, **args)
            if not res.success: errors.append(res.message)
        if errors: QTimer.singleShot(0, lambda: toast.mark_error(errors[0]))
        else: QTimer.singleShot(0, lambda: toast.mark_done(f"{name.title()} — {len(steps)} steps done"))

    def _open_new_chain_dialog(self):
        dlg = NewChainDialog()
        dlg.chain_saved.connect(self._rebuild_items)
        geo = self.geometry()
        dlg.move(geo.left() - dlg.width() - 16, geo.top())
        dlg.exec()


class ToastCard(QWidget):
    def __init__(self, chain_name: str, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint |
                            Qt.WindowType.Tool |
                            Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setFixedWidth(260)
        lay = QVBoxLayout(self); lay.setContentsMargins(14,11,14,11); lay.setSpacing(6)
        hdr = QHBoxLayout()
        self._dot = QLabel("●"); self._dot.setStyleSheet(f"color:{C_PENDING.name()};font-size:8px;")
        title = QLabel(f"⚡  {chain_name.title()}")
        title.setStyleSheet("color:#e8e8e8;font-family:'Segoe UI';font-size:10px;font-weight:bold;")
        hdr.addWidget(self._dot); hdr.addWidget(title); hdr.addStretch(); lay.addLayout(hdr)
        self._lbl = QLabel("Starting…")
        self._lbl.setStyleSheet("color:#555555;font-family:Consolas;font-size:8px;")
        self._lbl.setWordWrap(True); lay.addWidget(self._lbl)
        self._bar = QFrame(); self._bar.setFixedHeight(2)
        self._bar.setStyleSheet(f"background:{C_ACCENT.name()};border-radius:1px;"); lay.addWidget(self._bar)
        self._total = 1; self.adjustSize()
        self._timer = QTimer(self); self._timer.setSingleShot(True); self._timer.timeout.connect(self.close)

    def set_step(self, label, n, total):
        self._total = max(1,total); self._lbl.setText(label)
        self._bar.setFixedWidth(max(4, int(232*n/self._total))); self.adjustSize()

    def mark_done(self, msg):
        self._dot.setStyleSheet(f"color:{C_SUCCESS.name()};font-size:8px;")
        self._lbl.setText(f"✓  {msg}"); self._bar.setFixedWidth(232)
        self._bar.setStyleSheet(f"background:{C_SUCCESS.name()};border-radius:1px;")
        self.adjustSize(); self._timer.start(TOAST_LIFE)

    def mark_error(self, msg):
        self._dot.setStyleSheet(f"color:{C_WARN.name()};font-size:8px;")
        self._lbl.setText(f"✗  {msg}")
        self._bar.setStyleSheet(f"background:{C_WARN.name()};border-radius:1px;")
        self.adjustSize(); self._timer.start(TOAST_LIFE + 1000)

    def show_near(self, orb_rect):
        s = QApplication.primaryScreen().availableGeometry()
        x = max(s.left()+8, min(orb_rect.left()-self.width()-12, s.right()-self.width()-8))
        y = max(s.top()+8,  min(orb_rect.top()+(orb_rect.height()-self.height())//2, s.bottom()-self.height()-8))
        self.move(x, y); self.show(); self.raise_()

    def paintEvent(self, ev):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath(); path.addRoundedRect(QRectF(self.rect()), 10, 10)
        p.fillPath(path, QBrush(QColor("#111111"))); p.setPen(QPen(C_BORDER,1)); p.drawPath(path); p.end()


class NewChainDialog(QDialog):
    chain_saved = pyqtSignal()
    _SS = """
        QDialog{background:#0e0e0e;border:1px solid #1e1e1e;border-radius:12px;}
        QLabel{color:#666;font-family:'Segoe UI';font-size:9px;}
        QLabel#title{color:#e8e8e8;font-size:11px;font-weight:bold;}
        QLabel#err{color:#ff5252;font-size:8px;}
        QLineEdit{background:#161616;border:1px solid #1e1e1e;border-radius:6px;
            color:#e8e8e8;font-family:Consolas;font-size:9px;padding:6px 10px;}
        QLineEdit:focus{border-color:#4fc3f7;}
        QPushButton#save{background:#1a4a60;color:#4fc3f7;border:1px solid #4fc3f7;
            border-radius:6px;font-family:'Segoe UI';font-size:9px;font-weight:bold;padding:6px 18px;}
        QPushButton#save:hover{background:#4fc3f7;color:#0a0a0a;}
        QPushButton#cancel{background:transparent;color:#444;border:1px solid #1e1e1e;
            border-radius:6px;font-family:'Segoe UI';font-size:9px;padding:6px 18px;}
        QPushButton#cancel:hover{color:#888;}
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint |
                            Qt.WindowType.Dialog |
                            Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet(self._SS); self.setFixedWidth(300)
        lay = QVBoxLayout(self); lay.setContentsMargins(20,20,20,20); lay.setSpacing(8)
        t = QLabel("New Chain"); t.setObjectName("title"); lay.addWidget(t)
        lay.addWidget(QLabel("Chain name  (e.g. study mode)"))
        self._name = QLineEdit(); self._name.setPlaceholderText("study mode"); lay.addWidget(self._name)
        lay.addWidget(QLabel("Apps to open  (comma-separated)"))
        self._open = QLineEdit(); self._open.setPlaceholderText("chrome, notepad, vscode"); lay.addWidget(self._open)
        lay.addWidget(QLabel("Apps to close  (optional)"))
        self._close = QLineEdit(); self._close.setPlaceholderText("spotify"); lay.addWidget(self._close)
        self._err = QLabel(""); self._err.setObjectName("err"); self._err.setWordWrap(True); lay.addWidget(self._err)
        btns = QHBoxLayout()
        cancel = QPushButton("Cancel"); cancel.setObjectName("cancel")
        save   = QPushButton("Save");   save.setObjectName("save")
        btns.addWidget(cancel); btns.addStretch(); btns.addWidget(save); lay.addLayout(btns)
        save.clicked.connect(self._save); cancel.clicked.connect(self.reject)

    def _save(self):
        from axon.tools.chains import save_chain
        from config import USER_NAME
        name = self._name.text().strip()
        if not name: self._err.setText("Chain name is required."); return
        steps = []
        for app in [a.strip() for a in self._open.text().split(",") if a.strip()]:
            steps.append({"tool":"app_open","args":{"name":app}})
        for app in [a.strip() for a in self._close.text().split(",") if a.strip()]:
            steps.append({"tool":"app_close","args":{"name":app}})
        if not steps: self._err.setText("Add at least one app."); return
        steps.append({"tool":"notify","args":{"title":name.title(),"message":f"{name.title()} ready, {USER_NAME}."}})
        ok, err = save_chain(name, steps)
        if ok: self.chain_saved.emit(); self.accept()
        else: self._err.setText(err)

    def paintEvent(self, ev):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath(); path.addRoundedRect(QRectF(self.rect()), 12, 12)
        p.fillPath(path, QBrush(QColor("#0e0e0e"))); p.setPen(QPen(C_BORDER,1)); p.drawPath(path); p.end()


def launch_orb(run_chain_fn=None, open_chat_fn=None, start_pos=None) -> AxonOrb:
    orb = AxonOrb(run_chain_fn=run_chain_fn or (lambda *a: None))
    if open_chat_fn: orb.open_chat.connect(open_chat_fn)
    screen = QApplication.primaryScreen().availableGeometry()
    x, y = start_pos if start_pos else (screen.right()-CANVAS-24, screen.bottom()-CANVAS-24)
    orb.move(x, y); orb.show()
    return orb

if __name__ == "__main__":
    import sys
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    launch_orb()
    sys.exit(app.exec())
