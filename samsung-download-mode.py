#!/usr/bin/env python3
"""Force a Samsung Galaxy into Download (Odin) mode via AT+FUS? on its CDC/ACM port.

Works on macOS and Linux. Standard library only — no pyserial, no drivers needed on macOS.

Why this exists: since One UI 8.5, Samsung gates Download mode behind the "Reboot Device - D2"
screen unless the device has no screen lock or Maintenance mode is enabled. Neither is reachable
on a device that will not finish booting. This path does not care about any of that.

Requirements:
  * The phone must be BOOTED INTO ANDROID so its modem exposes the ACM port. A phone stuck on
    "Phone is starting" still works. The D2 screen itself exposes NO USB at all — force back to
    Android first (hold Volume Down + Power ~10 s).
  * The ACM port must be present. If no AT port is found, the device's USB config may not include
    it; on many models `*#0808#` sets the USB configuration (DM+ACM+ADB).

Usage:
  samsung-download-mode.py --list          # show candidate ports and USB state, change nothing
  samsung-download-mode.py                 # probe once, confirm, then trigger
  samsung-download-mode.py --yes           # no confirmation prompt
  samsung-download-mode.py --port /dev/cu.usbmodemXXXX
  samsung-download-mode.py --self-test     # verify detection logic, send nothing
  samsung-download-mode.py --wait 300 --yes
      # poll for up to 300s instead of checking once, then trigger with no prompt. For a
      # bootlooping/softbricked phone whose USB flickers in and out every few seconds as it
      # reboots — leave this running and it fires the instant the AT port appears.
  samsung-download-mode.py --wait -1 --yes
      # same, but wait indefinitely (Ctrl+C to give up)
"""

import argparse
import glob
import os
import platform
import re
import select
import subprocess
import sys
import termios
import time

SAMSUNG_VID = 0x04E8
DOWNLOAD_PID = 0x685D          # Samsung Mobile USB CDC Composite = Download mode
ANDROID_PIDS = (0x6860,)       # common Samsung Android gadget (MTP/MTP+ACM)
TRIGGER = "AT+FUS?"


# ---------------------------------------------------------------- USB state

def _parse_ioreg(text):
    """Product IDs of Samsung-vendor devices in `ioreg -p IOUSB -l` output.

    Splits into per-device blocks because ioreg does NOT guarantee field order: in Download mode
    it prints idProduct *before* idVendor, which a sequential parser gets wrong.
    """
    found = set()
    for block in re.split(r"\n(?=\s*\+-o )", text):
        vm = re.search(r'"idVendor"\s*=\s*(\d+)', block)
        pm = re.search(r'"idProduct"\s*=\s*(\d+)', block)
        if vm and pm and int(vm.group(1)) == SAMSUNG_VID:
            found.add(int(pm.group(1)))
    return found


def usb_products():
    """Return the set of USB product IDs currently present for Samsung's vendor ID."""
    if platform.system() == "Darwin":
        try:
            out = subprocess.run(["ioreg", "-p", "IOUSB", "-l", "-w", "0"],
                                 capture_output=True, text=True, timeout=20).stdout
        except (OSError, subprocess.SubprocessError):
            return set()
        return _parse_ioreg(out)

    found = set()
    for d in glob.glob("/sys/bus/usb/devices/*/idVendor"):
        try:
            with open(d) as fh:
                if int(fh.read().strip(), 16) != SAMSUNG_VID:
                    continue
            with open(os.path.join(os.path.dirname(d), "idProduct")) as fh:
                found.add(int(fh.read().strip(), 16))
        except (OSError, ValueError):
            continue
    return found


def in_download_mode():
    return DOWNLOAD_PID in usb_products()


def candidate_ports():
    """Serial nodes that could be a phone's ACM port, most likely first."""
    if platform.system() == "Darwin":
        ports = sorted(glob.glob("/dev/cu.usbmodem*"))
    else:
        ports = sorted(glob.glob("/dev/ttyACM*")) + sorted(glob.glob("/dev/ttyUSB*"))
    # Skip obvious non-phones (Bluetooth bridges, debug consoles).
    return [p for p in ports if "debug" not in p.lower()]


# ------------------------------------------------------------------- serial

def at(port, commands, read_s=2.5):
    """Send AT commands, return {command: reply}. Raises OSError if the port cannot be opened."""
    replies = {}
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        a = termios.tcgetattr(fd)
        a[0] = a[1] = a[3] = 0                                      # iflag/oflag/lflag: raw
        a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        a[4] = a[5] = termios.B115200
        a[6][termios.VMIN] = 0
        a[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSANOW, a)
        termios.tcflush(fd, termios.TCIOFLUSH)

        for cmd in commands:
            os.write(fd, (cmd + "\r\n").encode())
            buf, deadline = b"", time.time() + read_s
            while time.time() < deadline:
                if select.select([fd], [], [], 0.2)[0]:
                    try:
                        chunk = os.read(fd, 4096)
                    except (BlockingIOError, OSError):
                        chunk = b""
                    if chunk:
                        buf += chunk
                        deadline = time.time() + 0.6     # extend while data flows
            replies[cmd] = buf.decode(errors="replace").strip()
    finally:
        os.close(fd)
    return replies


def find_at_port(ports):
    """First port that answers AT with OK."""
    for p in ports:
        try:
            if "OK" in at(p, ["AT"], read_s=1.5).get("AT", ""):
                return p
        except OSError:
            continue
    return None


# --------------------------------------------------------------------- main

def wait_for_download(timeout_s=30):
    """Poll for the Download-mode PID. The reboot takes a few seconds — never check instantly."""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if in_download_mode():
            return True
        time.sleep(1)
    return False


def wait_for_at_port(timeout_s):
    """Poll for a Samsung device exposing a port that answers AT. Returns the port, or None if
    the wait ends without one (timeout, or the device reached Download mode on its own).

    timeout_s < 0 waits indefinitely (Ctrl+C to give up). For a bootlooping/softbricked phone
    whose USB connection flickers in and out every few seconds as it reboots — this catches the
    brief window where the AT port exists instead of requiring a precisely timed manual retry.
    """
    if timeout_s == 0:
        return None     # explicit fast path: no iteration, no hardware I/O, no race on the clock
    forever = timeout_s < 0
    deadline = None if forever else time.time() + timeout_s
    last_report = 0.0
    print("Waiting for the phone's AT port to appear"
          + ("" if forever else f" (up to {timeout_s}s)")
          + " — useful while a device is bootlooping. Ctrl+C to give up.")
    try:
        while forever or time.time() < deadline:
            if in_download_mode():
                print("  already in Download mode.")
                return None
            port = find_at_port(candidate_ports())
            if port:
                return port
            now = time.time()
            if now - last_report >= 5:
                print("  ...still waiting")
                last_report = now
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nGiving up (Ctrl+C).", file=sys.stderr)
    return None


def main():
    ap = argparse.ArgumentParser(description="Force a Samsung Galaxy into Download mode.")
    ap.add_argument("--port", help="serial port to use instead of auto-detecting")
    ap.add_argument("--list", action="store_true", help="show state and ports, change nothing")
    ap.add_argument("--yes", "-y", action="store_true", help="skip the confirmation prompt")
    ap.add_argument("--self-test", action="store_true", help="check detection logic, send nothing")
    ap.add_argument("--timeout", type=int, default=30, help="seconds to wait for Download mode")
    ap.add_argument("--wait", type=int, default=0, metavar="SECONDS",
                     help="poll for the phone's AT port instead of checking once; for a "
                          "bootlooping device whose USB flickers in and out. 0 (default) = "
                          "check once and exit if not found. Negative = wait indefinitely "
                          "(Ctrl+C to stop). Ignored if --port is given.")
    args = ap.parse_args()

    if platform.system() not in ("Darwin", "Linux"):
        sys.exit("This script supports macOS and Linux. On Windows use samsung-download-mode.ps1")

    products = usb_products()
    ports = candidate_ports()

    if args.self_test:
        ok = True
        print("self-test")
        print(f"  platform            : {platform.system()}")
        print(f"  samsung usb products: {sorted(hex(p) for p in products) or 'none'}")
        print(f"  candidate ports     : {ports or 'none'}")
        # Regression test: real Download-mode ioreg output prints idProduct BEFORE idVendor.
        reversed_order = '''
  +-o SAMSUNG USB@02100000  <class IOUSBHostDevice>
  |       "idProduct" = 26717
  |       "bNumConfigurations" = 1
  |       "USB Vendor Name" = "Samsung"
  |       "idVendor" = 1256
  +-o OtherThing@01000000  <class IOUSBHostDevice>
  |       "idVendor" = 9999
  |       "idProduct" = 1111
'''
        normal_order = '''
  +-o SAMSUNG_Android@02100000  <class IOUSBHostDevice>
  |       "idVendor" = 1256
  |       "idProduct" = 26720
'''
        cases = (
            ("reversed field order", _parse_ioreg(reversed_order), {26717}),
            ("normal field order", _parse_ioreg(normal_order), {26720}),
            ("ignores other vendors", _parse_ioreg(reversed_order) & {1111}, set()),
            ("empty input", _parse_ioreg(""), set()),
        )
        for name, got, want in cases:
            if got != want:
                ok = False
                print(f"  FAIL {name}: got {got!r}, want {want!r}")
        # --wait 0 (the default) must return instantly with no hardware I/O, not poll/hang.
        t0 = time.time()
        got_wait0 = wait_for_at_port(0)
        waited = time.time() - t0
        if got_wait0 is not None or waited > 1:
            ok = False
            print(f"  FAIL wait_for_at_port(0): returned {got_wait0!r} after {waited:.2f}s, "
                  "want None almost instantly")
        print(f"  download-mode pid   : {hex(DOWNLOAD_PID)} detected now: {in_download_mode()}")
        print("PASS" if ok else "FAIL")
        return 0 if ok else 1

    if args.list:
        print(f"Samsung USB products present: {sorted(hex(p) for p in products) or 'none'}")
        print(f"Candidate serial ports      : {ports or 'none'}")
        print(f"Already in Download mode    : {in_download_mode()}")
        return 0

    if in_download_mode():
        print("Already in Download mode (04E8:685D). Nothing to do.")
        return 0

    port = args.port
    if port:
        try:
            if "OK" not in at(port, ["AT"], read_s=1.5).get("AT", ""):
                print(f"{port} did not answer AT with OK.", file=sys.stderr)
                return 1
        except OSError as e:
            print(f"Cannot open {port}: {e}", file=sys.stderr)
            return 1

    elif args.wait:
        port = wait_for_at_port(args.wait)
        if not port:
            if in_download_mode():
                print("Already in Download mode (04E8:685D). Nothing to do.")
                return 0
            print("No AT port appeared before giving up.", file=sys.stderr)
            return 1

    else:
        if not products:
            print("No Samsung device on USB.", file=sys.stderr)
            print("Connect the phone and make sure it is booted into Android (a phone stuck on\n"
                  '"Phone is starting" is fine). The D2 screen exposes no USB at all.\n'
                  "Tip: --wait SECONDS polls instead of checking once — useful for a\n"
                  "bootlooping device whose USB flickers in and out.", file=sys.stderr)
            return 1
        if not ports:
            print("No serial ports found, even though a Samsung device IS on the bus\n"
                  f"(USB product(s): {sorted(hex(p) for p in products)}).\n"
                  "The device's USB config may not expose the ACM port; on many models\n"
                  "*#0808# selects a configuration that includes it (DM+ACM+ADB).",
                  file=sys.stderr)
            return 1
        print(f"Probing {len(ports)} port(s) for an AT responder...")
        port = find_at_port(ports)
        if not port:
            print(f"Found {len(ports)} serial port(s) ({ports}) but none answered AT with OK.\n"
                  "This usually means: the modem hadn't finished initialising yet (unplug,\n"
                  "wait ~5s after it reconnects, retry), or something else already has the\n"
                  "port open (another instance of this script, screen/minicom, Smart Switch).\n"
                  "Tip: --wait SECONDS polls instead of checking once.",
                  file=sys.stderr)
            return 1

    print(f"AT responder: {port}")
    if not args.yes:
        print("\nThis will REBOOT the phone into Download mode. It does not erase anything,\n"
              "but any unsaved state is lost and the phone will stop being usable until you\n"
              "reboot it out again (hold Volume Down + Power).")
        if input("Continue? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Aborted.")
            return 1

    print(f"Sending {TRIGGER} ...")
    try:
        reply = at(port, [TRIGGER]).get(TRIGGER, "")
    except OSError as e:
        # The port vanishing mid-write means the device accepted it and went down.
        print(f"Port closed while sending ({e}) — usually a success signal.")
        reply = ""
    print(f"  reply: {reply or '(no response)'}")
    print("  note: an info payload AND no response both mean success. What matters is the USB ID.")

    print(f"Waiting up to {args.timeout}s for Download mode...")
    if wait_for_download(args.timeout):
        print("\nSUCCESS — device is in Download mode (04E8:685D). Odin/Thor can flash it now.")
        print("Download mode survives unplugging, so the phone can be moved to another machine.")
        return 0

    print("\nDid not reach Download mode.", file=sys.stderr)
    print(f"Samsung USB products now: {sorted(hex(p) for p in usb_products()) or 'none'}",
          file=sys.stderr)
    print("If the phone rebooted to the D2 screen instead, this path is blocked on that firmware.",
          file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
