// Native test of sanitize_config.inc (needs jsoncpp):  g++ -std=gnu++17 -iquote . test_sanitize.cpp -ljsoncpp -o t && ./t [config.json...]
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>
#if __has_include(<jsoncpp/json/json.h>)
#include <jsoncpp/json/json.h>
#else
#include <json/json.h>
#endif
#define FBP_MAX_CHANNELS (8192 * 1024)
#include "sanitize_config.inc"

static int fails = 0;
static void check(bool ok, const char* what) {
    std::printf("  %s  %s\n", ok ? "ok  " : "FAIL", what);
    fails += !ok;
}
static Json::Value parse(const std::string& s) {
    Json::Value v;
    Json::CharReaderBuilder b;
    std::string err;
    std::istringstream in(s);
    Json::parseFromStream(b, in, &v, &err);
    return v;
}
static const std::string GOOD =
    R"({"type":"BBB48String","pixelTiming":6,"targetFps":25,"subType":"X","pinoutVersion":"1.x","channelCount":-1,"outputs":[
        {"portNumber":0,"differentialType":0,"virtualStrings":[{"startChannel":0,"pixelCount":100,"groupCount":0,"reverse":1,"nullNodes":1,
         "endNulls":2,"zigZag":10,"brightness":70,"gamma":"2.2","colorOrder":"WRGB","description":"a"}]}]})";

int main(int argc, char** argv) {
    Json::Value good = parse(GOOD), same = good;
    check(fbpSanitizeConfig(same) == 0 && same == good, "a valid config is not changed");
    for (int i = 1; i < argc; i++) { // real configs: nothing may change
        std::ifstream f(argv[i]);
        if (!f) {
            check(false, (std::string(argv[i]) + " cannot be opened: check the path and permissions").c_str());
            continue;
        }
        std::string s((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
        Json::Value root = parse(s);
        const Json::Value list = root.isObject() ? root["channelOutputs"] : Json::Value();
        if (!list.isArray()) {
            check(false, (std::string(argv[i]) + " is damaged: re-save the Pixel Strings page").c_str());
            continue;
        }
        for (auto co : list) {
            if (!co.isObject() || co["type"] != Json::Value("BBB48String")) {
                continue;
            }
            Json::Value c = co;
            check(fbpSanitizeConfig(c) == 0 && c == co, (std::string(argv[i]) + ": every value is valid (FAIL = the driver replaces some with defaults)").c_str());
        }
    }
    const char* values[] = { "-1", "100000", "2147483647", "4294967296", "1e300", "\"abc\"", "\"\"", "[]", "{}", "true", "null", "3.5" };
    const char* top[] = { "pixelTiming", "targetFps", "chipCurrent", "customT0", "customPeriod", "customInvert", "channelCount", "subType", "outputs" };
    const char* str[] = { "startChannel", "pixelCount", "groupCount", "reverse", "nullNodes", "endNulls", "zigZag", "brightness", "gamma", "colorOrder", "description" };
    int threw = 0, unsafe = 0, cases = 0;
    auto run = [&](Json::Value c) {
        cases++;
        try {
            fbpSanitizeConfig(c);
            // everything the drivers will do with these values
            (void)c.get("pixelTiming", 0).asInt();
            (void)c.get("targetFps", 20).asInt();
            (void)c["subType"].asString();
            unsafe += c.get("pixelTiming", 0).asInt() > 21 || c.get("pixelTiming", 0).asInt() < 0;
            for (auto& o : c["outputs"]) {
                long long bytes = 0;
                unsafe += o["portNumber"].asInt() < 0 || o["portNumber"].asInt() > 47;
                for (auto& v : o["virtualStrings"]) {
                    const int px = v["pixelCount"].asInt(), sc = v["startChannel"].asInt();
                    (void)v["groupCount"].asInt(); (void)v["reverse"].asInt(); (void)v["zigZag"].asInt(); (void)v["brightness"].asInt();
                    (void)v["gamma"].asString(); (void)v["colorOrder"].asString(); (void)v.get("description", "").asString();
                    bytes += (long long)(px + v["nullNodes"].asInt() + v.get("endNulls", 0).asInt()) * fbpWireBytes(v["colorOrder"].asString());
                    unsafe += px < 0 || sc < 0 || sc + (long long)px * 6 > FBP_MAX_CHANNELS;
                }
                unsafe += bytes > FBP_MAX_PORT_BYTES;
            }
        } catch (const std::exception& e) {
            threw++;
        }
    };
    for (const char* val : values) {
        for (const char* k : top) {
            Json::Value c = good;
            c[k] = parse(std::string("{\"v\":") + val + "}")["v"];
            run(c);
        }
        for (const char* k : str) {
            Json::Value c = good;
            c["outputs"][0]["virtualStrings"][0][k] = parse(std::string("{\"v\":") + val + "}")["v"];
            run(c);
        }
    }
    {
        int longLeft = 0; // over-long names must not reach FPP's fixed-size buffers
        for (const char* k : { "subType", "pinoutVersion", "tm1914Mode" }) {
            Json::Value c = good;
            c[k] = std::string(3000, 'A');
            run(c);
            fbpSanitizeConfig(c);
            longLeft += c[k].asString().size() > 100;
        }
        check(longLeft == 0, "over-long names are replaced");
        Json::Value c = good; // 500 strings on one port
        for (int i = 0; i < 500; i++) c["outputs"][0]["virtualStrings"].append(good["outputs"][0]["virtualStrings"][0]);
        run(c);
        c = good; // 100 ports, all huge, 16-bit
        for (int i = 0; i < 100; i++) {
            Json::Value o = good["outputs"][0];
            o["virtualStrings"][0]["pixelCount"] = 30000;
            o["virtualStrings"][0]["colorOrder"] = "RGBWC16";
            c["outputs"].append(o);
        }
        run(c);
        c = good; c["outputs"][0]["virtualStrings"] = 5; run(c);
        c = good; c["outputs"][0] = "x"; run(c);
    }
    std::printf("  %d hostile configs\n", cases);
    check(threw == 0, "no hostile config makes a later read throw");
    check(unsafe == 0, "no hostile config leaves a value outside its range");
    std::printf(fails ? "SANITIZE TEST: FAIL\n" : "SANITIZE TEST: PASS\n");
    return fails != 0;
}
