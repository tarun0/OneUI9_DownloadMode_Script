# samsung-download-mode — force a Galaxy into Download mode without buttons, PIN removal, or Maintenance mode

Since One UI 8.5, Samsung gates Download mode behind a "Reboot Device — D2" screen: you can't enter
Download mode via the volume-key combo unless the device has **no screen lock set**, or **Maintenance
mode** is already enabled. Both of those require a phone that boots normally far enough to reach
Settings. If your phone is stuck — bootlooping, stuck on a boot animation, stuck on "Phone is
starting", or otherwise unable to reach the home screen — you are locked out of Download mode too,
which also locks you out of Odin as a repair tool. It's a real catch-22, and Samsung's own support
channels mostly just point to a factory reset.

**This script bypasses that gate.** It sends the AT command `AT+FUS?` to the phone's USB modem
(CDC/ACM) interface, which reboots the device straight into Download mode — no key combo, no
Maintenance mode, no removing the screen lock, no root, no unlocked bootloader required.

## Does this apply to you?

- Your phone is a Samsung Galaxy on **One UI 8.5 or later** and tries to enter Download mode, but
  instead shows **"Reboot Device — D2"**.
- The phone **boots into Android at all**, even if it never gets past a lock screen or a "stuck"
  screen like FallbackHome ("Phone is starting"). The modem that answers this command lives in
  Android's USB stack, so the phone has to be running Android, not sitting on the D2 screen itself
  (which exposes no USB at all) or fully powered off.

If your phone is completely dead, bricked at the bootloader level, or hardware-damaged, this will not
help — there has to be a live Android USB modem to talk to.

## Requirements

- **macOS or Linux:** `samsung-download-mode.py`. Python 3, standard library only — no pip installs,
  no drivers needed on macOS. Linux uses the in-kernel `cdc_acm` driver.
- **Windows:** `samsung-download-mode.ps1`. PowerShell 5.1+. You **do** need the
  [Samsung USB driver](https://developer.samsung.com/android-usb-driver) installed — unlike macOS,
  Windows will not show the modem's COM port without it.
- A USB-C (or micro-USB, on older models) data cable, plugged in directly — not through a hub if
  avoidable.

Neither script is tied to any specific phone model, carrier, or region. They detect any Samsung
device by USB vendor ID and probe every serial port they find.

## Usage

```sh
# macOS / Linux
python3 samsung-download-mode.py --list        # read-only: show current state, change nothing
python3 samsung-download-mode.py --self-test   # read-only: verify detection logic, send nothing
python3 samsung-download-mode.py               # probe, ask for confirmation, then trigger
python3 samsung-download-mode.py --yes         # skip the confirmation prompt
python3 samsung-download-mode.py --port /dev/cu.usbmodemXXXX   # use a specific port
```

```powershell
# Windows
.\samsung-download-mode.ps1 -List
.\samsung-download-mode.ps1 -SelfTest
.\samsung-download-mode.ps1
.\samsung-download-mode.ps1 -Port COM7 -Yes
```

## Reading the result

**`AT+FUS?` may reply with a block of device info, or with nothing at all — both mean it worked.**
A "no response", or the port disappearing partway through, is the modem accepting the command and
going down to reboot. Don't judge success by the reply text; judge it by the USB ID afterward. Both
scripts poll for up to 30 seconds and tell you plainly whether Download mode was reached.

**Never check instantly after sending the command.** The reboot takes a few seconds. Checking USB
state immediately still shows the old device — this looks exactly like failure and isn't. The scripts
already account for this; if you're checking by hand, wait.

| USB ID | Meaning |
|---|---|
| `04E8:685D` | **Download mode.** Odin, Thor, or another flashing tool can see it now. |
| `04E8:6860` | Normal Android USB gadget (often MTP + the modem port). Not flashable yet. |
| `18D1:2D00` | Google accessory-mode ID, no usable interfaces. No AT channel available — reboot the phone and try again. |

## If no port is found

Some devices or regions don't expose the modem interface in their default USB configuration. On many
models the dialer code `*#0808#` opens a USB settings menu where you can select a configuration that
includes it (labelled something like DM+ACM+ADB). This needs the dialer to be reachable, which won't
be true on every stuck device — if you can't get to it, this method may not be available to you on
your current firmware.

## What this does NOT do

- It does not erase anything. Entering Download mode doesn't touch your data by itself — **flashing
  something while you're there can**, so be careful what you load once you're in. Use HOME_CSC, not
  plain CSC, if you want to keep your data; never flash a USERDATA file or tick "Re-partition" unless
  you intend to wipe the device.
- It does not unlock the bootloader, root the device, or bypass FRP/account locks. It only gets you
  into the bootloader's Download mode, which is a normal, Samsung-provided mode — this script just
  reaches it through a path Samsung didn't intend to be the only door closed.
- It sends exactly one command beyond a basic `AT` liveness check: `AT+FUS?`. It does not probe or
  send any other AT command, several of which are destructive (factory reset, NV/EFS erase, IMEI
  changes). Do not extend this script to send other AT commands without first confirming exactly
  what they do — Samsung's AT command set is undocumented and some of it is genuinely dangerous.

## Further reading

`FINDINGS.md` in this folder is the full research behind this: the AOSP mechanism for the
"Phone is starting" lockout, Samsung's recovery-menu and Download-mode changes since One UI 8.5,
a tool inventory with trust notes, and what does and doesn't survive an Odin reflash. Sanitised
of all device-identifying details from the original case.

## Background

Found while trying to recover a Galaxy S23 (One UI 9) that was stuck on "Phone is starting" after a
credential-encrypted storage failure, with every official route to Download mode (the key combo,
Maintenance mode, the D2 QR/operator-code flow) closed off by the same screen-lock gate. It didn't end
up fixing that particular phone — the underlying fault was deeper than Download mode could reach —
but the bypass itself worked cleanly and reproducibly, and the gate it gets around affects anyone in
a similar stuck state. Sharing it in case it saves someone else's device, or at least their data.

## License

MIT — see `LICENSE`. Use it, fork it, extend it.
