#!/usr/bin/env python3
# [fpp-bbb-pixels] Smart receiver guard: patch a copy of stock FPP 5.4.1's BBB48String.cpp, take the guard and its helpers
# out of the patched file (so the shipped code is what runs), compile them with jsoncpp and check which timings get refused.
#   FPP_SRC=/path/to/stock/fpp-5.4.1 python3 tests/test_receiver_guard.py
# Exit 0 = pass, 1 = fail, 77 = cannot run here (no FPP source, compiler or jsoncpp).
import os, shutil, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def skip(why):
    print("skip: " + why)
    sys.exit(77)


def block(src, start):
    """the brace-balanced block that starts at the line containing `start`"""
    a = src.rfind("\n", 0, src.index(start)) + 1
    i = src.index("{", a)
    depth = 0
    for j in range(i, len(src)):
        depth += {"{": 1, "}": -1}.get(src[j], 0)
        if depth == 0:
            return src[a:j + 1]
    raise ValueError("unbalanced: " + start)


def jsoncpp_flags():
    if shutil.which("pkg-config"):
        r = subprocess.run(["pkg-config", "--cflags", "--libs", "jsoncpp"], capture_output=True, text=True)
        if r.returncode == 0:
            return r.stdout.split()
    for p in ("/opt/homebrew/opt/jsoncpp", "/usr/local/opt/jsoncpp"):
        if os.path.exists(p + "/include/json/json.h"):
            return ["-I" + p + "/include", "-L" + p + "/lib", "-ljsoncpp", "-Wl,-rpath," + p + "/lib"]
    if os.path.exists("/usr/include/jsoncpp/json/json.h"):
        return ["-I/usr/include/jsoncpp", "-ljsoncpp"]
    return None


fpp = os.environ.get("FPP_SRC", "")
cpp = os.path.join(fpp, "src/channeloutput/BBB48String.cpp")
if not fpp or not os.path.isfile(cpp):
    skip("FPP_SRC is not a stock FPP 5.4.1 checkout")
flags, cxx = jsoncpp_flags(), shutil.which("c++") or shutil.which("g++")
if flags is None or not cxx:
    skip("no C++ compiler or jsoncpp")

with tempfile.TemporaryDirectory() as tmp:
    work = os.path.join(tmp, "BBB48String.cpp")
    shutil.copy(cpp, work)
    r = subprocess.run([sys.executable, os.path.join(ROOT, "patch_bbb48string.py"), work], capture_output=True, text=True)
    if r.returncode:
        print(r.stdout + r.stderr)
        sys.exit(1)
    s = open(work).read()
    helpers = block(s, "static int fbpCfgInt(") + "\n" + block(s, "static bool fbpCustomDefines(")
    guard = block(s, "// [fpp-bbb-pixels] smart receiver guard")
    # the guard must run before anything reads pixelTiming
    assert s.index("smart receiver guard") < s.index('case 6: s["preambleProfile"]'), "guard is after the preamble selection"
    assert s.index("smart receiver guard") < s.index('args.push_back("-DPIXELTYPE_SLOW")'), "guard is after the PRU defines"

    harness = r'''
#include <algorithm>
#include <cstdio>
#include <string>
#include <vector>
#include <json/json.h>
static int warnings = 0;
#define LogWarn(f, ...) (warnings++)
struct WarningHolder { static void AddWarning(const std::string&) {} };
''' + helpers + r'''
static int guarded(Json::Value config) {
''' + guard + r'''
    return config["pixelTiming"].asInt();
}
static int fails = 0;
static void run(const char* what, int timing, int receiverOnPort, int customInvert, int expect) {
    Json::Value c;
    c["pixelTiming"] = timing;
    c["customInvert"] = customInvert;
    for (int i = 0; i < 8; i++) {
        Json::Value p;
        p["portNumber"] = i;
        if (i == 0) p["differentialType"] = 0;                       // selector present, "no receiver"
        if (receiverOnPort && i == receiverOnPort - 1) p["differentialType"] = 2;
        c["outputs"].append(p);
    }
    warnings = 0;
    const int got = guarded(c);
    const bool ok = got == expect && warnings == (expect != timing ? 1 : 0);
    if (!ok) fails++;
    printf("  %s %-44s timing %2d -> %2d, %d warning(s)\n", ok ? "PASS" : "FAIL", what, timing, got, warnings);
}
int main() {
    run("TM1814 with a receiver is refused", 6, 1, 0, 0);
    run("TM1829 with a receiver is refused", 7, 5, 0, 0);
    run("TM1914 with a receiver on the last port", 9, 8, 0, 0);
    run("Custom inverted with a receiver is refused", 11, 1, 1, 0);
    run("Custom not inverted with a receiver is kept", 11, 1, 0, 11);
    run("TM1814 without receivers is kept", 6, 0, 0, 6);
    run("Custom inverted without receivers is kept", 11, 0, 1, 11);
    run("Normal with a receiver is kept", 0, 1, 0, 0);
    run("stale invert flag on a plain preset is ignored", 14, 1, 1, 14);
    run("TM1908 (not inverted) with a receiver is kept", 16, 1, 0, 16);
    Json::Value none;
    none["pixelTiming"] = 6;
    const bool ok = guarded(none) == 6;
    if (!ok) fails++;
    printf("  %s a config without outputs does not crash\n", ok ? "PASS" : "FAIL");
    return fails ? 1 : 0;
}
'''
    open(os.path.join(tmp, "h.cpp"), "w").write(harness)
    r = subprocess.run([cxx, "-std=gnu++14", "-O0", "h.cpp", "-o", "h"] + flags, cwd=tmp, capture_output=True, text=True)
    if r.returncode:
        print(r.stderr[:3000])
        sys.exit(1)
    r = subprocess.run([os.path.join(tmp, "h")], capture_output=True, text=True)
    print(r.stdout, end="")
    sys.exit(r.returncode)
