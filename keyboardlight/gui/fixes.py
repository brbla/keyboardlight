"""Dialogs offering system fixes (keyboard access, missing programs) – asked once, then checked."""
from __future__ import annotations

import shutil

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QMessageBox

from keyboardlight import system_fix
from keyboardlight.i18n import _

_asked_access = False


def _run(parent, script: str) -> bool:
    if not system_fix.can_elevate():
        QMessageBox.information(parent, 'KeyBoardLight', _('Spusťte v terminálu:') + '\n\n'
                                + system_fix.manual_command(script))
        return False
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        ok, err = system_fix.run_as_root(script)
    finally:
        QApplication.restoreOverrideCursor()
    if not ok and err != 'cancelled':
        QMessageBox.warning(parent, 'KeyBoardLight', _('Oprava se nepovedla: {err}').format(err=err) + '\n\n'
                            + _('Ručně v terminálu:') + '\n' + system_fix.manual_command(script))
    return ok


def offer_access_fix(parent, retry) -> bool:
    """The keyboard is there but the app may not open it. Offer to install / reload the udev rule (once per run),
    then call retry() – True when the keyboard opens now."""
    global _asked_access
    if _asked_access:
        return False
    _asked_access = True
    missing = not system_fix.installed_rule() or system_fix.rule_outdated()
    text = (_('Aplikace nemá přístup ke klávesnici: v systému chybí její pravidlo (udev), nebo je zastaralé.')
            if missing else
            _('Aplikace nemá přístup ke klávesnici: pravidlo (udev) je nainstalované, ale pro připojenou klávesnici '
              'se ještě nepoužilo – obvykle hned po instalaci.'))
    if QMessageBox.question(parent, 'KeyBoardLight', text + '\n\n' + _('Opravit teď? Systém se zeptá na heslo.')) \
            != QMessageBox.StandardButton.Yes:
        return False
    if not _run(parent, system_fix.access_fix_script()):
        return False
    if retry():
        return True
    QMessageBox.information(parent, 'KeyBoardLight', _('Pravidlo je načtené, ale přístup pořád chybí. Odpojte a znovu '
                                                       'připojte klávesnici a klikněte na „Znovu připojit“.'))
    return False


def offer_programs(parent, programs: list[str], packages: list[str], why: str) -> bool:
    """Missing programs for one feature: offer to install the packages, then check the programs are there."""
    text = why + '\n\n' + _('Chybí: {what}.').format(what=', '.join(programs))
    if not shutil.which('pacman'):
        QMessageBox.information(parent, 'KeyBoardLight', text + '\n\n' + _('Nainstalujte balíček: {pkg}').format(
            pkg=', '.join(packages)))
        return False
    if QMessageBox.question(parent, 'KeyBoardLight', text + '\n\n' + _('Doinstalovat teď? Systém se zeptá na heslo.')) \
            != QMessageBox.StandardButton.Yes:
        return False
    if not _run(parent, system_fix.packages_script(packages)):
        return False
    still = [p for p in programs if not shutil.which(p)]
    if still:
        QMessageBox.warning(parent, 'KeyBoardLight', _('Pořád chybí: {what}.').format(what=', '.join(still)))
        return False
    return True
