#!/usr/bin/env python3
"""Build the IWR-AOP-MODULE UART demo from a local TI mmWave SDK 03.06.02.00-LTS."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile

MAIN_SHA256 = "15d51146d3d9bc0db97584156d48d67f7a5c7b6766704600bbc5f146810949f2"
PROFILE_SHA256 = "cbdbf5973c424b80fdba536c703b39a411eeecd988cce7d0f6ec7fb200f70c35"
PROFILE = "profiles/profile_3d_aop.cfg"
IMAGE = "xwr64xxAOP_mmw_demo.bin"


def checked_source(path, digest):
    text = path.read_text(encoding="ascii")
    if hashlib.sha256(text.encode("ascii")).hexdigest() != digest:
        raise SystemExit(f"Unrecognized {path}. Expected the stock 03.06.02.00-LTS demo.")
    return text


def adapt_demo(text, percent):
    # One-based ranges refer to the exact source validated above. Work backwards.
    lines = text.splitlines(keepends=True)
    del lines[3189 - 1:3192]  # DS3 direction setup
    del lines[3178 - 1:3183]  # GPIO_2 assignment
    lines[3149 - 1:3154] = ["""
    /* K3 FRAME_START (SWRS237C Table 6-1) and U12 SYNC_IN. */
    if (Pinmux_Set_OverrideCtrl(SOC_XWR68XX_PINK13_PADAZ,
            PINMUX_OUTEN_RETAIN_HW_CTRL, PINMUX_INPEN_RETAIN_HW_CTRL) < 0 ||
        Pinmux_Set_FuncSel(SOC_XWR68XX_PINK13_PADAZ, 13U) < 0 ||
        Pinmux_Get_FuncSel(SOC_XWR68XX_PINK13_PADAZ) != 13 ||
        Pinmux_Set_OverrideCtrl(SOC_XWR68XX_PINP4_PADBB,
            PINMUX_OUTEN_RETAIN_HW_CTRL, PINMUX_INPEN_RETAIN_HW_CTRL) < 0 ||
        Pinmux_Set_FuncSel(SOC_XWR68XX_PINP4_PADBB, SOC_XWR68XX_PINP4_PADBB_SYNC_IN) < 0 ||
        Pinmux_Get_FuncSel(SOC_XWR68XX_PINP4_PADBB) != 1)
    {
        System_abort("IWR-AOP-MODULE timing pin configuration failed");
    }
"""]
    del lines[1507 - 1:1509]  # DS3 off
    del lines[1410 - 1:1414]  # DS3 on
    lines[678 - 1:680] = [
        "    .ldoBypassEnable = 3, /* External 1 V shared by RF1, RF2 and VOUT_PA */\n",
        f"    .supplyMonIrDrop = {percent // 3}, /* {percent}% monitor allowance */\n",
        "    .ioSupplyIndicator = 0, /* Board I/O runs at 3.3 V */\n",
    ]
    return "".join(lines)


def profile(text, trigger):
    """Normal frame mode. Leave RF start as an explicit CLI step."""
    commands = []
    for line in text.splitlines():
        args = line.split()
        if not args or line.startswith("%") or args[0] == "sensorStart":
            continue
        if args[0] == "frameCfg":
            args[6] = str(trigger)
        elif args[0] == "guiMonitor":
            args = ["guiMonitor", "-1", "1", "0", "0", "0", "0", "0"]  # points and side info
        commands.append(" ".join(args))
    return "\n".join(commands) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ir-drop-percent", required=True, type=int, choices=(0, 3, 6, 9),
                        help="Supply monitor setting from measured board drop")
    parser.add_argument("--out", type=Path, default=Path("build/firmware"),
                        help="Parent directory for a new isolated build")
    args = parser.parse_args()
    if not os.getenv("MMWAVE_SDK_INSTALL_PATH") or os.getenv("MMWAVE_SDK_DEVICE") != "iwr68xx":
        parser.error("Source the TI SDK setenv.sh for iwr68xx first")
    demo = Path(os.environ["MMWAVE_SDK_INSTALL_PATH"]) / "ti/demo/xwr64xx/mmw"
    source = checked_source(demo / "main.c", MAIN_SHA256)
    cfg = checked_source(demo / PROFILE, PROFILE_SHA256)
    args.out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=args.out, prefix="aop-"))
    print(f"Build directory {work.resolve()}", flush=True)
    # Copy source and build inputs only. Exclude the SDK's prebuilt EVM binaries.
    for path in demo.iterdir():
        if path.name == "makefile" or path.suffix in {".c", ".h", ".cfg", ".mak", ".cmd"}:
            (work / path.name).write_bytes(path.read_bytes())
    (work / "main.c").write_text(adapt_demo(source, args.ir_drop_percent), encoding="ascii")
    for name, trigger in [("software", 1), ("sync", 2)]:
        (work / f"{name}.cfg").write_text(profile(cfg, trigger), encoding="ascii")
    subprocess.run(["make", "-s", "MMWAVE_SDK_LIB_BUILD_OPTION=AOP", "mmwDemo"],
                   check=True, cwd=work)
    image = work / IMAGE
    if not image.is_file() or image.stat().st_size == 0:
        raise SystemExit("No AOP metaimage produced")
    for path in [work / "main.c", work / "software.cfg", work / "sync.cfg", image]:
        print(hashlib.sha256(path.read_bytes()).hexdigest(), path.name, path.stat().st_size)


if __name__ == "__main__":
    main()
