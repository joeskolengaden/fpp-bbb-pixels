# Is this system ready to merge into FPP? A study against FPP 10.4

Written 2026-11-14 against FalconChristmas/fpp tag 10.4 (2026-11-09), its contributor docs, `fpp-data` (the Plugin Manager's list) and `fpp-plugin-Template`.
Everything here was read from those sources or run against a pristine 10.4 checkout; nothing was guessed. Items that could not be checked are marked **unknown**.

## Verdict

**Not as it stands, and not as one pull request.** What we have is a set of regex patch scripts for FPP 5.4.1 plus a plugin wrapper. Upstream only takes real diffs against `master`, and
10.4 has since built part of this itself. But the *ideas* are mergeable if they are rebuilt on 10.4 in small pieces, and one piece (SPIPixels) has a lower-barrier route that needs no core merge.

Three things decide it:

1. **The base is wrong.** Pull requests go against `master` (10.x). Our patchers target 5.4.1. Against pristine 10.4: the asm, colour-order and BBB48String patchers still apply, the PixelString patcher **fails** (anchors drifted), and the prepData work is obsolete (upstream rewrote it with NEON).
2. **The files are not ours to publish modified.** `src/non-gpl/BBB48String/*` (the PRU asm and `BBB48String.cpp`) is CC-BY-ND; `LICENSE` says Dan Kulp and Chris Pinkham hold sole copyright and no modified copy may be distributed. We ship patch *scripts*, which is why that has been acceptable, but it also means these changes can only go upstream by the maintainers choosing to accept them. 92 of the last 100 commits to `src/non-gpl` are Kulp's; outsiders have landed a handful.
3. **The evidence is thinner than a reviewer will want.** Pulse widths were never verified with a scope or analyzer, no real chip has been lit in this work, everything ran on one BeagleBone Green, and upstream's plugin guidelines say outright that they are wary of AI-generated submissions.

## What upstream looks like today (10.4)

| Area | State in 10.4 | Source |
|---|---|---|
| BeagleBone still shipped | Yes: `FPP-v10.4-BBB.img.zip`, `BBB-10.4*.fppos` | release assets |
| BBB48String timing | Only Normal or Slow (`pixelTiming` adds `-DPIXELTYPE_SLOW`) | `BBB48String.cpp:454`, `FalconWS281x.asm:45` |
| Inverted protocols (TM1814 etc.) on BBB48String | **Refused**: "not supported on this cape", driven as ws2811, preamble dropped | `BBB48String.cpp:~420-428` |
| 16-bit protocols on BBB48String | **Refused**: driven 8-bit ("fill loop emits one byte per channel") | `BBB48String.cpp:~408-418` |
| Protocol model | Per-string `protocol` field; `PixelString::protocolTiming()` has 8 timing groups; used only by BBShiftString (runtime-timing PRU) | `PixelString.cpp:501`, `BBShiftString.cpp:160` |
| TM1814 | Supported in `PixelString` (preamble builder, inverted flag) | `PixelString.cpp:434-476` |
| TM1914 | Listed as "still absent ... needs real support rather than a place in a list" | `co-pixelStrings.php` comment |
| UCS7604, UCS8903/8904 | Known as 16-bit in the byte table; "entries for protocols FPP cannot drive yet are harmless" | `co-pixelStrings.php` |
| Clocked (SPI) chips | Core has only ws2801 (`SPIws2801.cpp`) and `spixels`; UI comment: "clocked 2 wire parts are not driven by these outputs" | `src/channeloutput/` |
| W-first colour-order overflow (found in an earlier session on master `de6d0199`) | **Already fixed upstream** (`SetupMap` now uses offsets with W counted) | `PixelString.cpp` (`SetupMap`) |

So two of our headline features, inverted waveforms and 16-bit on BBB48String, are exactly limits upstream documents and refuses today. That is the opening.

## How upstream takes contributions

- Weekly merges of small, scoped PRs from many outside contributors, titled `fix(scope): ...`. Open PRs today include external ones.
- No `CONTRIBUTING.md`; the rules live in `CLAUDE.md`: runtime tests go in the separate **fpp-tests** repo (hardware-only scenarios are accepted if written anyway and labelled), UI changes need a Playwright test and an updated help page under `www/help/`, any new warning must say how it comes down, plugin-ABI rules for headers, `.clang-format` for C++ and `.prettierrc` for JS.
- The maintainers have an open stance on BBB48String bugfixes (a run of Kulp commits in Oct-Nov 2026) but I found **no issue or PR upstream mentioning** TM1814/TM1829/TM1914/UCS7604/WS2805/APA102 on the BeagleBone, so there is no existing discussion to join.

## Component by component

| Our component | Upstream equivalent | Can it go upstream? | What is missing |
|---|---|---|---|
| PRU timing presets 2-10, Custom timing, presets 12-18 (compile-time `-D` defines) | "Timing groups" (`protocolTiming`) | **Yes, but redesigned**: BBB48String should take its bit cell from the strings' protocols, not a numeric preset menu | Their groups differ from our presets (their ws281x cell is 1120 ns, our Normal measures about 1244 ns). Most look reachable: Custom timing's bit period was verified from 1000 to 4000 ns. Pulse widths are the open question, and a group with a very short 0-pulse (ucs1912, 250 ns) runs into the ~220 ns floor below. Needs a design discussion with Kulp. |
| Inverted waveform, idle high | Refused today | **Best core candidate**: removes a documented limit | Scope proof of idle level and edges at the cape output; the comment says "no cape using this driver sets" inversion, so cape-side behaviour must be checked on a real cape. |
| 16-bit and 5/6-channel orders (WS2805, FW1906, SM16825E, UCS8903/8904) | 16-bit refused on BBB48String; 5/6-channel colour orders absent from `FPPColorOrder` | **Yes**: fill loop fix + new orders | Real chips; xLights order agreement; ASan run; fpp-tests scenario. |
| Preambles/trailers: TM1914, UCS7604, SM16825E, TM1908 | TM1814 only | **Yes, one chip per PR** | A datasheet citation and a lit chip for each; TM1908/TM1914 have unusual setup frames. |
| Limits panel / frame-budget warnings | Config warnings exist (`AddOutputConfigWarning`) | **Rewrite natively**; the current page overlay (`ui_limits.js` injected by regex) cannot be merged | Needs the warning-lifecycle rule and a help-page entry. |
| `prepData` prefetch (1.5x) | Upstream rewrote `prepData` (NEON) | **No: obsolete on 10.x** | - |
| SPIPixels (APA102, SK9822, HD107S, HD108, WS2801, LPD8806/6803, P9813, SM167xx, TLC59711, ...) | Only ws2801 in core | **Yes, two routes** (below) | Never built or tested on 10.4 (**unknown** whether it compiles there); guidelines require testing on latest release *and* nightly. |
| `fpp-bbb-pixels` as a Plugin Manager plugin | - | **No**: breaks the plugin rules | It writes into `/opt/fpp`, rebuilds `libfpp`, restarts fppd and changes system settings (swap, sysctl). Guidelines 4.1, 4.3 and section 5 forbid exactly that, and the listing check enforces them. |
| doctor / selftest / installer / stress tools / releases | - | Not upstream material | They stay in our repo as the way to get this onto 5.4.x. |
| Our 10.x patchers | - | **Stale**: 3 of 4 apply to 10.4, PixelString fails; superseded by upstream's own protocol code | Would be redone as real diffs, not scripts. |

## SPIPixels: the realistic first step

The Plugin Manager list is `fpp-data/pluginList.json` (65 plugins; none of ours are in it). Listing is by a GitHub issue, then an automated check, then a maintainer review. It fits SPIPixels
(a self-contained, GPL channel-output plugin), not `fpp-bbb-pixels`. Preconditions from `PLUGINS.md`/`PLUGIN_GUIDELINES.md`: tested on the latest release and the nightly, a license, a `privacy` block (SPIPixels has one), no `sudo`, clean uninstall, and
no fppd restarts by the plugin itself. A later core PR (a `SPIPixels` channel output beside `SPIws2801`) is possible once it has run on 10.x.

## Gaps in our own evidence (what a reviewer would find)

1. **Never run on 10.x.** Everything was proven on one BeagleBone Green with FPP 5.4.1.
2. **No real chip lit** that I can find a record of in this work. Verification was wire-byte dumps, compiler flags, byte-level cross-checks, the PRU bit period and a pad sampler.
3. **Pulse widths unverified.** The pad sampler reads in ~200 ns steps; releases 1.0.1-1.0.2 quoted its readings as measurements (corrected in 1.0.4). Per the 1.0.2 finding (itself a sampler reading, so unconfirmed), the PRU loop cannot make a 0-bit shorter than about 220 ns, which probably affects the 0.3 us family (preset 15) and any short-pulse chip. Pulse width needs a scope or logic analyzer.
4. **One board, one cape layout** (WL48). No second controller or standard Falcon cape.
5. **No fpp-tests scenario, no Playwright test, no help pages, no clang-format run** on any of the C++ we would submit.
6. **Provenance.** Upstream asks submitters to read carefully because of AI-generated plugins. Disclose the AI assistance up front and lead with hardware evidence.

## Recommended path (smallest step that can succeed first)

| Step | What | Needs |
|---|---|---|
| 0 | Boot FPP 10.4 for BBB from an **SD card** (non-destructive; keeps the eMMC install) and re-run the checks there | a microSD card |
| 1 | Make SPIPixels build and run on 10.4 and the nightly, then submit it to the plugin list | step 0 |
| 2 | Open **one feature-request issue** upstream: "BBB48String refuses inverted and 16-bit protocols; here is a measured, working way", asking Kulp how he wants the timing groups wired. No code yet | measurements from step 0/3 |
| 3 | Real chips and a scope or logic analyzer on a bench: TM1814 first (already supported in `PixelString`), then the rest, one at a time | a few chips, an analyzer |
| 4 | Small PRs, each with an fpp-tests scenario and help-page text: (a) inverted idle-high on BBB48String; (b) 16-bit fill loop; (c) TM1829, then TM1914, then the others | steps 2-3 |

Do **not** open a large "everything" PR, and do not submit before step 3: an unmeasured pulse width on shared PRU firmware is the kind of risk a maintainer will refuse.

## What can be done now without hardware

- Diff our SPIPixels against the 10.4 `ChannelOutput` headers and fix whatever no longer matches (compile on a Linux/Docker host, which upstream's own `Docker/` supports).
- Rewrite the limits panel as native warnings in the style of `AddOutputConfigWarning`, with the retract rule from `.claude/WARNINGS.md`.
- Draft the upstream issue text (step 2), with the datasheet numbers and the measured limits, for you to review.
- Write fpp-tests scenarios and the help pages.
