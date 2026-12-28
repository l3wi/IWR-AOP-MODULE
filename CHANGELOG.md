# Changelog

All notable changes are documented here, following [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [1.1] - Unreleased

- Rework the 1 V and 1.8 V distribution and route Buck2 feedback to the radar end of the feed.
- Add C630 on SYS_5V, isolate USB TX with U201, and reduce R208 and R417 to 100 Ω.
- Recenter BGA vias and escapes, increase pour relief, preserve U600 stencil geometry and omit C605 paste.
- Refresh the assembly STEP and production data, verify polarized placement and include [validation](docs/validation.md) and [SDK bring-up](firmware/README.md) tools.

## [1.0] - 2026-10-05

### Added

- First public release of the IWR6843AOP 60 GHz mmWave radar module: 85.6 × 33.7 mm, six layers, antenna-on-package and on-board QSPI boot flash. In production.
- USB-C power and CP2105 dual UART, plus 5 V carrier operation with UART, SPI, control and synchronization signals.
- Ideal-diode input OR, four-rail LP87524J-Q1 PMIC and reset sequencing; BOOT/RESET buttons, Cortex-10 JTAG, debug-boot jumper and rail/control test pads.
- KiCad 10 project, project symbol/footprint/3D libraries, JLCPCB manufacturing package, hardware specification and BOM cost reference.
- Product renders, looping GIF and orbit video, pinout and dimension drawings, and reproducible drawing/render tools.
