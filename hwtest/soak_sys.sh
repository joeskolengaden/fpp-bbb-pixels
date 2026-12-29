#!/bin/bash
# soak_sys.sh [seconds] - is the board itself trustworthy? Runs the RAM check while compiling and running Python over and over,
# and counts every step that fails or crashes (an earlier image of this board segfaulted at random in python3 and g++).
T=${1:-900}
HERE=$(cd "$(dirname "$0")" && pwd)
gcc -O2 "$HERE/memcheck.c" -o /tmp/memcheck || exit 1
/tmp/memcheck "${MEM_MB:-160}" "$T" & MC=$!
cc=0; ccbad=0; py=0; pybad=0; end=$((SECONDS + T))
while [ $SECONDS -lt $end ]; do
    g++ -std=gnu++2a -O2 -c "$HERE/../test_prepdata.cpp" -I"$HERE/.." -o /tmp/soak.o >/tmp/soak_cc.log 2>&1 || { ccbad=$((ccbad + 1)); echo "compile failed: $(grep -m2 -E 'error|internal' /tmp/soak_cc.log)"; }
    cc=$((cc + 1))
    for i in 1 2 3 4 5; do
        python3 -c 'import json,re,hashlib,subprocess; d=json.dumps({str(i):[i]*20 for i in range(3000)}); assert len(json.loads(d))==3000; hashlib.sha256(d.encode()).hexdigest()' || { pybad=$((pybad + 1)); echo "python failed (status $?)"; }
        py=$((py + 1))
    done
done
wait $MC; mc=$?
echo "SYSTEM SOAK: $cc compiles ($ccbad failed), $py python runs ($pybad failed), memcheck exit $mc -> $([ $ccbad = 0 ] && [ $pybad = 0 ] && [ $mc = 0 ] && echo PASS || echo FAIL)"
