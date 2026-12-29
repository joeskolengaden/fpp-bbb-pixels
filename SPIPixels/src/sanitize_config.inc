// [fpp-bbb-pixels] config sanitizer BEGIN
// A hand-edited or damaged co-bbbStrings.json must never abort fppd or make it write past a buffer. Every value this driver and
// PixelString read is forced to the right type and to a range the hardware can hold. A valid config passes through unchanged.
// Needs <cstdlib>, <cmath>, <string> and the Json headers. FBP_MAX_CHANNELS is FPP's channel buffer size.
#ifndef FBP_MAX_CHANNELS
#define FBP_MAX_CHANNELS FPPD_MAX_CHANNELS
#endif
#ifndef FBP_MAX_PORT_BYTES
#define FBP_MAX_PORT_BYTES 32000 // per port: ~10,600 RGB pixels (3 fps). 48 ports x 2 frames still fit the 4 MB DMA area.
#endif
static const int FBP_MAX_PORTS = 48;

static void fbpFixInt(Json::Value& o, const char* k, int lo, int hi, int dflt, int& bad) {
    if (!o.isMember(k) || o[k].isNull()) {
        return; // absent keys stay absent: the drivers have their own defaults
    }
    const Json::Value& v = o[k];
    double d = 0;
    bool ok = false;
    if (v.isNumeric() || v.isBool()) {
        d = v.asDouble();
        ok = true;
    } else if (v.isString()) {
        const std::string t = v.asString(); // a hand edit may quote a number
        char* end = nullptr;
        d = std::strtod(t.c_str(), &end);
        ok = !t.empty() && end && !*end;
    }
    if (ok && d >= lo && d <= hi) {
        if (v.isString()) {
            o[k] = (int)d;
        }
        return;
    }
    o[k] = dflt;
    bad++;
}

static void fbpFixText(Json::Value& o, const char* k, const char* dflt, int& bad, size_t max = 100) {
    // max: FPP copies some of these names into fixed-size buffers
    if (o.isMember(k) && !o[k].isNull() && (!o[k].isString() || o[k].asString().size() > max)) {
        o[k] = dflt;
        bad++;
    }
}

static int fbpInt(const Json::Value& o, const char* k) {
    return (o.isMember(k) && (o[k].isNumeric() || o[k].isBool())) ? o[k].asInt() : 0;
}

// wire bytes per pixel, the way the patched PixelString reads a colour order
static int fbpWireBytes(const std::string& order) {
    const size_t n = order.size();
    if (n >= 5 && n <= 8 && order.compare(n - 2, 2, "16") == 0) {
        return (int)(n - 2) * 2;
    }
    return (n == 1) ? 1 : (n >= 4 && n <= 6) ? (int)n : 3;
}

// one virtual string; "used" counts the wire bytes of its port so far
static void fbpFixString(Json::Value& vs, int& used, int& bad) {
    const int lastStart = FBP_MAX_CHANNELS - FBP_MAX_PORT_BYTES; // a port never reads more channels than it sends bytes
    const int before = bad;
    fbpFixInt(vs, "startChannel", 0, lastStart, 0, bad);
    if (bad != before) {
        vs["pixelCount"] = 0; // do not silently show some other channels
    }
    fbpFixInt(vs, "pixelCount", 0, FBP_MAX_PORT_BYTES, 0, bad);
    fbpFixInt(vs, "groupCount", 0, FBP_MAX_PORT_BYTES, 0, bad);
    fbpFixInt(vs, "reverse", 0, 1, 0, bad);
    fbpFixInt(vs, "nullNodes", 0, FBP_MAX_PORT_BYTES, 0, bad);
    fbpFixInt(vs, "endNulls", 0, FBP_MAX_PORT_BYTES, 0, bad);
    fbpFixInt(vs, "zigZag", 0, FBP_MAX_PORT_BYTES, 0, bad);
    fbpFixInt(vs, "brightness", 0, 100, 100, bad);
    fbpFixText(vs, "colorOrder", "RGB", bad);
    fbpFixText(vs, "description", "", bad, 4096);
    if (vs.isMember("gamma") && !vs["gamma"].isNull() && !vs["gamma"].isNumeric()) {
        bool ok = vs["gamma"].isString();
        if (ok) {
            const std::string t = vs["gamma"].asString();
            char* end = nullptr;
            const double g = std::strtod(t.c_str(), &end);
            ok = !t.empty() && end && !*end && std::isfinite(g);
        }
        if (!ok) {
            vs["gamma"] = "1.0";
            bad++;
        }
    }

    const int bpp = fbpWireBytes(vs.isMember("colorOrder") && vs["colorOrder"].isString() ? vs["colorOrder"].asString() : "RGB");
    const int room = (FBP_MAX_PORT_BYTES - used) / bpp;
    int pixels = fbpInt(vs, "pixelCount");
    int nulls = fbpInt(vs, "nullNodes") + fbpInt(vs, "endNulls");
    if (pixels + nulls > room) {
        if (nulls > room) {
            vs["nullNodes"] = 0;
            vs["endNulls"] = 0;
            nulls = 0;
        }
        pixels = room - nulls;
        vs["pixelCount"] = pixels;
        bad++;
    }
    used += (pixels + nulls) * bpp;
}

// returns how many values had to be replaced
static int fbpSanitizeConfig(Json::Value& config) {
    int bad = 0;
    if (!config.isObject()) {
        config = Json::Value(Json::objectValue);
        return 1;
    }
    fbpFixInt(config, "pixelTiming", 0, 21, 0, bad);
    fbpFixInt(config, "targetFps", 1, 1000, 20, bad);
    fbpFixInt(config, "chipCurrent", 0, 100, 100, bad);
    fbpFixInt(config, "customT0", 0, 100000, 350, bad);
    fbpFixInt(config, "customT1", 0, 100000, 700, bad);
    fbpFixInt(config, "customPeriod", 0, 100000, 1250, bad);
    fbpFixInt(config, "customInvert", 0, 1, 0, bad);
    fbpFixInt(config, "channelCount", -1, FBP_MAX_CHANNELS, -1, bad); // -1 is what FPP's own page saves
    fbpFixInt(config, "serialInUse", 0, 1, 0, bad);
    fbpFixText(config, "subType", "", bad);
    fbpFixText(config, "pinoutVersion", "1.x", bad);
    fbpFixText(config, "tm1914Mode", "din", bad);
    if (config.isMember("outputs") && !config["outputs"].isNull() && !config["outputs"].isArray()) {
        config["outputs"] = Json::Value(Json::arrayValue);
        bad++;
    }
    Json::Value& outputs = config["outputs"];
    if (outputs.isArray() && (int)outputs.size() > FBP_MAX_PORTS) {
        outputs.resize(FBP_MAX_PORTS);
        bad++;
    }
    for (int i = 0; outputs.isArray() && i < (int)outputs.size(); i++) {
        Json::Value& port = outputs[i];
        if (!port.isObject()) {
            port = Json::Value(Json::objectValue);
            bad++;
        }
        fbpFixInt(port, "portNumber", 0, FBP_MAX_PORTS - 1, i, bad);
        fbpFixInt(port, "differentialType", 0, 19, 0, bad);
        fbpFixInt(port, "noPreamble", 0, 1, 0, bad);
        int used = 0;
        for (const std::string& key : port.getMemberNames()) {
            if (key.compare(0, 14, "virtualStrings") != 0) {
                continue;
            }
            Json::Value kept(Json::arrayValue);
            if (port[key].isArray()) {
                for (int v = 0; v < (int)port[key].size(); v++) {
                    Json::Value vs = port[key][v];
                    if (!vs.isObject()) {
                        bad++;
                        continue;
                    }
                    fbpFixString(vs, used, bad);
                    kept.append(vs);
                }
            } else {
                bad++;
            }
            port[key] = kept;
        }
    }
    return bad;
}
// [fpp-bbb-pixels] config sanitizer END
