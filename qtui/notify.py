"""任务结束后的提醒：托盘气泡 + 任务栏闪烁 + 提示音。

长片跑一两个小时，人不在电脑前；跑完（或失败）得有动静。三条都做，
因为每条单独都可能哑掉：托盘被系统设置关掉、窗口本来就在前台、
声音被静音。

托盘图标按需创建——不是一打开应用就常驻托盘，只有真发过通知才出现。
双击托盘图标把窗口拉回前台。
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication, QSystemTrayIcon


class Notifier(QObject):
    def __init__(self, window, icon=None, parent: QObject | None = None):
        super().__init__(parent or window)
        self._window = window
        self._icon = icon
        self._tray: QSystemTrayIcon | None = None
        self._tray_tried = False

    # ------------------------------------------------------------
    # 托盘
    # ------------------------------------------------------------

    def _ensure_tray(self) -> QSystemTrayIcon | None:
        if self._tray is not None or self._tray_tried:
            return self._tray

        self._tray_tried = True

        try:
            if not QSystemTrayIcon.isSystemTrayAvailable():
                return None

            tray = QSystemTrayIcon(self._icon, self)
            tray.setToolTip("Onkoku")
            tray.activated.connect(self._on_tray_activated)
            tray.show()
            self._tray = tray
        except Exception:
            self._tray = None

        return self._tray

    def _on_tray_activated(self, reason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._raise_window()

    def _raise_window(self) -> None:
        window = self._window

        if window is None:
            return

        try:
            window.showNormal()
            window.raise_()
            window.activateWindow()
        except Exception:
            pass

    # ------------------------------------------------------------
    # 通知
    # ------------------------------------------------------------

    def notify(self, title: str, body: str, ok: bool = True) -> None:
        """发一条系统通知。任何一条通道失败都不影响其它通道。"""
        tray = self._ensure_tray()

        if tray is not None:
            try:
                icon = (
                    QSystemTrayIcon.MessageIcon.Information
                    if ok
                    else QSystemTrayIcon.MessageIcon.Warning
                )
                tray.showMessage(title, body, icon, 8000)
            except Exception:
                pass

        # 任务栏闪烁：只在窗口不在前台时有用，前台时本来就是亮的
        try:
            window = self._window

            if window is not None and not window.isActiveWindow():
                QApplication.alert(window, 4000)
        except Exception:
            pass

        self._beep(ok)

    @staticmethod
    def _beep(ok: bool) -> None:
        try:
            if sys.platform == "win32":
                import winsound

                winsound.MessageBeep(
                    winsound.MB_ICONASTERISK if ok else winsound.MB_ICONHAND
                )
            else:
                QApplication.beep()
        except Exception:
            pass
