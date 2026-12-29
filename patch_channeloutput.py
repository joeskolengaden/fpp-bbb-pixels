#!/usr/bin/env python3
# [fpp-bbb-pixels] FPP reads "type", "enabled", "startChannel" and "channelCount" of every channel output before the driver's
# own Init, with no error handling: one wrong value in a config file aborts fppd, which then restarts and aborts again.
# Several drivers also sprintf the cape or device name into a fixed buffer, so an over-long one overflows it.
# This wraps each entry: a bad one is skipped with a warning, the others load. Idempotent.
# Usage: patch_channeloutput.py <src/channeloutput/channeloutput.cpp>
import os, sys

def _atomic_write(path, data):
    """write to a temp file, then rename over the target: a crash (this board has random ones) can never leave a half-written FPP file"""
    tmp = path + ".fbp-tmp"
    try:
        st = os.stat(path)
    except OSError:
        st = None
    with open(tmp, "w") as f:
        f.write(data); f.flush(); os.fsync(f.fileno())
    if st is not None:
        os.chmod(tmp, st.st_mode & 0o7777)
        try:
            os.chown(tmp, st.st_uid, st.st_gid)
        except OSError:
            pass
    os.replace(tmp, path)

MARK = "[fpp-bbb-pixels] bad entry guard"
EDITS = [
    ("not-an-object file",
     '            const Json::Value outputs = root["channelOutputs"];\n',
     '            const Json::Value outputs = root.isObject() ? root["channelOutputs"] : Json::Value(); // ' + MARK + '\n'),
    ("try",
     '''                csvConfig[0] = '\\0';\n\n                type = outputs[c]["type"].asString();\n''',
     '''                csvConfig[0] = '\\0';\n\n                try { // ''' + MARK + '''\n                type = outputs[c]["type"].asString();\n'''),
    ("channel range",
     '                // internally we start channel counts at zero\n                start -= 1;\n',
     '''                // internally we start channel counts at zero
                start -= 1;
                if (start < -1 || start >= FPPD_MAX_CHANNELS) // ''' + MARK + '''
                    start = 0;
                if (count < -1 || count > FPPD_MAX_CHANNELS)
                    count = 0;
                // several drivers copy these names into fixed-size buffers (sprintf, ifr_name): a long one is a buffer overflow
                for (const char* k : { "type", "subType", "device", "interface" }) {
                    const size_t max = (strcmp(k, "interface") == 0) ? 15 : 100;
                    if (outputs[c].isMember(k) && outputs[c][k].isString() && outputs[c][k].asString().size() > max)
                        throw std::runtime_error(std::string(k) + " is too long");
                }
'''),
    ("catch",
     '                LogDebug(VB_CHANNELOUT, "Configured %s Channel Output\\n", type.c_str());\n',
     '''                LogDebug(VB_CHANNELOUT, "Configured %s Channel Output\\n", type.c_str());
                } catch (const std::exception& e) { // ''' + MARK + '''
                    LogErr(VB_CHANNELOUT, "Invalid channel output entry %d in %s was skipped: %s\\n", c, filename, e.what());
                    WarningHolder::AddWarning("A channel output in " + std::string(filename) + " is invalid and was skipped. Check and save that output page.");
                    bzero(&channelOutputs[i], sizeof(channelOutputs[i])); // a half-built output is left allocated: deleting it is not safe
                }
'''),
]

def main(path):
    s = open(path).read()
    if MARK in s:
        print("  channeloutput: bad entry guard already present")
        return
    for name, old, new in EDITS:
        if s.count(old) != 1:
            sys.exit("  channeloutput ERROR: [%s] anchor matched %d times (expected 1); nothing written" % (name, s.count(old)))
        s = s.replace(old, new)
    _atomic_write(path, s)
    print("  channeloutput: bad entry guard added")

if __name__ == "__main__":
    main(sys.argv[1])
