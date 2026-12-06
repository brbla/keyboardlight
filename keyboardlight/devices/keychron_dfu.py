"""Flash a Keychron STM32F4 keyboard (ROM DFU 0483:df11) without touching its settings sector.

The QMK .bin is one image from 0x08000000, but sector 1 (0x08004000–0x08007FFF) is the emulated EEPROM
(platforms/chibios/boards/common/ld/stm32f4xx_common.ld). Writing the whole image would overwrite it with
padding, so sector 0 and 0x08008000.. are written separately. Before writing, the complete flash (original
firmware + settings) is read into the backup folder; both parts are verified by reading them back.
"""
from __future__ import annotations

import glob
import os
import re
import subprocess
import tempfile
import time

DFU = '0483:df11'
SECTOR0 = 0x08000000
EEPROM_START, EEPROM_END = 0x08004000, 0x08008000
BACKUP_DIR = os.path.expanduser('~/.local/share/keyboardlight/backups/keychron')


class FlashError(RuntimeError):
    pass


def _run(args, log, check=True):
    log('$ ' + ' '.join(args))
    r = subprocess.run(args, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise FlashError(f'{args[0]} failed ({r.returncode}):\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}')
    return r


def missing_tools() -> list[str]:
    """Programs flashing needs that are not installed (checked before the keyboard is switched to the bootloader)."""
    import shutil
    return [] if shutil.which('dfu-util') else ['dfu-util']


def dfu_present() -> bool:
    """The STM32 ROM bootloader is on USB (sysfs – no lsusb needed)."""
    vid, pid = DFU.split(':')
    for d in glob.glob('/sys/bus/usb/devices/*'):
        try:
            if (open(d + '/idVendor').read().strip(), open(d + '/idProduct').read().strip()) == (vid, pid):
                return True
        except OSError:
            continue
    return False


def flash_size(log=print) -> int:
    out = _run(['dfu-util', '-l', '-d', DFU], log).stdout
    m = re.search(r'@Internal Flash\s*/0x08000000/([^"]+)"', out)
    if not m:
        raise FlashError('cannot read the flash layout:\n' + out)
    total = 0
    for count, size, unit in re.findall(r'(\d+)\*(\d+)(K|M)', m.group(1)):
        total += int(count) * int(size) * (1024 if unit == 'K' else 1024 * 1024)
    return total


def _upload(addr: int, length: int, path: str, log) -> bytes:
    if os.path.exists(path):
        os.remove(path)
    _run(['dfu-util', '-a', '0', '-d', DFU, '-s', f'0x{addr:08x}:{length}', '-U', path], log)
    return open(path, 'rb').read()


def _download(addr: int, data: bytes, log, leave: bool = False):
    with tempfile.NamedTemporaryFile(suffix='.bin', delete=False) as f:
        f.write(data)
    try:
        # dfu-util may report an error on :leave even though the write succeeded
        _run(['dfu-util', '-a', '0', '-d', DFU, '-s', f'0x{addr:08x}' + (':leave' if leave else ''), '-D', f.name],
             log, check=not leave)
    finally:
        os.unlink(f.name)


def check_image(image: bytes) -> None:
    if len(image) <= EEPROM_END - SECTOR0 or any(image[EEPROM_START - SECTOR0:EEPROM_END - SECTOR0].strip(b'\0\xff')):
        raise FlashError('unexpected image: too small, or code inside the EEPROM sector')
    if image[3] != 0x20 or image[7] != 0x08:
        raise FlashError('not an STM32 firmware image (bad vector table)')


def wait_for_dfu(timeout: float, log=print) -> None:
    if dfu_present():
        return
    log(f'Waiting up to {int(timeout)} s for the DFU bootloader ({DFU}) …')
    deadline = time.time() + timeout
    while not dfu_present():
        if time.time() > deadline:
            raise FlashError('DFU device did not appear')
        time.sleep(0.5)
    time.sleep(1.0)


def flash(image: bytes, tag: str = 'keychron', log=print) -> str:
    """Device must already be in DFU. Returns the path of the full-flash backup."""
    check_image(image)
    stamp = time.strftime('%Y%m%d_%H%M%S')
    os.makedirs(BACKUP_DIR, exist_ok=True)
    size = flash_size(log)
    log(f'flash size {size // 1024} KiB, image {len(image)} B')
    if len(image) > size:
        raise FlashError('image larger than flash')
    backup = os.path.join(BACKUP_DIR, f'{tag}_{stamp}_flash_full.bin')
    full = _upload(SECTOR0, size, backup, log)
    if len(full) != size or not full.strip(b'\0\xff'):
        raise FlashError('flash read-back looks empty (read protection?) – nothing written')
    log(f'full flash backup OK: {backup}')
    part0, rest = image[:EEPROM_START - SECTOR0], image[EEPROM_END - SECTOR0:]
    _download(SECTOR0, part0, log)
    if _upload(SECTOR0, len(part0), os.path.join(BACKUP_DIR, f'{tag}_{stamp}_verify0.bin'), log) != part0:
        raise FlashError(f'sector 0 verify FAILED – re-flash the original image {backup}')
    _download(EEPROM_END, rest, log)
    if _upload(EEPROM_END, len(rest), os.path.join(BACKUP_DIR, f'{tag}_{stamp}_verify1.bin'), log) != rest:
        raise FlashError(f'firmware verify FAILED – re-flash the original image {backup}')
    log('verify OK, starting the firmware')
    # DfuSe erases whole sectors, so leaving DFU = writing the identical (verified) part once more with :leave
    _download(EEPROM_END, rest, log, leave=True)
    deadline = time.time() + 20
    while dfu_present() and time.time() < deadline:
        time.sleep(0.5)
    if dfu_present():
        raise FlashError('still in DFU – unplug and plug the keyboard')
    return backup
