# Galaxy S23 — "Phone is starting" lockout: research findings

Compiled 2026-12-09. Device: Galaxy S23, US unlocked (SM-S911U1 assumed), One UI 9 / Android 17,
locked bootloader, stock, not rooted. Owner knows the password. Data must survive.

Evidence labels used throughout: **[DOC]** documented by Samsung/Google/AOSP · **[MULTI]** several
independent reports · **[ONE]** single anecdote · **[INF]** inference · **[GAP]** could not be confirmed.

---

## 1. The diagnosis

**This is not a lock-screen failure.** The password is accepted, keyguard dismisses, and then
credential-encrypted (CE) storage never finishes unlocking. The phone sits on AOSP's FallbackHome.

The AOSP mechanism explains the confusing symptom exactly **[DOC]**:

- `packages/apps/Settings/src/com/android/settings/FallbackHome.java` — waits for the user-unlocked
  broadcast. Logs `"User not yet unlocked"` while waiting; `"User unlocked but no home; let's hope
  someone enables one soon?"` if unlocked with no launcher; `"User unlocked and real home found;
  let's go!"` then exits.
- `services/core/java/com/android/server/locksettings/LockSettingsService.java` — after a correct
  password runs `unlockKeystore` → `unlockCeStorage` → `unlockUser`. **If CE unlock fails it only
  logs `"Failed to unlock CE storage for %s user %d"` and carries on, still returning "password
  correct".** That is why the keyguard goes away while nothing works.
- `services/core/java/com/android/server/am/UserController.java` — order is locked → unlocking →
  each service's `onUserUnlocking` → `finishUserUnlocked` → broadcast. A service hanging in
  `onUserUnlocking` blocks the broadcast forever; no timeout found on that step.

### Cause table

| `am get-started-user-state 0` | Cause | Signature | Prognosis |
|---|---|---|---|
| `RUNNING_LOCKED` | **A** — CE never unlocked | `Failed to unlock CE storage` (logged as wtf, loud) | Hardest; data encrypted but intact |
| `RUNNING_UNLOCKING` | **C** — service hangs in `onUserUnlocking` | Watchdog / blocked threads in bugreport | Fixable if culprit identified |
| `RUNNING_UNLOCKED` | **D** — no resolvable launcher | FallbackHome logs `no home` | Best case; `pm enable` fixes it |
| — | **B** — credential path broken | `Failed to talk to GateKeeper service`, synthetic-password unwrap errors | Service centre |

Symptoms (no app opens, many Settings pages fail) fit **A or C** better than D **[INF]**. Apps not
built to run before unlock stay hidden until the user is unlocked.

**Data is intact on disk as long as nobody wipes it.** Each reboot + correct password re-runs the CE
unlock, so a transient failure could clear on its own **[INF]**.

---

## 2. The trigger

Google's **"Apps from unverified developers"** advanced sideloading flow — not anything Samsung-specific.
The toggle inside is "Allow apps from unverified developers"; after the wait the options are "Turn on
for 7 days" / "Keep turned on" **[MULTI]**.

- Flow: enable → confirm screen lock → answer the coercion question → **restart, which starts a
  one-time 24-hour security delay** → "Security Delay complete" → confirm again.
- Runs in a Google Play Services component (reported as "Android Developer Verifier" /
  `com.google.android.verifier`, package name **[GAP]**), so Google can change it server-side without
  a firmware update.
- Turning Developer options off afterwards is documented as normal and harmless **[DOC]**.
- **No report anywhere links this flow to a stuck unlock or to failed credential checks [GAP].** The
  causal link in this case is unproven. Nobody documents what runs during that first boot.
- Confirmed present on One UI 9; warnings there mention "mandatory 24-hour security delay" and
  "device restart required to start the delay" **[ONE]**.
- Stable One UI 9 reached the US unlocked S23 on 2026-10-26, build `S911U1UEU8GZIF` **[MULTI]**.

Sources: androidauthority.com/google-android-advanced-flow-sideloading-rollout-begins-3700073/ ·
support.google.com/android/answer/17588095 · 9to5google.com/2026/08/18/… ·
thehackernews.com/2026/03/google-adds-24-hour-wait-for-unverified.html

---

## 3. ⚠ The wipe counter — most urgent practical finding

**Stop entering the password at the Settings credential prompt.**

`ConfirmLockPassword.java` treats any non-match as wrong **including an internal error**, and calls
`reportFailedAttempt()` → `mLockPatternUtils.reportFailedPasswordAttempt()`. That is the counter
behind `getMaximumFailedPasswordsForWipe`; the screen even shows "last attempt before wipe" **[DOC]**.

- Samsung **Auto factory reset** erases the phone after **20 failed attempts** (15 in some older
  guides) **[MULTI]**.
- Whether Samsung counts Settings re-confirmations toward it is **[GAP]**, but on the AOSP counter it
  most likely does **[INF]**.
- One source claims phones that *shipped* with One UI 9 lock permanently after 13 tries, while phones
  *updated* to it keep old behaviour **[ONE]**.

Every retry with the correct password spends a life for nothing.

---

## 4. Why the password fails in Settings — the opening

**Enabling Developer options is a protected action under Android Identity Check** (One UI 7+). Outside
a trusted place, protected actions require **a fingerprint or face; a PIN or password is rejected by
design** **[DOC]**. Changing the screen lock is also protected, and Samsung adds a 1-hour security
delay outside safe places **[MULTI]**.

### ❌ REFUTED by testing, 2026-12-09

The owner initially reported fingerprint working, but **all four Settings actions failed** — Auto
Blocker off, Build number ×7, USB debugging, and Maintenance mode. Every one demands credential
confirmation and every one fails.

**So Identity Check is not the explanation.** The correct reading is cause **A with a damaged Keystore
path**:

- The **keyguard** calls plain `verifyCredential` → succeeds → lock screen dismisses.
- A **protected action in Settings** calls `verifyCredential` **with a challenge**, requiring a
  Gatekeeper HAT / Keystore attestation. That path fails when Keystore or CE state is broken, and
  `ConfirmLockPassword` renders the failure identically to a wrong password **[INF, fits all evidence]**.

This explains every observation at once: the lock screen accepts the password, no in-OS credential
confirmation ever succeeds, and nothing that needs decrypted storage works.

**Consequence: there is no software route into this device from the owner's side.** No adb, no
Settings change, no Maintenance mode, no Download mode, no USB. See §17.

Alternative explanations not excluded **[INF]**: the broken CE unlock leaves the Keystore/Weaver path
returning an error that Settings renders identically to a wrong password; or a throttle (would
normally show a countdown).

Sources: support.google.com/android/answer/15146908 ·
bleepingcomputer.com/news/security/new-android-identity-check-locks-settings-outside-trusted-locations/

---

## 5. USB evidence gathered on this Mac (first-hand)

| Observation | Detail |
|---|---|
| Phone enumerates | `USB Vendor Name = SAMSUNG`, `USB Product Name = SAMSUNG_Android` |
| IDs | `idVendor 0x18D1` (Google), `idProduct 0x2D00` |
| Interfaces | No MTP, no ADB interface — consistent with USB debugging off |
| Stability | Appeared, then **dropped off the bus while still physically connected** |
| Host | MacBook Pro M3 Max, macOS 27.2.1, arm64. `adb` 1.0.41 at `/opt/homebrew/bin/adb` |
| `adb devices` | Empty (expected: no ADB interface exposed) |
| Missing tooling | `pyserial`, `pyusb` not installed |
| **`bNumConfigurations`** | **1** — current configuration 1 |
| **Interface children** | **none** |
| Serial number | `<DEVICE_SERIAL>` (use with Bifrost to fetch exact firmware) |
| `bcdDevice` | 1284 (0x0504), `bDeviceClass` 0 |
| Stability (15-min watcher) | **Continuously present, no transitions.** Earlier apparent drop was transient — the gadget is stable, not flapping |

### 🔄 CORRECTION — the gadget changed at 22:47 and the ACM port APPEARED (first-hand)

The "USB is closed" verdict below applied to the `18D1:2D00` gadget. **It no longer holds.** The
15-minute watcher recorded a personality change:

```
22:43:27  PRESENT  18D1:2D00   (Google VID, no interfaces)
22:47:30  ABSENT
22:47:32  PRESENT  04E8:6860   (Samsung VID, MTP gadget)
22:54:19  ABSENT               (≈47 s gap — consistent with a reboot)
22:55:06  PRESENT  04E8:6860
```

On `04E8:6860` the device exposes **three interfaces**:

| Interface | Class | Meaning |
|---|---|---|
| `MTP@0` | 6 / 1 / 1 | Still-image / PTP file transfer. Claimed by macOS `ptpcamerad`. **No volume mounted** — consistent with CE still locked |
| `CDC Abstract Control Model (ACM)@1` | 2 / 2 / **1** | **AT command modem port** (protocol 1 = AT commands, V.250) |
| `CDC ACM Data@2` | 10 | Data pipe → `IOSerialBSDClient` |

Serial node created: **`/dev/cu.usbmodem<DEVICE_SERIAL>2`** (22:55, serial matches the phone).

**So the §9 AT+FUS route is reachable in this state — contrary to the earlier verdict.** `bNumConfigurations`
is still 1; Samsung's current gadget simply includes ACM *within* configuration 1, so no config switch
is needed at all.

### AT probe result (first-hand, read-only)

```
AT            → OK                                  ← channel works
ATI           → +CME Error:PACM(AP),NOT_ALLOWED_CRO ← gated
AT+DEVCONINFO → (no response)                       ← gated
```

**Samsung's AT command protection is active and refuses even benign queries.** This is the "auth
sequence required" gating reported for One UI 8.5+ (§9). `AT+FUS?` is therefore expected to be
refused the same way unless the `AT+AUTHKEY=` / `AT+DEVAUTH` style sequence is supplied — and that
sequence lives in the 404'd `ducthoe/download-mode` repo **[INF, consistent with §9 reports]**.

Status: **channel open, commands gated.** Real progress, not yet a solve.

Note also: MTP appearing at all is interesting, because AOSP enables file transfer only when the
device is not locked (§6) — so the phone may have reached a *different, further* boot state than
before. Worth establishing before any action that reboots it.

### ⛔ USB was closed in the earlier `18D1:2D00` state (superseded — see above)

**`bNumConfigurations = 1` kills the AT+FUS route outright.** That method requires switching to **USB
configuration 2**, where the CDC/ACM modem interface lives (§9). This device advertises **one**
configuration and exposes **no interfaces whatsoever** — no MTP, no ADB, no CDC. This is not a
probability judgement, it is a descriptor fact. Every serial/AT tool in the §9 inventory is therefore
inapplicable, independent of Auto Blocker, lock state or host OS.

**`0x18D1:0x2D00` is Google's VID with the AOA accessory-mode PID.** Reference points: `18d1:4ee1`
MTP, `4ee2` MTP+adb, `4ee7` adb only, `2d01` accessory+adb. So the Android USB gadget is alive but
exposing no data interface.

**Key conclusion: the earlier Windows detection failure was a host problem, not the phone.** That was
an older Intel Mac under Boot Camp. macOS needs **no Samsung driver at all**. Non-enumeration of a
locked Galaxy is expected anyway (§6).

---

## 6. Why USB offers nothing in this state (expected, not a fault)

- **Auto Blocker** is default-on since One UI 6.1.1 and includes "Block USB connections while locked".
  One UI 8.5 standard Auto Blocker still blocks commands over USB; One UI 9 "Maximum restrictions"
  fully blocks USB while locked **[MULTI]**.
- Auto Blocker also **greys out the USB debugging toggle** as a hard override **[MULTI]**.
- Android 16 Advanced Protection turns off USB data while locked **[MULTI]**.
- AOSP `UsbDeviceManager.java` only enables file transfer when the screen is not locked **[DOC]**.
- Internal storage `/data/media/0` is inside the CE-encrypted area **[DOC]**, so even correct USB
  modes would show nothing useful under cause A **[INF]**.

Sources: androidauthority.com/samsung-one-ui-9-auto-blocker-update-3666893/ ·
alphafoxforensics.com/samsung-auto-blocker-wont-turn-off-a-new-problem-for-mobile-forensics/ ·
makeuseof.com/galaxy-phone-hiding-setting-locks-down-usb-debugging/ ·
source.android.com/docs/security/features/encryption/file-based

---

## 7. The D2 gate

**"Reboot Device — D2" is a deliberate security gate, not a fault.** It appears when Download mode is
attempted while a lock credential is set and Maintenance mode is off **[MULTI, nothing from Samsung]**.

- Introduced with **One UI 8.5**, early 2026. Android Authority reported it 2026-03-11 then corrected
  it 03-12: "Download mode and Odin still work, but you must enable Maintenance mode first" **[MULTI]**.
  Reported as continuing on One UI 9 **[MULTI, third-party]**.
- Other codes seen: D21, D115, D116, D145. No documented meanings. D1/D3: no reports **[GAP]**.
- **What opens it:** Maintenance mode, **or** setting the screen lock to None. Both need a working,
  unlocked UI **[MULTI]**.
- A forced restart only returns to the D2 screen **[MULTI]**. An XDA moderator on an S22 Ultra
  bootloop: "there's no way into download mode from that screen… bring it to service center."
- One report describes a phone **presenting no USB device at all while on the D2 screen** **[ONE]**.
- **Service-only path:** the D2 screen can show a QR code and accept an **8-digit one-time code issued
  by an authorised Samsung operator**, opening Download mode for that session. The owner cannot
  generate it. Unofficial analysis of an S918B; Samsung has not confirmed **[ONE]**.
  github.com/soumarcelino/Samsung-D2-Hidden-OTP-QR-Gate-to-Download-Mode
- **⚠ SUPERSEDED — the QR/operator-code path is no longer needed.** `AT+FUS?` over the ACM port
  bypasses D2 outright (see §16c). The QR notes below are kept for the record only.
- **✅ OWNER-CONFIRMED on this device (2026-12-09):** the owner followed the documented sequence and
  **did successfully bring up the QR code display on the D2 screen.** The QR path therefore exists and
  is reachable on SM-S911U1 / One UI 9 — this is first-hand confirmation of what was previously a
  single unofficial report. What the owner could **not** obtain is the **8-digit one-time code**, which
  is issued only by an authorised Samsung operator. So the gate behaves exactly as described: the
  challenge is presentable by anyone, the response is not. The QR display is a dead end for an owner
  acting alone, and useful only in front of a service operator who can read it and issue the code.
- Changing flashing tool does not help — Odin, Heimdall, odin4, Smart Switch all need Download mode **[INF]**.

Sources: xdaforums.com/t/…-d2-with-device-not-appearing-as-a-usb-device…4797873/ ·
technastic.com/fix-samsung-d2-error-enter-download-mode-one-ui-8-5/ ·
androidauthority.com/samsung-disables-odin-removes-download-mode-3648469/ ·
xdaforums.com/t/s22-ultra-s908u-boot-loop-after-one-ui-8-ota-download-mode-now-only-shows-reboot-device-d2.4791631/

---

## 8. The three-entry Recovery menu is normal now

Samsung removed **Apply update from ADB, Apply update from SD card, Wipe cache partition, View
recovery logs, Run graphics test, Run locale test** in the **February 2026 security update**, first on
S25 / Z Fold7, carried into One UI 8.5 and 9 **[MULTI]**.

Remaining: Reboot system now · Wipe data/factory reset (**DESTRUCTIVE**) · Power off.
"Repair apps" appears in no 8.5/9 list. Downgrading to restore the menu is blocked by security policy.
No setting on the phone controls this; no official way back **[MULTI]**.

**So the owner's recovery menu is behaving exactly as designed, and offers nothing useful.**

Entering recovery on an S23 does require a USB cable to a computer (since One UI 4); without it the
phone boots normally **[MULTI]**. Release buttons when the menu appears or held Power selects "Reboot
system now".

Sources: 9to5google.com/2026/02/27/samsung-galaxy-update-android-recovery-menu-removed/ ·
androidauthority.com/samsung-february-update-android-recovery-menu-3645323/

---

## 9. The AT+FUS / download-mode tool line — dead end for this state

The mechanism is real but the prerequisite is missing.

- **`AT+FUS?` is a genuine Samsung modem command that reboots into Odin/download mode** **[DOC]** —
  atcommands.org/atdb/cmd/AT+FUS. Raw bytes `41 54 2B 46 55 53 3F 0D 0A`.
- Transport: Samsung's CDC/ACM modem interface lives on **USB configuration 2, interface 1**; default
  config 1 shows only MTP. The 2016 `nocve-2016-0004` research states the channel is reachable "even
  when the device is locked" — **but that predates Auto Blocker** **[DOC, dated]**.
  github.com/ud2/advisories/tree/master/android/samsung/nocve-2016-0004
- Variants: `AT+REBOOT=4` (S8), `AT+SUDDLMOD=0,0`, plus `AT+DEVCONINFO`, `AT+SUPPORTFUS`,
  `AT+AUTHKEY=`, `AT+DEVAUTH`. On One UI 8.5 the plain command is **gated behind an auth sequence**,
  which is why new scripts exist. `AT+SWATD=0` / `AT+ACTIVATE` in this role: **[GAP]**.
- **No U/U1 (US) success report exists either way [GAP].** All One UI 8.5/9 successes found were
  international models.

### Tool inventory

| Tool | Requires | Trust |
|---|---|---|
| `auth.py` (XDA 4787581, author fatrio) | **Booted and unlocked phone.** No adb needed. Python3+pyserial | **Repo `github.com/ducthoe/download-mode` is 404; account gone. Attached 902-byte zip unverifiable — do not run** |
| AM19x "Bypass D2" (XDA 4792462) | Not a tool — a procedure. Needs Settings to set lock to None | Procedure, ~4–5 self-reports |
| apeppels/galaxy-at-tool | Unlocked booted phone; sets USB config 0x2 via pyusb | Legitimate open source, S8/S9 era |
| samsung-300k-tool-4-linux | Linux, root, **"fully booted with screen unlocked"** | Legitimate-looking, unaudited |
| nPhoneKIT | Serial/AT path | Open source but ships FRP-unlock, phones home to external servers; its own issue #55 shows the modem port often **fails to appear** on modern devices |
| Samloader / Thor / odin4 / rodin | Operate **after** you are in Download mode | Fine, but not a way in |
| SamFw, Z3X-style box tools, SGTKEif, FRP packages | — | **Paid cracks / lock bypass, commonly malware. Do not download** |

**Every tool that forces Download mode needs a booted, unlocked phone to expose the serial port.**
None has a confirmed success from a FallbackHome-stuck device. One notable detail: Download mode
itself enumerates as `04E8:685D` "SAMSUNG Mobile USB CDC Composite Device" **independent of lock
state** **[MULTI]** — so detection *there* is a separate and better prospect than the current state.

### Other routes into Download mode — all closed
- **301k-ohm USB jig:** dead. It used the micro-USB ID pin; USB-C has none (CC1/CC2) **[MULTI]**.
- **Key combos:** hit D2 unless Maintenance mode is on or the lock is removed. No ordering trick
  bypasses it **[MULTI]**.
- **Safe Mode → set lock to None:** the one interesting lead. An S21 user in a bootloop reached
  Download mode this way **[ONE]**. Unconfirmed from a FallbackHome state.
- **Bootloader unlock:** Samsung removed it in all regions as of One UI 8, so EDL/custom-recovery
  rescue is also blocked **[MULTI]**.
- **Qualcomm EDL test points:** exist at hardware level, not a user-accessible data-rescue path.
- **Pending OTA:** no reliable Download-mode route **[GAP]**.

---

## 10. `*#0808#` and dialer codes

- `*#0808#` (USB settings: DM+MODEM+ADB) historically opens the USB-config menu, but is **frequently
  rejected on US/carrier and recent One UI builds** ("invalid code") **[MULTI, older]**. No 2026 U1
  confirmation **[GAP]**. Often-cited alternative route via Samsung Calculator → `(+30012012732+`.
- `*#9900#` SysDump is documented by Samsung Knox, needs the Phone keypad, and on Android 15+ may need
  Auto Blocker off. It writes to `/log` in internal storage — inside the CE area, so unreachable under
  cause A anyway **[INF]**.
- **Secret codes generally stop working when Auto Blocker is on** **[MULTI]**.
- Reaching the dial pad: the owner reports **calls are received fine and the in-call keypad opens, but
  the dialer cannot be opened directly**. Codes typed on the in-call keypad are sent as DTMF tones,
  **not** handled as secret codes **[INF]**. Emergency dialer does not handle service codes **[GAP]**.
- Host-side USB config switch (control transfer to config 2, as galaxy-at-tool does) only works if the
  phone's USB stack is not clamped by Auto Blocker; evidence indicates it will not materialise here **[INF]**.

---

## 11. Data extraction — what needs CE unlocked

**Everything.** MTP/USB file transfer, `adb pull /sdcard`, Smart Switch (cable or Wi-Fi), DeX, Quick
Share, Samsung Cloud or Google One backup started from Settings, copying to USB OTG. FBE docs confirm
`/data/data` and `/data/media/<user>` use the password-derived key **[DOC]**. The S23 has **no SD card
slot**. Under cause A there is **no unrooted route that copies files** **[DOC + INF]**.

Whether Samsung's software-update page or a Google Play system update can install in this state: **[GAP]**;
expected to fail since those components likely need unlocked storage **[INF]**.

### Check from another device now
- Google One: one.google.com → Storage → Backups → "See details" for device + last backup date.
  Covers apps, settings, SMS, call history — **not** files on internal storage.
  `drive.google.com/drive/backups` now redirects to the Google Dashboard.
- photos.google.com — only safe if Photos backup was on. WhatsApp backups appear in the Google One page.
- account.samsung.com → Samsung Cloud.
- **SmartThings Find:** Ring and Lock confirmed; **Erase data is DESTRUCTIVE**. Whether Remote Unlock
  and Backup still exist is disputed between sources, and Unlock removes the screen lock. **Only Ring
  is clearly safe.**

---

## 12. Odin / HOME_CSC reflash

- Data normally survives with **HOME_CSC**; the plain **CSC** file wipes **[MULTI]**. An S23 on One UI
  8.5 reflashed with HOME_CSC with no data loss **[ONE]**. A same-firmware HOME_CSC reflash fixed an
  S23 that kept relocking after One UI 8.0 **[ONE]**.
- **It is not guaranteed to fix this fault.** An S23+ and an S22 stayed stuck after a HOME_CSC flash
  **[MULTI]**. A reflash replaces system partitions and **cannot repair broken CE state in `/data`**
  **[INF]** — the A8 "Encryption Failed" cases show CE corruption surviving reflash.
- **DESTRUCTIVE pitfalls:** plain CSC instead of HOME_CSC · ticking **Re-partition** · loading a
  **USERDATA** file · if the phone boots to recovery after the flash it needs a reset.
- Fails (not wipes): lower bootloader revision → `SW REV CHECK FAIL` (revision = 5th character from
  the right of the build number); wrong model.
- Auto Blocker's "Block software updates by USB cable" blocks unofficial software via Download mode
  **[DOC]**; its effect on official firmware in Odin **[GAP]**. XDA guides say switch it off first **[ONE]**.
- Odin not detecting: official driver from developer.samsung.com/android-usb-driver, direct cable no
  hub, run as Administrator, close Smart Switch, look for "Samsung Mobile USB CDC Composite Device"
  under Ports **[MULTI]**.

### Firmware
- `S911U1UEU8GZIF` — One UI 9, ~2026-10-26. `S911U1UES8GZK4` — November patch, listed 2026-12-01/02.
  Bootloader revision **8** **[MULTI, trackers not Samsung]**.
- Sources: samfw.com/firmware/SM-S911U1 · **Bifrost** (formerly SamloaderKotlin) runs on
  macOS/Windows/Linux, pulls from Samsung's servers, needs IMEI or serial, usually serves only the
  latest build. Frija is Windows-only.
- Identifying the installed build without a working OS: Settings → About phone; or the stock Recovery
  screen prints the build fingerprint **[INF, unverified on One UI 9]**.

### macOS/Linux flashing
Heimdall development has slowed, S23 support unconfirmed. **OdinMac is Apple-Silicon-only — which
fits this M3 Max machine.** github.com/h4rithd/OdinMac. Open-source `odin4` for Linux claims S23
support (project's own claim). Thor / Galaxy Flasher are Linux-only. Samsung's own Odin4 for Linux was
never publicly released. **All still hit D2, because the gate is on the phone [INF].**

---

## 13. Smart Switch and service centres

- **Smart Switch Emergency Software Recovery:** Samsung's guide does not say whether it keeps data.
  Third parties disagree; the **Initialization tab is DESTRUCTIVE**. It also needs Download mode, so
  it likely hits D2 too **[INF]**.
- **Service centres** appear able to authorise Download mode through D2 **[ONE + INF]**.
  - An S25 stuck on D2 was fixed with data kept, but technicians said "almost all" D2 devices they had
    seen lost data, and repair could take weeks **[ONE]**.
  - Another user was told the motherboard needed replacing — **DESTRUCTIVE** **[ONE]**.
  - Samsung's repair terms: "As part of the Service Repair, Samsung may delete any data on the
    Device" **[DOC]** — samsung.com/levant/service-terms-and-conditions1
  - Samsung moderators' default answer to this symptom is "factory reset, else service" **[MULTI]**.
  - A53 and S21 Ultra owners who knew their passwords were told only a format was possible **[MULTI]**.
  - **No report found of a service centre keeping data in this exact scenario [GAP].**

**What to tell them, in writing:** phone is on One UI 9 · Download mode shows D2 · recovery has three
entries · owner knows the password · want a same-version HOME_CSC reflash with **no reset** · call
before anything that erases.

---

## 14. Comparable cases found

**No public report of this exact failure exists** — not on Galaxy, not on Pixel, not tied to the
sideloading flow or to disabling Developer options. Searched Reddit, Samsung Community, XDA, Google
issue tracker, Android Police, 9to5Google, SamMobile.

Nearest neighbours:
- **A different One UI 9 boot bug (Oct 2026):** phones hung on the boot screen / "Access Denied"
  Welcome screen, blamed on a Samsung server-side or WebView change; S24, S25 Ultra, mostly S26 Ultra.
  **Fix: force restart → Safe mode → turn on Airplane mode *in Safe mode* → restart normally** **[ONE
  for the fix, MULTI for the bug]**. Others suggested turning off the router or removing the SIM.
  The owner tried Safe mode but probably not with Airplane mode or the SIM removed.
- S24 Ultra on One UI 8.5: stuck on "the phone is starting", only Settings reachable, cache wipe did
  not help, no fix posted **[ONE]**. One report says buttons appear at the bottom and Settings was
  "the only way through".
- Unofficial One UI 9 port on an A52: stuck at "Phone is starting" because "the CE storage never
  unlocked" when a PIN was set **[ONE]** — closest match to the mechanism.
- Older causes of this screen: **Power saving mode** (Android 10–12) **[MULTI]**; SystemUI or system
  apps disabled via adb debloating **[ONE]**; a broken Secure Folder user **[ONE]**; low free storage **[INF]**.
- Clearing One UI Home's data, or changing Home screen layout, fixed similar cases **[ONE each]** —
  loses only the home-screen layout, not user files.

---

## 15. adb command reference (for when a channel opens)

Safe reads, work while the user is locked **[INF unless marked]**:

```sh
adb devices -l
adb shell am get-started-user-state 0   # [DOC] decisive: RUNNING_LOCKED vs UNLOCKING vs UNLOCKED
adb shell dumpsys mount                 # which users' CE storage is unlocked
adb shell dumpsys user
adb shell dumpsys lock_settings
adb shell cmd package resolve-activity --user 0 -a android.intent.action.MAIN -c android.intent.category.HOME
adb shell pm list packages -d            # disabled packages
adb logcat -b all -d > s23.log
adb bugreport s23-bugreport.zip
adb shell settings list global
adb shell settings list secure
```
Grep the log for: `FallbackHome|LockSettingsService|vold|fscrypt|UserController|SystemServiceManager|Watchdog`

Possible fixes:
- Cause D: `adb shell pm enable com.sec.android.app.launcher` — **verify the real package name from
  `pm list packages -d` first [GAP]**.
- Cause A: `adb shell cmd lock_settings verify --old '<password>'` — syntax **[DOC]**
  (`verify [--old <CREDENTIAL>] [--user USER_ID]`). Re-runs the path that calls `onCredentialVerified`
  and so retries the CE unlock **[INF]**. **Use once:** a wrong entry counts as a failed attempt, and
  the password is echoed in plain text.
- `am unlock-user 0` — documented to work **only if the user has no PIN/pattern/password**, so it does
  nothing here **[DOC]**.

**NEVER RUN — DESTRUCTIVE or credential-changing:** `cmd lock_settings clear` · `set-pin` ·
`set-password` · `set-pattern` (all re-key the password protection) · `pm clear` · `pm uninstall` ·
recovery Wipe data/factory reset · SmartThings Find "Erase data".

---

## 15b. Hypotheses: what actually corrupted the credential path (2026-12-10, no logs — unconfirmed)

Ranked by fit to the exact trigger sequence (enable sideloading flow → challenge-bound credential
confirm → **forced restart** → Developer options off → **second restart** within minutes):

1. **Keystore/KeyMint desync from an unclean restart mid-write.** SP architecture keeps Gatekeeper
   enrollment (password check) and a Keystore-wrapped SP blob (needed to unwrap the CE key) as
   separate secrets that can desync independently. Fits exactly: plain keyguard verify succeeds
   (Gatekeeper fine), every challenge-bound confirmation and CE unlock fails (Keystore side broken).
   Documented analogue: Nexus 5X / LineageOS, `SyntheticPasswordCrypto.decryptBlob →
   KeyNotYetValidException`, traced to a secure-element/Keystore2 state disagreement after an unusual
   boot (§forensic research, "documented negatives").
2. **The second restart compounded it.** Google's documented flow is enable → restart → wait 24h →
   confirm. The owner's sequence inserted an extra restart (to turn Developer options back off)
   minutes after the first — an order never tested by Google or Samsung. Interrupting pending
   component state with a second restart is a classic desync trigger.
3. **vold auth-token mismatch**, per the one close documented case (A52 custom-ROM port, §17): vold
   rejected a non-empty token on a particular boot path and stayed locked on every subsequent normal
   boot. Weak basis for trying a newer AP build, since `vold` ships there.
4. **Cannot rule out ordinary storage corruption** coincidental with the timing — low free storage,
   an incomplete journal commit, UFS wear-leveling. No evidence either way; free storage was never
   checked before the incident.

**If a root shell or adb is ever obtained, pull Keystore2/KeyMint boot-time logs and vold's
token-handling logs around the unlock attempt** — that is where this class of fault would show up and
would turn this from hypothesis into diagnosis.

---

## 16. Open questions / known gaps

1. Whether the sideloading flow actually caused this — unproven, no reports.
2. Whether `AT+FUS` tools or `*#0808#` behave at all on **US U1** One UI 9 — no evidence either way.
3. Whether anything works from a **FallbackHome-stuck** state — unconfirmed in every source found.
4. Whether Samsung's Auto factory reset counter includes Settings re-confirmations.
5. Whether Maintenance mode can be turned on while CE storage is locked.
6. Exact `dumpsys mount` / vold log wording, and the One UI Home package name.
7. Whether a software update can install from this state.

Research caveats: several XDA pages, SamMobile and DroidWin returned 403 to automated fetches, so some
claims rest on search snippets rather than the primary page. Treat exact command strings as "reported",
not verified against hardware. Reddit returned no results through the search tool used.

---

## 16b. LIVE AT CHANNEL — session log, 2026-12-09 ~23:00

> ⚠ **The most important operational note in this document.** This channel is the only open route
> into the device. It did **not** exist on the previous boot (gadget was `18D1:2D00`, zero interfaces).
> It may not survive a reboot. **Do not power-cycle or unplug the phone casually.**

### Current state
- USB: `04E8:6860` "SAMSUNG_Android", `bNumConfigurations = 1`, serial `<DEVICE_SERIAL>`
- Interfaces: `MTP@0` (class 6) · `CDC ACM control@1` (class 2/2/**1** = AT) · `CDC ACM data@2` (class 10)
- Serial node: **`/dev/cu.usbmodem<DEVICE_SERIAL>2`**
- Phone screen: still "Phone is starting" (owner-confirmed; MTP exposure does **not** mean unlocked)
- No volume mounted, no PTP content — consistent with CE storage still locked

### Probe tool
A small stdlib-only AT probe script (no pyserial; raw termios at 115200, read window extended while
data flows):
```sh
python3 atprobe.py <serial-device-node> "AT" "ATI"
```

### Commands sent and exact replies

| Command | Reply | Reading |
|---|---|---|
| `AT` | `OK` | Channel live |
| `ATI` | `+CME Error:PACM(AP),NOT_ALLOWED_CRO` | Gated. "PACM" = protected AT command, AP side |
| `AT+DEVCONINFO` | *(no response)* | Gated or unsupported |
| `AT+FUS?` | info payload + `#OK#` + `OK` | **Answered, not refused** |

`AT+FUS?` full response (IMEI redacted below — **sensitive, do not share or send to any service**;
re-read it any time by re-running the command):
```
(<DEVICE_IMEI>);UN(<DEVICE_UN_ID>);PN(,);CON(AT,MTP);LOCK(NONE);
LIMIT(FALSE);SDP(RUNTIME);HVID(Data:196609,Cache:262145,System:327681)
#OK#
```

### What this establishes
1. **The AT gate is selective, not closed.** `ATI` refused but the FUS-family command answered fully.
   So a partially privileged channel exists.
2. ### ✅✅ RESOLVED — `AT+FUS?` DOES trigger Download mode. Reproduced 23:57, 2026-12-09.

   **`AT+FUS?` over the CDC/ACM port puts this device into Download mode, bypassing the D2 gate,
   with a screen lock set, with no Maintenance mode, no key combo, and no user power-cycle.**

   Confirmed state after firing it: `idVendor 0x04E8`, **`idProduct 0x685D`**, `USB Product Name
   "SAMSUNG USB"`, `USB Vendor Name "Samsung"`, new node `/dev/cu.usbmodem2101`.

   ⚠ **My earlier "refuted by direct test" verdict was WRONG, and the owner was right both times.**
   The error was timing, not substance: the command initiates a reboot, and the instantaneous USB
   check ran before the device had gone down. Lesson recorded in the RUNBOOK — **always wait a few
   seconds before checking.**

   Observed response varies and **both forms mean success**:
   - Run 1 (original firmware): returned the `(IMEI);UN(...);CON(AT,MTP);...` payload + `#OK#`.
   - Run 2 (after the Odin flash): **`(no response)`** — the modem accepted the command and dropped
     off the bus. A `FileNotFoundError` on the old serial node is itself a success signal.

   **Significance:** every source in this research states that passing D2 requires Maintenance mode,
   removing the screen lock, or an operator-issued code (§7). This is a working owner-side bypass that
   appears nowhere in the public record. It also means **Download mode is available on demand** for
   this device, which de-risks every future attempt.

   Full procedure and ready-to-run script: `samsung-download-mode.py` / `.ps1` in this same folder,
   see `README.md`.
3. **`CON(AT,MTP)` names the active USB function set.** If an AT command can add **ADB** to that set,
   the owner gets `adb` with no UI involvement — the `*#0808#` capability without the dialer. **This is
   the strongest remaining lead** and is under research.
4. **`LOCK(NONE)`** — ambiguous. Most likely carrier/network lock, which is correct for a U1 factory-
   unlocked handset **[INF]**. The alternative reading (no screen-lock credential registered) would be
   a major clue to the CE failure. **Not interpreted pending research — do not act on either reading.**
5. `HVID(Data:…,Cache:…,System:…)` suggests partition/volume identifiers are queryable.

### ⚠ Discipline for this channel
- **Do not blind-fire AT commands.** Samsung's AT set includes factory-reset, NV/EFS-clear and
  partition-write commands. A wrong command here destroys the data this whole exercise exists to save.
- Send nothing until its exact effect is sourced. An honest "unknown" beats a plausible guess.
- Keep the phone plugged in and **do not reboot** while this channel is the active lead.

### Tested and failed, 2026-12-09
- **Airplane mode from the quick panel, then reboot** — owner performed it; **no change**, still
  "Phone is starting". The §14 network-hang hypothesis (and the Oct 2026 One UI 9 analogue fix) is
  therefore **tested and dead** for this device.

### ⛔ Odin is not available right now
The phone is on `04E8:6860`. Odin requires **Download mode = `04E8:685D`**. The phone never rebooted
and the D2 gate (§7) is untouched. **Odin cannot detect the device in this state** — attempting it is
wasted effort, and the power-cycle involved risks losing the ACM port above. If Download mode is ever
reached, §12 governs: BL+AP+CP+**HOME_CSC** only, matching U1 build, bootloader revision ≥ 8, never
plain CSC, never Re-partition — and remember a reflash rewrites *system* while the fault is in `/data`.

---

## 16c. ODIN FLASH PERFORMED — outcome, 2026-12-09 late

**Owner reached Download mode and completed an Odin flash successfully, omitting CSC to preserve user
data. Result: the phone is STILL stuck on "Phone is starting".**

This is the single most decisive test of the session, and it settles a question the public record
could not:

1. **A HOME_CSC-style flash does NOT fix this fault.** Previously this rested on two unverifiable
   third-party anecdotes (an S22 and an S23+, §12, tagged `[ONE]`/`[MULTI]` and explicitly flagged as
   unread primary sources). It is now **confirmed first-hand on SM-S911U1 / One UI 9** — the strongest
   evidence in this document.
2. **The fault is therefore in `/data`, not in the system partitions.** A flash rewrites BL/AP/CP and
   leaves `/data` untouched; the symptom survived unchanged. This confirms the §1 diagnosis (cause A:
   CE storage / Keystore state) and eliminates "corrupted system image" entirely.
3. **The data was not lost.** Omitting CSC worked as intended. The device is no worse off.
4. **Download mode is reachable on this device after all** — by whatever route the owner used. The D2
   gate is therefore not absolute here. ⚠ This supersedes the §7 assumption that Download mode was
   permanently closed, and means Odin is available for future attempts.

### What this rules in and out for a next attempt

| | |
|---|---|
| **Ruled out** | System-partition corruption · any fix that only rewrites BL/AP/CP · "reflash and it'll be fine" |
| **Still open** | Whether a **newer build** behaves differently (see below) · whether a fresh system restores the credential path · everything in §17 |

**ANSWERED 2026-12-10: the owner flashed the OCTOBER build (`S911U1UEU8GZIF`).**
Therefore the **November build `S911U1UES8GZK4` is still untried**, and it is the live next move.

**The one genuinely live question:** which build was flashed? If it was the **same** build
(`S911U1UEU8GZIF`), then flashing the **newer** `S911U1UES8GZK4` is still untried — and that matters,
because the closest published analogue to this failure (the A52 One UI 8.5 case, §17 research) was
**"CE storage never unlocked" caused by a vold auth-token mismatch, fixed by a software update with
data intact**. A newer AP could carry exactly such a fix. If GZK4 was already flashed, that avenue is
closed too.

**Cheapest high-value test now that the system is freshly flashed:** try Settings → About phone →
Software information → tap Build number ×7 **once**. If a fresh system restores the
challenge-bearing credential path, Developer options → USB debugging → `adb` opens the diagnosis
route (§15) that was closed all session. If it still answers "Try Again", the fault is confirmed to
live entirely in `/data` credential state. ⚠ **Once only** — the failed-attempt counter (§3) is still
running and its total is still unknown.

---

## 17. Where this stands after testing (2026-12-09)

Everything owner-side has now been tested and failed. Confirmed closed: Recovery (3 entries),
Download mode (D2), Developer options / adb, Auto Blocker toggle, Maintenance mode, USB in all forms
(§5), AT+FUS tools (§5 descriptor proof), USB jig, bootloader unlock, every file-copy route (§11).

### ⚠ Acute risk: the wipe counter

The four failed Settings attempts each probably incremented Samsung's Auto factory reset counter
(§3, ~20 strikes). **The count so far is unknown and must be established before anything else.** The
phone can erase itself. Lock-screen entries that *succeed* do not count; the Settings prompts do.

### Remaining options, by cost

**Free, non-destructive, worth doing in order.** Each reboot re-runs the CE unlock, so a transient
failure could clear by itself **[INF]**. None of these touches a Settings credential prompt.

1. **Airplane mode from the quick panel (which works), then reboot.** Tests the hypothesis that a
   system service is hanging in `onUserUnlocking` waiting on a network call — plausible because the
   trigger lives in a Google Play Services component that phones home (§2), and because the analogous
   Oct 2026 One UI 9 boot bug was server-side and **fixed exactly this way** (§14).
2. **Remove the SIM, power off the router, reboot.** Same hypothesis, harder cut.
3. **Safe mode + Airplane mode in Safe mode, then a normal restart** — the documented fix for the
   Oct 2026 bug. The owner tried Safe mode but not this combination.
4. **Let the battery drain completely, then charge and cold-boot.**
5. **Simple repeated reboots**, a few times, on the charger.

**Paid / external, if the above fails.**

6. **Keep the phone charged, online and unwiped and wait.** The trigger is a Google-updatable
   component, and the comparable bug was fixed server-side within days **[INF]**. Costs nothing.
7. **Samsung service centre.** Only party who can pass D2, via the operator-issued 8-digit code (§7).
   Demand the §13 written terms. Data outcomes are mixed and a motherboard swap loses everything.
8. **Professional forensic extraction with the known password.** The serious option when data matters
   more than the handset: labs running Cellebrite Premium / Magnet / GrayKey-class tooling can
   sometimes extract from a Samsung when the passcode is known. Feasibility for S23 / One UI 9 is
   **[GAP]** — get a written quote and a no-extraction-no-fee term. Do **not** wipe the phone before
   exhausting this, and do not let a service centre touch it if this is the chosen route.

### Do not do
Set the screen lock to None (re-keys CE protection; could orphan the key permanently) · Samsung Find
"Unlock" remotely (same problem) · SmartThings Find "Erase data" · factory reset · any further
Settings credential attempt.
