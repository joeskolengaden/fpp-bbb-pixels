#!/usr/bin/env python3
"""
live_new_features.py - on-device test of the 1.0.4 driver changes: config file -> fppd -> BBB48String -> PRU.

  1. 16-bit colour orders: the bytes in the PRU buffer must be brightness/gamma calculated at 16 bits (not the 8-bit value sent twice).
  2. Smart receiver guard: an inverted timing with a smart receiver configured must compile as Normal and log a warning;
     without a receiver the same timing must still be used.
The original pixel config is restored byte-for-byte at the end.

  python3 live_new_features.py [--fpp http://192.168.6.2]
"""
import argparse, json, os, re, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import measure_limits as m
from verify_presets import FPP

SCR = "/opt/fpp/src/pru/compileWS2811x.sh"
ARGS = "/tmp/newfeat_args.log"
MARK = "/tmp/fbp-test-running"     # tells scripts/preStart.sh to leave the compiler shim in place across fppd restarts
LOG = "/home/fpp/media/logs/fppd.log"
CFG = "/home/fpp/media/config/co-bbbStrings.json"
FILL = (200, 100, 50)
PIXELS = 4
# board-side, read-only: find the port column (byte i of string s is at i*stride + s) whose 16-bit values match, within 1 step
SCAN = r"""
import mmap, os, sys
want = [int(x) for x in sys.argv[1].split(",")]
fd = os.open("/dev/mem", os.O_RDONLY)
data = mmap.mmap(fd, 0x40000, mmap.MAP_SHARED, mmap.PROT_READ, offset=0x8f000000)[:]
for stride in range(1, 49):
    for off in range(stride):
        col = data[off::stride][:len(want) * 2]
        got = [col[i] * 256 + col[i + 1] for i in range(0, len(col) - 1, 2)]
        if len(got) == len(want) and all(abs(g - w) <= 1 for g, w in zip(got, want)):
            print("found %d %d %s" % (stride, off, ",".join(map(str, got))))
            raise SystemExit
print("none")
"""


def cfg_for(base, timing, order, brightness, gamma, receiver=0, extra=None):
    cfg, chans = m.build_cfg(base, timing, order, PIXELS, ports=1)
    co = cfg["channelOutputs"][0]
    for k in ("customT0", "customT1", "customPeriod", "customInvert", "chipCurrent", "tm1914Mode"):
        co.pop(k, None)
    co.update(extra or {})
    for o in co["outputs"]:
        o.pop("differentialType", None)
        for v in o["virtualStrings"]:
            v["brightness"] = brightness
            v["gamma"] = gamma
    if receiver:
        co["outputs"][0]["differentialType"] = receiver
    return cfg, chans


def apply(fpp, cfg):
    m.ssh(": > %s" % ARGS)
    n0 = int(m.ssh("wc -l < %s" % LOG).split()[-1])
    fpp.testmode(False); fpp.put_config(cfg); fpp.restart(); fpp.stop_playlist()
    time.sleep(2)
    return n0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fpp", default="http://192.168.6.2")
    a = ap.parse_args()
    fpp = FPP(a.fpp)
    base, bk = fpp.backup_config(os.path.join(HERE, "results", "config-backups"))
    m.ssh("cp -p %s /tmp/co-bbbStrings.newfeat" % CFG)
    m.ssh("sudo sh -c '[ -e %s.orig ] || cp %s %s.orig; cp %s.orig %s; sed -i \"2a echo ARGS \\$@ >> %s\" %s; : > %s; chmod 666 %s'"
          % (SCR, SCR, SCR, SCR, SCR, ARGS, SCR, ARGS, ARGS))
    m.ssh("touch %s" % MARK)
    with open("/tmp/fbp_scan16.py", "w") as f:
        f.write(SCAN)
    bad = 0
    try:
        for brightness, gamma in ((100, "1.0"), (30, "2.2"), (100, "2.2")):
            cfg, chans = cfg_for(base, 0, "RGB16", brightness, gamma)
            apply(fpp, cfg)
            fpp.req("/api/testmode", "POST", json.dumps({"enabled": 1, "mode": "RGBFill", "cycleMS": 1000, "channelSet": "1-%d" % chans,
                    "channelSetType": "channelRange", "color1": FILL[0], "color2": FILL[1], "color3": FILL[2]}))
            time.sleep(3)
            want = [min(65535, int(brightness * 655.35 * (v / 255.0) ** float(gamma) + 0.5)) for v in FILL] * 2
            out = m.ssh("sudo python3 /tmp/fbp_scan16.py %s" % ",".join(map(str, want))).strip()
            ok = out.startswith("found")
            twice = [int(int(brightness * 2.55 * (v / 255.0) ** float(gamma) + 0.5)) * 257 for v in FILL]
            bad += not ok
            print("%-4s 16-bit at %3d%% gamma %s: want %s (8-bit sent twice would be %s) -> %s" % (
                "PASS" if ok else "FAIL", brightness, gamma, want[:3], twice, out), flush=True)
        fpp.testmode(False)

        inv = {"customT0": 350, "customT1": 700, "customPeriod": 1250, "customInvert": 1}
        for label, timing, order, receiver, extra, inverted_used in (
                ("TM1814, no receiver", 6, "WRGB", 0, None, True),
                ("TM1814 + smart receiver", 6, "WRGB", 1, None, False),
                ("TM1829 + smart receiver", 7, "RGB", 1, None, False),
                ("TM1914 + smart receiver", 9, "RGB", 1, None, False),
                ("Custom inverted + smart receiver", 11, "RGB", 1, inv, False),
                ("TM1814 after removing receiver", 6, "WRGB", 0, None, True)):
            cfg, _ = cfg_for(base, timing, order, 100, "1.0", receiver, extra)
            n0 = apply(fpp, cfg)
            flags = m.ssh("cat %s" % ARGS)
            log = m.ssh("tail -n +%d %s" % (n0 + 1, LOG))
            warned = "cannot be used with smart receivers" in log
            flagged = bool(re.search(r"-DPIXELTYPE_(TM1814|TM1829|TM1914|CUSTOM)", flags))
            st = json.loads(fpp.req("/api/fppd/status"))
            shown = any("smart receivers" in str(w) for w in st.get("warnings", []))
            alive = st.get("fppd") == "running" and not re.search(r"Unable to start PRU|segfault|terminate called", log)
            ok = alive and flagged == inverted_used and warned == (not inverted_used) and shown == (not inverted_used)
            bad += not ok
            print("%-4s %-34s inverted build=%-5s log warning=%-5s on status page=%-5s fppd ok=%s" % (
                "PASS" if ok else "FAIL", label, flagged, warned, shown, bool(alive)), flush=True)
    finally:
        try:
            fpp.testmode(False)
            m.ssh("sudo cp %s.orig %s; rm -f %s %s /tmp/fbp_scan16.py" % (SCR, SCR, ARGS, MARK))
            m.ssh("cp -p /tmp/co-bbbStrings.newfeat %s" % CFG)
            fpp.restart()
        except Exception as e:
            print("!! restore failed:", e)
        print("restored, sha256 %s" % m.ssh("sha256sum %s" % CFG).split()[0][:16])
    print("LIVE NEW FEATURES TEST", "PASSED" if not bad else "FAILED (%d)" % bad)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
