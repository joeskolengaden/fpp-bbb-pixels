// [fpp-bbb-pixels] 16-bit tables. The sequence carries 8 bits per channel, so the extra range of a 16-bit chip comes from
// evaluating the brightness/gamma curve to 0..65535 (the same curve FPP 10.x uses), not from sending the 8-bit result twice.
// Layout: [0..255] high bytes, [256..511] low bytes. At 100% brightness and gamma 1.0 this is value*257, i.e. both bytes = value.
// Built on first use per (brightness, gamma); only the channel output thread calls this.
// Needs <array>, <cmath> and <map>: patch_bbb48string.py adds them with the file's other includes (never here, mid-file).
static const uint8_t* fbpWideLut(int brightness, float gamma) {
    static std::map<std::pair<int, float>, std::array<uint8_t, 512>> cache;
    const std::pair<int, float> key(brightness, gamma);
    auto it = cache.find(key);
    if (it == cache.end()) {
        std::array<uint8_t, 512> t;
        const float maxB = brightness * 655.35f;
        for (int x = 0; x < 256; x++) {
            float f = maxB * std::pow((float)x / 255.0f, gamma);
            if (f > 65535.0f) {
                f = 65535.0f;
            }
            if (f < 0.0f) {
                f = 0.0f;
            }
            const uint16_t v = (uint16_t)std::llround(f);
            t[x] = v >> 8;
            t[256 + x] = v & 0xFF;
        }
        it = cache.emplace(key, t).first;
    }
    return it->second.data();
}

void BBB48StringOutput::prepData(FrameData& d, unsigned char* channelData) {
    // [fpp-bbb-pixels] Prefetching gather. The Cortex-A8 has no L1 hardware prefetcher and every miss goes to DDR
    // (~300 ns on the AM335x), and this loop streams a 4-byte channel map entry plus a channel byte per output byte
    // from DDR. Prefetching the map ahead of use takes the loop from ~30 to ~20 ns/byte (measured, 48 x 1500 px).
    // The LUT pointer is hoisted per virtual string. For 8-bit strings the output is byte-for-byte identical to the stock loop.
    uint8_t* out = d.curData;
    const int numStrings = d.gpioStringMap.size();
    for (int s = 0; s < numStrings; s++) {
        int idx = d.gpioStringMap[s];
        if (idx < 0) {
            continue;
        }
        PixelString* ps = m_strings[idx];
        const int* map = ps->m_outputMap.data();
        uint8_t* c = out + s;
        for (auto& vs : ps->m_virtualStrings) {
            const int vsChans = (vs.startNulls + vs.pixelCount + vs.endNulls) * vs.channelsPerNode();
            if (vs.whiteOffset >= 100) {
                // 16-bit ("<order>16" color orders): the map lists every source channel twice, high byte then low byte
                const uint8_t* hi = fbpWideLut(vs.brightness, vs.gamma);
                const uint8_t* lo = hi + 256;
                for (int k = 0; k < vsChans; k += 2) {
                    __builtin_prefetch(map + 32);
                    *c = hi[channelData[*map++]];
                    c += numStrings;
                    *c = lo[channelData[*map++]];
                    c += numStrings;
                }
                continue;
            }
            const uint8_t* brightness = vs.brightnessMap;
            for (int k = 0; k < vsChans; k++) {
                __builtin_prefetch(map + 32); // a hint: harmless past the end of the map
                *c = brightness[channelData[*map++]];
                c += numStrings;
            }
        }
    }
}
