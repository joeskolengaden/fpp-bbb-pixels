/* memcheck.c - RAM integrity check for a board with no memtester: fill a large block with patterns, read it back, repeat.
 *   gcc -O2 memcheck.c -o memcheck && ./memcheck <MB> <seconds>
 * Exit status 0 = every word read back as written. It tests whatever physical pages Linux hands it, not all of RAM. */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <time.h>

static uint32_t rnd(uint32_t x) { x ^= x << 13; x ^= x >> 17; x ^= x << 5; return x; }

int main(int argc, char **argv) {
    size_t mb = argc > 1 ? strtoul(argv[1], 0, 10) : 100;
    long secs = argc > 2 ? strtol(argv[2], 0, 10) : 60;
    size_t n = mb * 1024 * 1024 / sizeof(uint32_t);
    volatile uint32_t *m = malloc(n * sizeof(uint32_t));
    if (!m) { puts("cannot allocate"); return 2; }
    time_t end = time(0) + secs;
    unsigned long long bad = 0, pass = 0;
    while (time(0) < end) {
        uint32_t seed = 0x9E3779B9u * (uint32_t)(pass + 1), v = seed;
        int kind = pass % 4;    /* 0 address, 1 inverted address, 2 random, 3 alternating bits */
        for (size_t i = 0; i < n; i++) {
            v = kind == 2 ? rnd(v) : kind == 0 ? (uint32_t)i : kind == 1 ? ~(uint32_t)i : ((i & 1) ? 0xAAAAAAAAu : 0x55555555u);
            m[i] = v;
        }
        v = seed;
        for (size_t i = 0; i < n; i++) {
            v = kind == 2 ? rnd(v) : kind == 0 ? (uint32_t)i : kind == 1 ? ~(uint32_t)i : ((i & 1) ? 0xAAAAAAAAu : 0x55555555u);
            uint32_t got = m[i];
            if (got != v) {
                if (bad++ < 10) printf("MISMATCH pass %llu word %zu wrote %08x read %08x\n", pass, i, v, got);
            }
        }
        pass++;
        if (pass % 4 == 0) { printf("pass %llu done, %llu bad words\n", pass, bad); fflush(stdout); }
    }
    printf("MEMCHECK %zu MB, %llu passes, %llu bad words -> %s\n", mb, pass, bad, bad ? "FAIL" : "PASS");
    return bad != 0;
}
