# Revision 1.1 engineering checks

This is an unbuilt proposal based on [Rev 1.0](https://github.com/l3wi/IWR-AOP-MODULE/tree/3f1320a41ed3c4f1ecab95f34f904d517462044c). It retains the board outline, connectors and antenna keep-outs. The proposed bring-up limits are 4.75–5.10 V at either input, one regulated 5 V source capable of 3 A and a 500 ns frame trigger. The source capacity includes charging current. Do not run this board on an arbitrary USB host.

## Reproduce the main checks

Use KiCad 10.0.9 with matching stock libraries and Python bindings. The checks were run on Linux with Python 3.12, NumPy 2.5.5, SciPy 1.18.1, Shapely 2.2.0, triangle 20250106, Matplotlib 3.11.2 and ngspice 42. From the repository root, with the corresponding Python and executables on PATH, run the following.

```sh
# Rebuild the committed manufacturing outputs after PCB changes.
python3 manufacturing/build_package.py
# Write diagnostics to a fresh directory under build/.
bash tools/checks/run.sh
```

The builder checks saved fill areas and rejects ERC or DRC findings, missing parts and ambiguous C630 polarity. The checks read the saved board copper and the packaged X2/Excellon files. The plot parser supports this project's KiCad format only. Run the [firmware check](../firmware/README.md) separately in a TI SDK environment.

## Copper and load steps

The initial In3.Cu RF feed used about 25 mm of 0.6 mm wide copper downstream of the feedback junction. The revision adds positive-rail pours on In3.Cu with parallel sections on F.Cu and In2.Cu, a second feed via at FB600 and an independent In3.Cu feedback trace to the J17 region. In1.Cu and In4.Cu remain ground planes. Buck3 retains the post-bead feedback connection at R602. The wider 1.8 V distribution improves the long path to the far-side ball group.

| Rail | U300 load | Rev 1.0 minimum | Rev 1.1 minimum | Rev 1.1 at −2% with return drop | Lower limit |
|---|---:|---:|---:|---:|---:|
| 1V0_R | 2.50 A | 0.8998 V | 0.9968 V | 0.9728 V | 0.95 V |
| 1V2_R | 1.00 A | 1.1836 V | 1.1834 V | 1.1554 V | 1.14 V |
| 1V8_R | 0.85 A | 1.7475 V | 1.7867 V | 1.7467 V | 1.71 V |
| 3V3_R | 0.05 A | 3.2975 V | 3.2975 V | 3.2275 V | 3.13 V |

- DC uses triangular sheet elements at 20 °C, 35/17.5 µm outer/inner copper, 20 µm assumed barrel plating and equal loading of the same-rail U300 balls. Supply minima assume ideal feedback at each U600 sense pin and ideal ground. U300-only loading omits auxiliary consumption. Three mesh sizes are compared. The last two RF minima differ by 0.04 mV.
- The return sensitivity injects 4.4 A equally into 75 U300 ground balls and sinks 1.05 A at PGND_B01 and 3.35 A at PGND_B23. Referenced to the average of the three AGND pads, maximum ground rise is 3.98 mV. The table subtracts this maximum from every rail. This is a static approximation of the return path.
- Physical drop from FB600.2 to the worst 1 V ball falls from 46.55 to 9.51 mΩ equivalent resistance. Residual drop referenced to FB_B2 falls from 40.09 to 1.28 mΩ. With nominal feedback at 2.5 A the model predicts 1.018 V at TP605 and 0.997 V at C317. Probe both against nearby ground.
- For a common pulse comparison, both revisions hold FB600.2 at 1.000 V without feedback correction. The reduced three-section RC model uses the extracted differences at TP605, C624 and H16. Sweep 0.1 A to 1/1.5/2/2.5 A, 1 µs edges, 0.25/1/5/40 µs plateaus, full and half capacitance, and 5/2.5 ns maximum steps. Rev 1.0 drops below 0.95 V in 23 of 32 cases. Rev 1.1 passes all 32, minimum 0.9762 V. A fixed source, resistor network and ideal ground cannot establish PMIC stability, inductive droop, ripple or high-temperature operation.

The 2.5 A case is the simultaneous three-transmitter condition in [SWRS237C](https://www.ti.com/lit/ds/symlink/iwr6843aop.pdf), Table 7-3, note 2. Check the actual chirp sequence, DC accuracy, loop stability and Table 7-2 noise at the load. Trigger on TP603 as well as the frame signal. Inspect the temperature rise in the narrow BGA escapes.

## Input and logic

C630 is a [Vishay T55D337M010C0009](https://www.vishay.com/docs/40174/t55.pdf), 330 µF, 10 V. Its positive bar faces left on the top view. It brings SYS_5V to a nominal 418.1 µF downstream of the [LM66200](https://www.ti.com/lit/ds/symlink/lm66200.pdf). Do not reverse it. Confirm surge capability and mechanical clearance with the assembler.

- The startup sweep includes 1.2, 1.7 and 2.2 ms linear ramps and up to 0.35 A overlapping load. Worst modeled in-range current is 2.445 A at U117 and 2.464 A at USB, leaving only 55 mA to the U117 rating. A faster actual ramp, different lot or extra load can exceed it. Measure inrush before unattended cycling.
- The [LP87524J](https://www.ti.com/lit/ds/symlink/lp87524j-q1.pdf) can return energy during controlled discharge. With 5.10 V initial voltage, reduced input capacitance, +10% output capacitance, +2% output voltage and full energy return to 0.6 V, the maximum modeled SYS_5V is 5.409 V. At 5.25 V initial it can reach 5.550 V. Keep the specified input margin. Capture TP604 during light-load disable, restart and unplug.
- U201 is a [TXU0101](https://www.ti.com/lit/ds/symlink/txu0101.pdf). Its output feeds the 100 Ω R208 in the radar voltage domain. With 3V3_R held at zero, 2.5 µA leakage through R416 gives at most 25.25 mV in an external-only model. Check V16 through the ramp and check CP2105 receiver bias on U16 and E2. The two control sources must still be mutually exclusive.
- R417 now measures 100 Ω nominal. A 0.40 V open-drain reset low with 3.45 V at R603 and opposing 1% tolerances gives 0.431 V at U11. Check the actual pull-ups. A 30 ns trigger can leave only 16.7 ns above 2.25 V at U12 with 60 Ω drive and 200 pF. A 500 ns pulse gives at least 489 ns in the six modeled RC cases. Confirm timing on hardware.

## Fabrication and assembly

KiCad project ERC, DRC, unconnected and parity counts are zero. A diagnostic pass enabling normally ignored checks flags the board-only TH300 thermal pad without a courtyard and generic connector footprint filter mismatches at J301, J400 and J401. TH300.1 is GND on both faces and intentionally absent from the schematic. Verify connector orientation in the assembly preview, particularly the J200 pad-field origin and J401 pin numbering.

The 16 manufacturing files match fresh exports after refilling, ignoring generation times. The 38 U600 paste openings retain Rev 1.0 geometry. Six windows use footprint polygons so they do not appear as separate no-net electrical lands. C605 has no paste. The minimum plotted drill-to-other-track gap is 0.205 mm, U300 mask opening to other-net track 0.0925 mm and rear mask web 0.121 mm. The 55 U300 via-in-pad lands are centered. Require filled and copper-capped vias, a compatible mask process and board-house review. At 14.9 mm body width a centered part has 0.25 mm E-plane gaps, leaving less than 0.05 mm outward error to the strict 0.30 mm boundary. Measure both edges on the first assembly.

This review does not qualify RF, EMI, thermal performance, connector fit or production yield. See the [bring-up procedure](STG-HW-SPEC-004_IWR-AOP-MODULE.md#9-bring-up-checks).
