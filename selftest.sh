#!/bin/bash
# [fpp-bbb-pixels] Post-install self-test. Run on the device: sudo bash selftest.sh
# 1) PixelString channel maps (all chip modes) vs live libfpp   [config-independent]
# 2) PRU asm: structural check + full clpru compile of presets 0-10 and the Custom block (normal, long-wait and inverted variants) (if a
#    BBB48String output is configured, i.e. /tmp/*.hp exist)
# 3) SPIPixels plugin factory symbol
# 4) prefetching prepData is byte-identical to the stock loop (+ speed on this CPU)
HERE="$(cd "$(dirname "$0")" && pwd)"; SRC=/opt/fpp/src; RC=0; SKIP=0

# build <output> <g++ arguments...>. This board's compiler crashes at random: that is retried, then reported as SKIPPED.
# Any other build error is a FAILURE: a test that did not run must never look like a pass.
CRASHED="internal compiler error|Segmentation fault|Killed|Bus error"
build(){ local out="$1" t log="$1.log"; shift
  for t in 1 2 3; do env CCACHE_DISABLE=1 g++ "$@" -o "$out" 2>"$log" && return 0
    grep -qE "$CRASHED" "$log" || break; done
  if grep -qE "$CRASHED" "$log"; then echo "  SKIPPED: the compiler crashed 3 times (a fault of the board, not of this code): run the self-test again"; SKIP=$((SKIP+1))
  else echo "  FAIL: the test did not build: $(grep -m1 error "$log")"; RC=1; fi
  return 1; }

echo "== 1. PixelString channel maps =="
JS=$(pkg-config --cflags jsoncpp 2>/dev/null || echo -I/usr/include/jsoncpp)
if build /tmp/fbp_maps -O0 -std=gnu++14 -I"$SRC" $JS "$HERE/test_maps.cpp" \
      -L"$SRC" -lfpp -ljsoncpp -Wl,--allow-shlib-undefined -Wl,-rpath,"$SRC"; then
  MAG=$(/sbin/ldconfig -p | grep -o "/usr/lib/libGraphicsMagick++[^ ]*" | head -1)
  CURL=$(ls /usr/lib/*/libcurl.so* 2>/dev/null | head -1)
  LD_LIBRARY_PATH="$SRC" LD_PRELOAD="$MAG $CURL" /tmp/fbp_maps || RC=1
  rm -f /tmp/fbp_maps
fi

echo "== 2. PRU asm =="
A=$SRC/pru/FalconWS281x.asm
for p in APA104 WS2811_400 UCS1903_400 TM1803 TM1814 TM1829 WS2805 TM1914 CUSTOM; do grep -q "PIXELTYPE_$p" "$A" && echo "  preset $p present" || { echo "  MISSING preset $p"; RC=1; }; done
grep -q "GPIO_SETDATAOUT (0x190" "$A" && echo "  inverted-waveform GPIO swap present" || { echo "  MISSING inverted-waveform GPIO swap"; RC=1; }
# fppd writes its PRU headers to /tmp. A test started by the web server has a private /tmp, so fall back to the one fppd itself sees.
HP=/tmp
[ -f "$HP/PinConfiguration.hp" ] || HP=/proc/$(pgrep -n fppd || echo 0)/root/tmp
if [ -f "$HP/PinConfiguration.hp" ] && [ -f "$HP/OutputLengths.hp" ]; then
  OUT=$(grep -c "_gpio" "$HP/PinConfiguration.hp"); FC=$(grep -oE "CHECK_[0-9A-Za-z_]+" "$HP/OutputLengths.hp" | head -1); FC=${FC:-NO_PIXELS_CHECK}
  BASE="-DRUNNING_ON_PRU1 -DOUTPUTS=$OUT -DDDRONLY -DFIRST_CHECK=$FC -DDATA_LEN=4500"
  D=$(mktemp -d); cd "$D"
  for f in Normal: Slow:-DPIXELTYPE_SLOW APA104:-DPIXELTYPE_APA104 WS2811:-DPIXELTYPE_WS2811_400 UCS1903:-DPIXELTYPE_UCS1903_400 TM1803:-DPIXELTYPE_TM1803 TM1814:-DPIXELTYPE_TM1814 TM1829:-DPIXELTYPE_TM1829 WS2805:-DPIXELTYPE_WS2805 TM1914:-DPIXELTYPE_TM1914 CUSTOM:-DPIXELTYPE_CUSTOM,-DCUSTOM_T0=300,-DCUSTOM_T1=650,-DCUSTOM_LOW=1140 CUSTOMSLOW:-DPIXELTYPE_CUSTOM,-DCUSTOM_T0=450,-DCUSTOM_T1=1950,-DCUSTOM_LOW=2390,-DSLOW_WAITNS CUSTOMINV:-DPIXELTYPE_CUSTOM,-DCUSTOM_T0=300,-DCUSTOM_T1=650,-DCUSTOM_LOW=1140,-DCUSTOM_INVERT; do
    n=${f%%:*}; fl=${f#*:}; rm -f pp.asm pp.obj pp.out
    cpp -P -I"$HP" -I"$SRC/pru" ${fl//,/ } $BASE "$A" > pp.asm 2>/dev/null
    if clpru -v3 pp.asm >/dev/null 2>&1 && [ -f pp.obj ] && clpru -v3 -z --entry_point main "$SRC/pru/AM335x_PRU.cmd" -o pp.out pp.obj >/dev/null 2>&1 && [ -f pp.out ]; then echo "  compile $n: PASS"; else echo "  compile $n: FAIL"; RC=1; fi
  done; cd /; rm -rf "$D"
else echo "  (configure a BBB48String output to enable the full compile test of every preset)"; fi

echo "== 3. SPIPixels plugin =="
SO=$SRC/libfpp-co-SPIPixels.so; [ -f "$SO" ] || SO=/usr/local/lib/libfpp-co-SPIPixels.so
if [ -f "$SO" ]; then nm -D "$SO" 2>/dev/null | grep -qE "createOutputSPIPixels|createPlugin" && echo "  factory symbol OK" || { echo "  MISSING factory symbol"; RC=1; }
else echo "  (SPIPixels not installed)"; fi

echo "== 4. prepData (prefetching gather) =="
if build /tmp/fbp_prep -O2 -std=gnu++14 -I"$HERE" "$HERE/test_prepdata.cpp"; then
  /tmp/fbp_prep > /tmp/fbp_prep.out 2>&1 || RC=1   # not piped: a pipe would report sed's status, not the test's
  sed 's/^/  /' /tmp/fbp_prep.out; rm -f /tmp/fbp_prep /tmp/fbp_prep.out
fi

echo "== 5. config sanitizer (bad values must not reach the driver) =="
CFGJ=/home/fpp/media/config/co-bbbStrings.json
if build /tmp/fbp_san -O0 -std=gnu++14 -iquote "$HERE" $JS "$HERE/test_sanitize.cpp" -ljsoncpp; then
  /tmp/fbp_san $([ -f "$CFGJ" ] && echo "$CFGJ") > /tmp/fbp_san.out 2>&1 || RC=1
  sed 's/^/  /' /tmp/fbp_san.out; rm -f /tmp/fbp_san /tmp/fbp_san.out
fi

echo "== self-test $([ $RC = 0 ] && echo PASSED || echo FAILED)$([ $SKIP = 0 ] || echo ", $SKIP test(s) SKIPPED") =="; exit $RC
