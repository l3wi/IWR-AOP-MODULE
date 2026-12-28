# IWR-AOP-MODULE UART bring-up

`build.py` adapts TI's xwr64xx AOP example for the module's shared 1 V RF rail. Use a local [mmWave SDK 03.06.02.00-LTS](https://www.ti.com/tool/MMWAVE-SDK) installation with its Linux build tools, GNU Make, Mono and Python 3.8+. The script checks the stock demo and profile hashes, builds in a new directory and leaves the SDK intact. No firmware is flashed.

## Build

From the repository root, adjust the SDK path as needed. Configure TI's `setenv.sh` for `iwr68xx`. The example below uses **0% for a compile check**. Select 0, 3, 6 or 9 percent from measurements at the PMIC and radar for an actual board. This is the monitor setting in `rlRfLdoBypassCfg_t`. It cannot correct a low supply voltage.

```bash
pushd "$HOME/ti/mmwave_sdk_03_06_02_00-LTS/packages/scripts/unix"
source ./setenv.sh
popd
python3 firmware/build.py --ir-drop-percent 0
```

Each run prints its directory under `build/firmware/` and SHA-256 hashes for `main.c`, two profiles and `xwr64xxAOP_mmw_demo.bin`. Keep generated files local under the TI licence.

## Verify before starting RF

1. Confirm the module's external 1 V rail connects VIN_13RF1, VIN_13RF2 and VOUT_PA. Check the rails, reset timing and flash programming per [the hardware specification](../docs/STG-HW-SPEC-004_IWR-AOP-MODULE.md). The unmodified EVM example has the wrong RF LDO setting for this wiring.
2. Check `gRFLdoBypassCfg` in the generated source and on the target. Expect `ldoBypassEnable = 3`, `ioSupplyIndicator = 0` and `supplyMonIrDrop` equal to the selected percentage divided by three. Verify `rlRfSetLdoBypassConfig` succeeds before `MMWave_open` on the first start. The SDK already checks its return code.
3. Use either USB or a carrier. Send one generated profile over UARTA at 115200 baud, 8N1, checking each response. Both omit `sensorStart`. Send that command separately when ready. UARTB at 921600 baud carries detected points and side information. The profiles use three transmitters in time division and disable LVDS. SPI transport is outside this example.

| Profile | Normal-frame trigger | Bench check |
| --- | --- | --- |
| `software.cfg` | 1, periodic | Verify 100 ms frame spacing at J401.8 |
| `sync.cfg` | 2, external | After `sensorStart` succeeds, apply one 3.3 V rising pulse per frame at J400.3. Start with 0.5 µs pulses 100 ms apart. Compare J401.8 and frame counts against the trigger |

Both modes configure K3 as FRAME_START (mode 13) and U12 as SYNC_IN (mode 1) with pinmux readback. K3 replaces the EVM status LED. The [IWR6843AOP datasheet](https://www.ti.com/lit/ds/symlink/iwr6843aop.pdf) lists K3 mode 13 in Table 6-1. The SDK names these pads K13/PADAZ and P4/PADBB. Check the waveforms on hardware, including the pulse limits in [MSS#44A](https://www.ti.com/lit/er/swrz092b/swrz092b.pdf). Compilation cannot establish RF timing, calibration or power integrity.
