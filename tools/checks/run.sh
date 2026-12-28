#!/usr/bin/env bash
# Use the KiCad 10 Python environment with the stock symbol and footprint libraries.
set -euo pipefail
repo=$(cd "$(dirname "$0")/../.." && pwd)
tools="$repo/tools/checks"
board="$repo/IWR-AOP-MODULE"
cam="$repo/manufacturing/jlcpcb/IWR-AOP-MODULE-Gerbers.zip"
mkdir -p "$repo/build"
out=$(mktemp -d "$repo/build/checks-XXXXXXXX")
echo "Results in $out"
cd "$out"
export OPENBLAS_NUM_THREADS=1
unset PYTHONOPTIMIZE
kicad-cli sch erc --severity-all --exit-code-violations -o erc.rpt "$board.kicad_sch"
kicad-cli pcb drc --severity-all --schematic-parity --all-track-errors --refill-zones \
  --exit-code-violations -o drc.rpt "$board.kicad_pcb"
kicad-cli sch export netlist --format kicadxml -o netlist.xml "$board.kicad_sch"
python3 "$tools/check_cam.py" "$cam"
python3 "$tools/check_mask.py" "$cam"
python3 "$tools/solve.py" "$board.kicad_pcb"
python3 "$tools/ground.py" "$board.kicad_pcb"
python3 "$tools/pulse.py"
python3 "$tools/bulk.py"
