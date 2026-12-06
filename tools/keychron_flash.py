#!/usr/bin/env python3
"""Flash a Keychron STM32F4 keyboard without touching its settings – see keyboardlight/devices/keychron_dfu.py.

  1. (keyboard running) read-only HID backup of all settings
  2. wait for the DFU bootloader (KeyBoardLight firmware: jumps there by itself; stock: hold Esc while plugging in –
     note that Esc/bootmagic erases the key map, macros and lighting settings; the HE calibration and profiles
     survive – tested 2026-12-06)
  3. full flash backup, write sector 0 + rest separately, verify, start

Usage: tools/keychron_flash.py FIRMWARE.bin [--no-hid-backup] [--wait SECONDS]
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))

from keyboardlight.devices import keychron_dfu as dfu  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('firmware')
    ap.add_argument('--no-hid-backup', action='store_true')
    ap.add_argument('--wait', type=int, default=600, help='seconds to wait for the DFU device')
    a = ap.parse_args()
    image = open(a.firmware, 'rb').read()
    dfu.check_image(image)
    if dfu.missing_tools():
        sys.exit('missing: ' + ', '.join(dfu.missing_tools()) + ' – install it first: sudo pacman -S dfu-util')
    backup = None
    if not dfu.dfu_present():
        from keyboardlight.devices.keychron import Keychron, full_backup
        with Keychron() as dev:
            if not a.no_hid_backup:
                backup = full_backup(dev, os.path.join(dfu.BACKUP_DIR,
                                                       time.strftime('k10he_%Y%m%d_%H%M%S_before_flash.json')))
                print('HID backup:', backup)
            if dev.kbl_info():
                print('KeyBoardLight firmware: jumping to the bootloader (settings are kept)')
                dev.jump_to_bootloader()
    dfu.wait_for_dfu(a.wait)
    print('done, original flash saved to', dfu.flash(image, 'k10he'))
    if backup:
        restore_via(backup)


def restore_via(backup: str):
    """A build from another day resets the VIA key map and macros (QMK's build-date magic) – put them back."""
    from keyboardlight.devices.keychron import Keychron, KeychronError, restore
    for _i in range(30):
        time.sleep(0.5)
        try:
            with Keychron() as dev:
                done = restore(dev, backup, only_via=True)
            print('restored after flash:', ', '.join(done) if done else 'nothing differed')
            return
        except (KeychronError, OSError):
            continue
    print('WARNING: keyboard not found after flashing – restore the key map with the app from', backup)


if __name__ == '__main__':
    try:
        main()
    except dfu.FlashError as e:
        raise SystemExit(str(e))
