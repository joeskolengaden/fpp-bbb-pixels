#!/usr/bin/env python3
"""
fuzz_config.py - can a bad setting crash fppd?  Runs ON the board (as root).

Writes hostile variants of the pixel-string config (co-bbbStrings.json) and the SPI config (co-other.json) one at a time, restarts fppd,
drives test data through it and checks that the same fppd process is still alive and answering. A config may be refused or produce no
output; it must never crash, hang or restart-loop fppd. glibc heap checking is on for the run, so silent heap damage aborts too.

  sudo python3 fuzz_config.py --out results/fuzz.jsonl [--only NAME_SUBSTRING] [--random 60] [--gdb]
--gdb repeats every failing case under gdb and stores the backtrace. Settings are restored by measure_limits.board_state().
"""
import argparse, copy, json, os, random, subprocess, sys, threading, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import measure_limits as m
from verify_presets import FPP
import perf_spi as ps

CFG = "/home/fpp/media/config/co-bbbStrings.json"
OTHER = "/home/fpp/media/config/co-other.json"
LOG = "/home/fpp/media/logs/fppd.log"
BAD = [-1, 0, 100000, 2147483647, 4294967296, 3.5, None, "abc", "A" * 3000, [], {}]
TOP = ["pixelTiming", "customT0", "customT1", "customPeriod", "customInvert", "chipCurrent", "tm1914Mode", "targetFps", "enabled", "outputCount",
       "type", "subType", "startChannel", "channelCount", "pinoutVersion", "serialInUse"]
VS = ["startChannel", "pixelCount", "groupCount", "reverse", "colorOrder", "nullNodes", "endNulls", "zigZag", "brightness", "gamma"]
SPI_PORT = ["protocol", "spiSpeed", "device", "portNumber"]


def sh(cmd, timeout=120):
    return subprocess.run(["bash", "-c", cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, timeout=timeout).stdout.strip()


def first_used(cfg):
    """the first output that has pixels: mutations go into its first string"""
    for o in cfg["channelOutputs"][0]["outputs"]:
        if o.get("virtualStrings") and o["virtualStrings"][0].get("pixelCount", 0):
            return o
    return cfg["channelOutputs"][0]["outputs"][0]


def pixel_cases(base):
    def make(fn):
        c = copy.deepcopy(base); fn(c); return json.dumps(c)
    co = lambda c: c["channelOutputs"][0]
    for k in TOP:
        for i, v in enumerate(BAD):
            yield "top.%s=%d" % (k, i), make(lambda c: co(c).__setitem__(k, v))
    for k in VS:
        for i, v in enumerate(BAD):
            yield "string.%s=%d" % (k, i), make(lambda c: first_used(c)["virtualStrings"][0].__setitem__(k, v))
    for order in ("RGB16", "RGBW16", "RGBWC16", "RGBWC", "WRGB"):
        for i, v in enumerate([1, 100000, 2147483647]):
            yield "order.%s.pixels=%d" % (order, i), make(lambda c: first_used(c)["virtualStrings"][0].update(colorOrder=order, pixelCount=v))
    for text in ("nan", "inf", "-inf", "1e400", "", "100"):
        for k in ("gamma", "pixelCount", "brightness"):
            yield "string.%s=\"%s\"" % (k, text), make(lambda c: first_used(c)["virtualStrings"][0].__setitem__(k, text))
    for order in ("W16", "16", "RG16", "XXXXXX16", "AAAAAAAA", "RGBWCXY"):
        yield "order.%s" % order, make(lambda c: first_used(c)["virtualStrings"][0].__setitem__("colorOrder", order))
    for n in (5, 100000):
        yield "differentialType=%d" % n, make(lambda c: first_used(c).__setitem__("differentialType", n))
    shapes = {
        "outputs-empty": lambda c: co(c).__setitem__("outputs", []),
        "outputs-100": lambda c: co(c).__setitem__("outputs", [dict(copy.deepcopy(first_used(c)), portNumber=i) for i in range(100)]),
        "outputs-not-a-list": lambda c: co(c).__setitem__("outputs", "abc"),
        "strings-missing": lambda c: first_used(c).pop("virtualStrings"),
        "strings-500": lambda c: first_used(c).__setitem__("virtualStrings", first_used(c)["virtualStrings"] * 500),
        "string-is-number": lambda c: first_used(c).__setitem__("virtualStrings", [5]),
        "port=-1": lambda c: first_used(c).__setitem__("portNumber", -1),
        "port=48": lambda c: first_used(c).__setitem__("portNumber", 48),
        "port=1000": lambda c: first_used(c).__setitem__("portNumber", 1000),
        "port-duplicate": lambda c: [o.__setitem__("portNumber", 0) for o in co(c)["outputs"]],
        "no-channel-outputs": lambda c: c.__setitem__("channelOutputs", []),
        "type-unknown": lambda c: co(c).__setitem__("type", "NoSuchOutput"),
        "subtype-unknown": lambda c: co(c).__setitem__("subType", "NoSuchCape"),
        "all-48-huge": lambda c: co(c).__setitem__("outputs", [dict(copy.deepcopy(first_used(c)), portNumber=i, virtualStrings=[dict(first_used(c)["virtualStrings"][0], pixelCount=100000)]) for i in range(48)]),
    }
    for t in range(1, 28):      # every Pixel Timing number past the end of the menu, and some inside it with a zero-length string
        yield "timing=%d.empty-string" % t, make(lambda c: (co(c).__setitem__("pixelTiming", t), first_used(c)["virtualStrings"][0].__setitem__("pixelCount", 0)))
    for name, fn in shapes.items():
        yield name, make(fn)
    good = json.dumps(base)
    yield "file.truncated", good[:len(good) // 2]
    yield "file.empty", ""
    yield "file.not-json", "<<<>>>"
    yield "file.null", "null"


def random_cases(base, n, seed=1):
    r = random.Random(seed)
    for i in range(n):
        c = copy.deepcopy(base); co = c["channelOutputs"][0]
        for _ in range(r.randint(2, 6)):
            if r.random() < 0.35:
                co[r.choice(TOP[:-1])] = r.choice(BAD + list(range(0, 20)))
            else:
                o = r.choice(co["outputs"])
                if not o.get("virtualStrings"):
                    o["virtualStrings"] = copy.deepcopy(first_used(c)["virtualStrings"][:1])
                o["virtualStrings"][0][r.choice(VS)] = r.choice(BAD + [1, 2, 50, 1600, "RGB16", "RGBWC16", "WRGB"])
        yield "random.%d" % i, json.dumps(c)


def spi_cases():
    good = ps.spi_cfg("apa102", "BGR", 8000000, 1)
    good["channelOutputs"][0]["outputs"][0]["virtualStrings"][0]["pixelCount"] = 100
    def make(fn):
        c = copy.deepcopy(good); fn(c); return json.dumps(c)
    out = lambda c: c["channelOutputs"][0]["outputs"][0]
    for k in SPI_PORT:
        for i, v in enumerate(BAD):
            yield "spi.%s=%d" % (k, i), make(lambda c: out(c).__setitem__(k, v))
    for k in VS:
        for i, v in enumerate(BAD):
            yield "spi.string.%s=%d" % (k, i), make(lambda c: out(c)["virtualStrings"][0].__setitem__(k, v))
    shapes = {"spi.outputs-empty": lambda c: c["channelOutputs"][0].__setitem__("outputs", []),
              "spi.outputs-50": lambda c: c["channelOutputs"][0].__setitem__("outputs", [copy.deepcopy(out(c)) for _ in range(50)]),
              "spi.outputs-not-a-list": lambda c: c["channelOutputs"][0].__setitem__("outputs", 7),
              "spi.startChannel=huge": lambda c: c["channelOutputs"][0].__setitem__("startChannel", 2147483647),
              "spi.channelCount=-1": lambda c: c["channelOutputs"][0].__setitem__("channelCount", -1),
              "spi.strings-missing": lambda c: out(c).pop("virtualStrings")}
    for name, fn in shapes.items():
        yield name, make(fn)


def entry_cases(base):
    """one broken entry ahead of the good pixel output: fppd must skip it and still load the good one"""
    good = base["channelOutputs"][0]
    broken = {"enabled-text": {"type": "BBB48String", "enabled": "abc"}, "type-list": {"type": [], "enabled": 1},
              "startChannel-object": {"type": "BBBSerial", "enabled": 1, "startChannel": {}},
              "channelCount-text": {"type": "BBBSerial", "enabled": 1, "startChannel": 1, "channelCount": "x"},
              "subType-object": {"type": "LEDPanelMatrix", "enabled": 1, "startChannel": 1, "channelCount": 3, "subType": {}},
              "number": 5, "text": "x", "list": [1], "null": None, "empty": {}}
    # names that FPP's drivers copy into fixed-size buffers
    broken.update({"device-long": {"type": "BBBSerial", "enabled": 1, "startChannel": 1, "channelCount": 10, "device": "A" * 3000, "pinoutVersion": "1.x", "outputs": []},
                   "subType-long": {"type": "BBB48String", "enabled": 1, "startChannel": 1, "channelCount": -1, "subType": "A" * 3000, "outputs": []},
                   "type-long": {"type": "A" * 3000, "enabled": 1},
                   "interface-long": {"type": "ColorLight-5a-75", "enabled": 1, "startChannel": 1, "channelCount": 10, "interface": "A" * 300, "layout": "1x1"},
                   "matrix-subType-long": {"type": "LEDPanelMatrix", "enabled": 1, "startChannel": 1, "channelCount": 3, "subType": "A" * 3000}})
    for name, entry in broken.items():
        yield "keeps-good.%s" % name, json.dumps(dict(base, channelOutputs=[entry, good]))
    for name, text in (("list", "[]"), ("text", '"x"'), ("number", "5"), ("outputs-number", '{"channelOutputs": 5}'),
                       ("outputs-text", '{"channelOutputs": "x"}'), ("outputs-object", '{"channelOutputs": {"a": 1}}')):
        yield "root.%s" % name, text


def unit():
    o = dict(l.split("=", 1) for l in sh("systemctl show fppd -p MainPID -p NRestarts -p ActiveState").splitlines() if "=" in l)
    return o.get("MainPID"), o.get("NRestarts"), o.get("ActiveState")


def answering(fpp, secs):
    end = time.time() + secs
    while time.time() < end:
        try:
            if json.loads(fpp.req("/api/fppd/status", timeout=5)).get("fppd") == "running":
                return True
        except Exception:
            pass
        time.sleep(1)
    return False


def write(path, text):
    with open(path, "w") as f:
        f.write(text)
    sh("chown fpp:fpp " + path)


def drive(fpp, secs=2.0):
    try:
        fpp.testmode(True, 48960); time.sleep(secs); fpp.testmode(False)
    except Exception:
        pass


def run_case(fpp, path, text, need=""):
    sh("systemctl stop fppd")       # a crash-looping fppd from the previous case must not write into this case's log
    write(path, text)
    n0 = os.path.getsize(LOG)
    sh("systemctl reset-failed fppd; systemctl start fppd")
    pid, nre, _ = unit()
    up = answering(fpp, 40)
    if up:
        drive(fpp)
    pid2, nre2, state = unit()
    alive = answering(fpp, 15)
    with open(LOG, "rb") as f:
        f.seek(n0 if os.path.getsize(LOG) >= n0 else 0); new = f.read().decode("utf-8", "replace")
    bad = [l[-200:] for l in new.splitlines() if any(w in l for w in ("Unable to start PRU", "terminate called", "double free", "corrupted", "malloc():", "free():", "Crash", "SEGV"))]
    if pid2 != pid or nre2 != nre or state != "active" or pid == "0":
        verdict = "CRASH"
    elif not up or not alive:
        verdict = "HANG"
    elif bad:
        verdict = "LOGGED-FAULT"
    elif need and need not in new:
        verdict = "GOOD-OUTPUT-LOST"
    else:
        verdict = "ok"
    return verdict, bad[:3]


def backtrace(fpp, path, text):
    """run the same config under gdb and return the frames of whatever kills it"""
    write(path, text)
    sh("systemctl stop fppd")
    cmds = "/tmp/fuzz.gdb"
    with open(cmds, "w") as f:
        f.write("set pagination off\nset print thread-events off\nrun\nbt 25\nkill\nquit\n")
    p = subprocess.Popen("cd /home/fpp/media && MALLOC_CHECK_=3 timeout -s INT 90 gdb -batch -x %s --args /opt/fpp/src/fppd -f" % cmds,
                         shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    threading.Thread(target=lambda: (answering(fpp, 45) and drive(fpp, 3), sh("sleep 3; pkill -INT -x fppd; true")), daemon=True).start()
    out = p.communicate()[0]
    keep = [l[:220] for l in out.splitlines() if l.startswith("#") or "received signal" in l]
    sh("pkill -9 -x fppd; systemctl reset-failed fppd; systemctl start fppd; true")
    answering(fpp, 40)
    return keep[:30]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fpp", default="http://localhost")
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", default="")
    ap.add_argument("--random", type=int, default=60)
    ap.add_argument("--gdb", action="store_true")
    a = ap.parse_args()
    fpp = FPP(a.fpp)
    base = fpp.get_config()
    bad = []
    total = 0
    with m.board_state(fpp):
        sh("systemctl set-environment MALLOC_CHECK_=3")
        try:
            cases = [(n, CFG, t) for n, t in pixel_cases(base)] + [(n, CFG, t) for n, t in random_cases(base, a.random)]
            cases += [(n, CFG, t) for n, t in entry_cases(base)]
            cases += [(n, OTHER, t) for n, t in spi_cases()]
            cases = [c for c in cases if a.only in c[0]]
            print("%d cases" % len(cases), flush=True)
            off = copy.deepcopy(base); off["channelOutputs"][0]["enabled"] = 0
            end = max(v["startChannel"] + v["pixelCount"] * len(v["colorOrder"])
                      for o in base["channelOutputs"][0]["outputs"] for v in o.get("virtualStrings", []) if v.get("pixelCount"))
            last = None
            for name, path, text in cases:
                if path != last:        # SPI cases run with the pixel strings off, so a fault is pinned on the SPI output
                    write(CFG, json.dumps(off if path == OTHER else base))
                    last = path
                need = "Determined range needed 0 - %d" % (end - 1) if name.startswith("keeps-good.") else ""
                verdict, lines = run_case(fpp, path, text, need)
                total += 1
                rec = {"case": name, "file": os.path.basename(path), "verdict": verdict, "log": lines}
                if verdict != "ok":
                    bad.append((name, path, text))
                    rec["config"] = text[:4000]
                    print("%-40s %s %s" % (name, verdict, lines[:1]), flush=True)
                with open(a.out, "a") as f:
                    f.write(json.dumps(rec) + "\n")
                if total % 25 == 0:
                    print("  ... %d run, %d faults" % (total, len(bad)), flush=True)
            if a.gdb:
                for name, path, text in bad[:12]:
                    bt = backtrace(fpp, path, text)
                    print("== backtrace %s\n%s" % (name, "\n".join(bt)), flush=True)
                    with open(a.out, "a") as f:
                        f.write(json.dumps({"case": name, "backtrace": bt}) + "\n")
        finally:
            sh("systemctl unset-environment MALLOC_CHECK_; systemctl reset-failed fppd; true")
    print("FUZZ: %d cases, %d faults" % (total, len(bad)))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
