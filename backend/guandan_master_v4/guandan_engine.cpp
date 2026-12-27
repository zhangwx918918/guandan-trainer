// Clean-room C++17 Guandan Engine for guandan_master_bot.py
// Target: zhangwx918918/guandan-trainer (double-deck, fixed level 2, H2 wild)
// Zero third-party / C++ STL runtime dependencies.
//
// Compile (Windows / Zig):
//   zig cc -std=c++17 -O3 -DNDEBUG -fno-exceptions -fno-rtti -march=x86_64_v2 -shared -s guandan_engine.cpp -o guandan_engine.dll
// Compile (Linux / GCC or Clang):
//   c++ -std=c++17 -O3 -DNDEBUG -fno-exceptions -fno-rtti -shared -fPIC -pthread guandan_engine.cpp -o guandan_engine.so
// Compile (macOS):
//   c++ -std=c++17 -O3 -DNDEBUG -fno-exceptions -fno-rtti -shared -fPIC guandan_engine.cpp -o guandan_engine.dylib

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

#ifdef _WIN32
  #ifndef WIN32_LEAN_AND_MEAN
  #define WIN32_LEAN_AND_MEAN
  #endif
  #include <windows.h>
  #define API extern "C" __declspec(dllexport)
#else
  #include <pthread.h>
  #define API extern "C" __attribute__((visibility("default")))
#endif

namespace {

using Mask = uint32_t;

static constexpr int ENGINE_VERSION = 4;
static constexpr int LINEAR_PARAMS = 240;
static constexpr int MLP_STATE_DIM = 16;
static constexpr int MLP_MOVE_DIM = 14;
static constexpr int MLP_HIDDEN = 16;
static constexpr int MLP_WS_OFF = LINEAR_PARAMS;                                       // 240..495 (256)
static constexpr int MLP_WM_OFF = MLP_WS_OFF + MLP_HIDDEN * MLP_STATE_DIM;             // 496..719 (224)
static constexpr int MLP_BH_OFF = MLP_WM_OFF + MLP_HIDDEN * MLP_MOVE_DIM;              // 720..735 (16)
static constexpr int MLP_VO_OFF = MLP_BH_OFF + MLP_HIDDEN;                             // 736..751 (16)
static constexpr int PARAMS = MLP_VO_OFF + MLP_HIDDEN;                                 // 752
static constexpr int MLP_PARAMS = PARAMS - LINEAR_PARAMS;                              // 512
static constexpr int MAX_MOVES = 448;
static constexpr int PLAN_CACHE_SIZE = 8192;
static constexpr int EXACT_TT_SIZE = 32768;
static constexpr int MAX_SAMP = 512;

// Slot encoding (0..53, 2 copies each = 108 cards):
//   0..47  : natural 3..A  (slot = face * 4 + s; s: 0=H,1=D,2=C,3=S; face: 0..11)
//   48..51 : H2, D2, C2, S2 (face = 12)
//   52     : Small Joker   (rankOf = 13)
//   53     : Big Joker     (rankOf = 14)
// Dynamic levelFace in 0..12 (0..11 = 3..A, 12 = 2):
//   wildSlot = levelFace * 4 (Hearts of level card -> rankOf = 15, excluded from suit[0] & faceMask)
//   powOfFace(face, lf): level card -> 12 (highest natural), non-level 2 -> 0 (lowest), others shifted to 1..11.

static inline int popcnt(Mask x) { return __builtin_popcount(x); }
static inline Mask lsb(Mask x) { return x & (~x + 1u); }
static inline int ctz(Mask x) { return __builtin_ctz(x); }
static inline Mask takeFirst(Mask a, int n) {
    Mask b = a;
    while (n-- > 0 && b) b &= (b - 1u);
    return a ^ b;
}
static inline int imin(int x, int y) { return x < y ? x : y; }
static inline int imax(int x, int y) { return x > y ? x : y; }
static inline float fclamp(float x, float a, float b) { return x < a ? a : (x > b ? b : x); }
static inline int posSmall(int r) { return r > 0 ? r : 99; }

static inline int wildSlotForLevel(int lf) {
    return lf * 4;
}

static inline int powOfFace(int face, int lf) {
    if (lf == 12) return face;
    if (face == 12) return 0;          // non-level 2 is lowest (below 3)
    if (face == lf) return 12;         // level card beats A
    return (face < lf) ? (face + 1) : face;
}

static inline int rankOfSlot(int slot, int lf = 12) {
    if (slot == lf * 4) return 15;     // Hearts of level card is wildcard
    if (slot == 52) return 13;         // Small Joker
    if (slot == 53) return 14;         // Big Joker
    return powOfFace(slot >> 2, lf);
}

static inline int bombTypeForLen(int n) {
    if (n <= 4) return 20;
    if (n == 5) return 21;
    if (n == 6) return 40;
    if (n == 7) return 41;
    if (n == 8) return 42;
    if (n == 9) return 43;
    return 44;
}

static inline int typeMult(int t) {
    if (t == 100) return 8;
    if (t >= 40) return 1 << (t - 39);
    return 1;
}

static inline uint64_t splitmix64(uint64_t x) {
    x += 0x9e3779b97f4a7c15ULL;
    x = (x ^ (x >> 30)) * 0xbf58476d1ce4e5b9ULL;
    x = (x ^ (x >> 27)) * 0x94d049bb133111ebULL;
    return x ^ (x >> 31);
}

struct RNG {
    uint64_t x;
    inline unsigned next() {
        x ^= x >> 12;
        x ^= x << 25;
        x ^= x >> 27;
        return static_cast<unsigned>((x * 2685821657736338717ULL) >> 32);
    }
    inline int pick(int n) {
        return static_cast<int>((static_cast<uint64_t>(next()) * static_cast<uint32_t>(n)) >> 32);
    }
    inline float uniform() {
        return static_cast<float>(next()) * (1.0f / 4294967296.0f);
    }
};

struct SearchCfg {
    float sample_scale;       // 0
    float late_sd_mult;       // 1
    float mid_sd_mult;        // 2
    float quiet_max_total;    // 3 (v4: skip PIMC in quiet openings above this total)
    float late_prior_mult;    // 4
    float mid_prior_mult;     // 5
    float stage2_ratio;       // 6 (v4: fraction of samples reserved for unbiased Stage 2)
    float prune_se;           // 7
    float two_ply_total;      // 8
    float belief_scale;       // 9
    float exact_multi_total;  // 10
    float use_exit_cert;      // 11
};

static inline SearchCfg defaultSearchCfg(const float *arr) {
    SearchCfg c;
    if (arr) {
        c.sample_scale = fclamp(arr[0], 0.25f, 4.0f);
        c.late_sd_mult = fclamp(arr[1], 0.0f, 3.0f);
        c.mid_sd_mult = fclamp(arr[2], 0.0f, 3.0f);
        c.quiet_max_total = fclamp(arr[3], 0.0f, 108.0f);
        c.late_prior_mult = fclamp(arr[4], 0.0f, 1.0f);
        c.mid_prior_mult = fclamp(arr[5], 0.0f, 1.0f);
        c.stage2_ratio = fclamp(arr[6], 0.0f, 0.85f);
        c.prune_se = fclamp(arr[7], 0.5f, 6.0f);
        c.two_ply_total = fclamp(arr[8], 0.0f, 38.0f);
        c.belief_scale = fclamp(arr[9], 0.0f, 0.05f);
        c.exact_multi_total = fclamp(arr[10], 0.0f, 26.0f);
        c.use_exit_cert = fclamp(arr[11], 0.0f, 1.0f);
    } else {
        c.sample_scale = 1.0f;
        c.late_sd_mult = 0.62f;
        c.mid_sd_mult = 1.15f;
        c.quiet_max_total = 50.0f;
        c.late_prior_mult = 0.045f;
        c.mid_prior_mult = 0.130f;
        c.stage2_ratio = 0.55f;
        c.prune_se = 1.75f;
        c.two_ply_total = 0.0f;
        c.belief_scale = 0.011f;
        c.exact_multi_total = 0.0f;
        c.use_exit_cert = 1.0f;
    }
    return c;
}

struct Move {
    Mask bits;
    int t; // 0=PASS, 1..7 ordinary, 20,21,30,40..44,100 bombs/SF
    int r; // 0..12 = 3..2, 13=SJ, 14=BJ, 15=KingBomb
    inline bool beats(Move a) const {
        return !a.t || (t >= 20 && t > a.t) || (t == a.t && r > a.r);
    }
};

struct MoveList {
    Move a[MAX_MOVES];
    int n;
    inline void add(Mask b, int t, int r) {
        if (n < MAX_MOVES) a[n++] = {b, t, r};
    }
};

struct SeqDef {
    int t, top, k, n;
    int v[5];
};

static constexpr SeqDef makeSeq(int t, int endR, int copies, int size) {
    SeqDef s = {t, endR, copies, size, {0, 0, 0, 0, 0}};
    for (int i = 0; i < size; ++i) {
        s.v[i] = (endR - size + 1 + i + 13) % 13;
    }
    return s;
}

struct RunTable {
    SeqDef s[31];
    constexpr RunTable() : s{} {
        int i = 0;
        // 0..9: straights (A-5, 2-6, 3-7, ..., 10-A)
        for (int endR = 2; endR <= 11; ++endR) s[i++] = makeSeq(5, endR, 1, 5);
        // 10..19: consecutive pairs (3-5 .. Q-A)
        for (int endR = 2; endR <= 11; ++endR) s[i++] = makeSeq(6, endR, 2, 3);
        // 20..30: consecutive triplets (3-4 .. K-A)
        for (int endR = 1; endR <= 11; ++endR) s[i++] = makeSeq(7, endR, 3, 2);
    }
};
static constexpr RunTable RUNS;

struct RunMaskTable {
    uint16_t m[31];
    constexpr RunMaskTable() : m{} {
        for (int i = 0; i < 31; ++i) {
            uint16_t b = 0;
            for (int j = 0; j < RUNS.s[i].n; ++j) b |= static_cast<uint16_t>(1u << RUNS.s[i].v[j]);
            m[i] = b;
        }
    }
};
static constexpr RunMaskTable RUN_MASK;

static inline float fastPow(float base, int exp) {
    float res = 1.0f;
    float b = base;
    int e = exp;
    while (e > 0) {
        if (e & 1) res *= b;
        b *= b;
        e >>= 1;
    }
    return res;
}

struct Plan {
    float cost;
    int turns;
    int powers;
};

struct PlanCell {
    Mask bits;
    int serial;
    Plan p;
};

// Strictly public card-count summary computed for the acting seat ONLY.
struct PublicStats {
    int unseen[16];          // cards not in my hand and not yet played (0..12 nat, 13 SJ, 14 BJ, 15 wild)
    uint8_t higher_single[15];
    uint8_t higher_pair[15];
    int total_unseen;
    int max_opp;
    int top_single;          // highest rank >= 1 unseen copy (-1 if none)
    int top_pair;            // highest rank >= 2 unseen copies w/ wilds (-1 if none)
    int top_triple;          // highest rank >= 3 unseen copies w/ <=1 wild (-1 if none)
    int opp_max_bt;          // highest bomb type any single opp could hold (0 if none)
    int opp_max_br;          // rank for opp_max_bt
    bool opp_can_sf;
    uint64_t opp_sr_mask;    // exact per-seat natural suit-rank mask (excluding acting seat's hand)
    int level_face;          // 0..12 (0..11=3..A, 12=2)
};

static inline int countHigherNonBomb(int t, int r, const PublicStats &ps) {
    int maxOpp = ps.max_opp;
    if (maxOpp <= 0) return 0;
    if (t == 1) return (r >= 0 && r < 15) ? static_cast<int>(ps.higher_single[r]) : 0;
    if (maxOpp < 2) return 0;
    if (t == 2) return (r >= 0 && r < 15) ? static_cast<int>(ps.higher_pair[r]) : 0;
    const int *u = ps.unseen;
    int w = u[15];
    if (maxOpp < 3) return 0;
    if (t == 3) {
        int c = 0;
        int wu = imin(1, w);
        for (int j = r + 1; j < 13; ++j) {
            if (u[j] + wu >= 3) ++c;
        }
        return c;
    }
    if (maxOpp < 5) return 0;
    if (t == 4) {
        int c = 0;
        int wu = imin(1, w);
        for (int j = r + 1; j < 13; ++j) {
            if (u[j] + wu < 3) continue;
            int needT = u[j] >= 3 ? 0 : 1;
            int remW = imin(1, w - needT);
            // Match trainer rule: tw + pw <= 1
            if (needT) remW = 0;
            bool hasPair = false;
            for (int q = 0; q < 13; ++q) {
                if (q != j && u[q] + remW >= 2) { hasPair = true; break; }
            }
            if (hasPair) ++c;
        }
        return c;
    }
    if (t == 5) {
        int c = 0;
        for (int i = 0; i < 10; ++i) {
            const SeqDef &s = RUNS.s[i];
            if (s.top <= r) continue;
            int miss = 0;
            for (int j = 0; j < 5; ++j) if (!u[powOfFace(s.v[j], ps.level_face)]) ++miss;
            if (miss <= w) ++c;
        }
        return c;
    }
    if (maxOpp < 6) return 0;
    if (t == 6) {
        int c = 0;
        for (int i = 10; i < 20; ++i) {
            const SeqDef &s = RUNS.s[i];
            if (s.top <= r) continue;
            int miss = 0;
            for (int j = 0; j < 3; ++j) miss += imax(0, 2 - u[powOfFace(s.v[j], ps.level_face)]);
            if (miss <= w) ++c;
        }
        return c;
    }
    if (t == 7) {
        int c = 0;
        for (int i = 20; i < 31; ++i) {
            const SeqDef &s = RUNS.s[i];
            if (s.top <= r) continue;
            int miss = 0;
            for (int j = 0; j < 2; ++j) miss += imax(0, 3 - u[powOfFace(s.v[j], ps.level_face)]);
            if (miss <= w) ++c;
        }
        return c;
    }
    return 0;
}

static inline bool isNonBombBoss(Move m, const PublicStats &ps) {
    if (!m.t || m.t >= 20) return false;
    return countHigherNonBomb(m.t, m.r, ps) == 0;
}

static inline float staticControl(Move m) {
    if (m.t >= 20) return 0.92f + 0.04f * (m.t >= 30);
    if (m.t == 7) return 0.77f + 0.018f * m.r;
    if (m.t == 6) return 0.59f + 0.031f * m.r;
    if (m.t == 5) return 0.24f + 0.055f * m.r;
    if (m.t == 4 || m.t == 3) return 0.18f + 0.061f * m.r;
    if (m.t == 2) return 0.03f + 0.055f * m.r;
    return m.r < 9 ? 0.025f * m.r : 0.25f + 0.145f * (m.r - 9);
}

static inline void evalControl(Move m, const PublicStats &ps, float &ctrl, bool &nonBombBoss, bool &hardWin) {
    if (!m.t) {
        ctrl = 0.0f;
        nonBombBoss = false;
        hardWin = false;
        return;
    }
    if (m.t >= 20) {
        nonBombBoss = false;
        if (m.t == 100 || ps.max_opp < 4 || ps.opp_max_bt == 0) {
            ctrl = 1.0f;
            hardWin = true;
            return;
        }
        bool beaten = (ps.opp_max_bt > m.t) || (ps.opp_max_bt == m.t && ps.opp_max_br > m.r);
        ctrl = beaten ? (0.93f + 0.03f * (m.t >= 30)) : 1.0f;
        hardWin = !beaten;
        return;
    }
    int higher = countHigherNonBomb(m.t, m.r, ps);
    nonBombBoss = (higher == 0);
    bool oppBomb = (ps.max_opp >= 4 && ps.opp_max_bt > 0);
    hardWin = nonBombBoss && !oppBomb;
    if (nonBombBoss) {
        ctrl = oppBomb ? 0.92f : 1.0f;
        return;
    }
    float sc = staticControl(m);
    float prob;
    if (m.t == 1) {
        float denom = static_cast<float>(imax(1, ps.total_unseen));
        float ratio = static_cast<float>(higher) / denom;
        int k = imin(ps.max_opp, 10);
        float miss = fastPow(fclamp(1.0f - ratio, 0.0f, 1.0f), k);
        prob = 0.25f * sc + 0.75f * miss;
    } else if (m.t == 2) {
        prob = 0.35f * sc + 0.65f / (1.0f + 0.42f * static_cast<float>(higher));
    } else if (m.t == 3 || m.t == 4) {
        prob = 0.30f * sc + 0.70f / (1.0f + 0.36f * static_cast<float>(higher));
    } else {
        prob = 0.25f * sc + 0.75f / (1.0f + 0.30f * static_cast<float>(higher));
    }
    ctrl = fclamp(prob, 0.0f, 0.99f);
}

// ============================================================================
// Hand & Learnable Dynamic-Boss-Aware Bitmask Partitioner (w[0..23])
// ============================================================================

struct Hand {
    const float *w;
    Mask rank[16];     // power-indexed (0..12 nat, 13 SJ, 14 BJ, 15 wild)
    Mask faceMask[13]; // natural face-indexed (0..12 = 3..2), excluding wildSlot
    Mask suit[4];      // natural suit-indexed, excluding wildSlot
    Mask all;
    int slot[27];
    int levelFace;
    uint32_t liveRuns;
    uint16_t liveFlush[4];
    bool hasAnyFlush;
    int serial;
    PlanCell cache[PLAN_CACHE_SIZE];

    void setup(const int *v, int n, int lf = 12) {
        memset(rank, 0, sizeof(rank));
        memset(faceMask, 0, sizeof(faceMask));
        memset(suit, 0, sizeof(suit));
        all = (n >= 32) ? 0xFFFFFFFFu : ((1u << n) - 1u);
        levelFace = lf;
        int ws = wildSlotForLevel(lf);
        liveRuns = 0u;
        memset(liveFlush, 0, sizeof(liveFlush));
        hasAnyFlush = false;
        ++serial;
        for (int i = 0; i < n; ++i) {
            int c = v[i];
            slot[i] = c;
            rank[rankOfSlot(c, lf)] |= (1u << i);
            if (c < 52 && c != ws) {
                faceMask[c >> 2] |= (1u << i);
                suit[c & 3] |= (1u << i);
            }
        }
        if (n < 5) return;
        Mask wmask = rank[15];
        int wc = popcnt(wmask);
        uint16_t m1 = 0, m2 = 0, m3 = 0;
        for (int r = 0; r < 13; ++r) {
            int k = popcnt(faceMask[r]);
            if (k >= 1) {
                uint16_t bit = static_cast<uint16_t>(1u << r);
                m1 |= bit;
                if (k >= 2) m2 |= bit;
                if (k >= 3) m3 |= bit;
            }
        }
        for (int i = 0; i < 31; ++i) {
            uint16_t rm = RUN_MASK.m[i];
            if (i < 10) {
                if (popcnt(m1 & rm) + wc < 5) continue;
            } else if (i < 20) {
                if (popcnt(m2 & rm) * 2 + popcnt((m1 ^ m2) & rm) + wc < 6) continue;
            } else {
                if (popcnt(m3 & rm) + popcnt(m2 & rm) + popcnt(m1 & rm) + wc < 6) continue;
            }
            if (matchRun(all, RUNS.s[i], wmask)) liveRuns |= (1u << i);
        }
        uint32_t liveStraights = liveRuns & 0x3FFu;
        if (!liveStraights) return;
        for (int si = 0; si < 4; ++si) {
            Mask q = suit[si];
            if (popcnt(q) + wc < 5) continue;
            uint16_t sm = 0;
            for (Mask b = q; b; b &= (b - 1u)) {
                sm |= static_cast<uint16_t>(1u << (slot[ctz(b)] >> 2));
            }
            for (uint32_t ls = liveStraights; ls; ls &= (ls - 1u)) {
                int i = ctz(ls);
                if (popcnt(sm & RUN_MASK.m[i]) + wc < 5) continue;
                if (matchRun(q, RUNS.s[i], wmask)) {
                    liveFlush[si] |= static_cast<uint16_t>(1u << i);
                }
            }
            if (liveFlush[si]) hasAnyFlush = true;
        }
    }

    inline Mask matchRun(Mask bits, const SeqDef &s, Mask wild) const {
        int wc = popcnt(wild);
        int need = 0;
        Mask chosen = 0;
        for (int j = 0; j < s.n; ++j) {
            Mask b = faceMask[s.v[j]] & bits;
            Mask g = (s.k == 1) ? lsb(b) : takeFirst(b, s.k);
            chosen |= g;
            need += s.k - popcnt(g);
            if (need > wc) return 0;
        }
        return chosen | takeFirst(wild, need);
    }

    // Exact parity with guandan-trainer/backend/rules.py::PatternRecognizer.get_legal_moves
    // (including A-5/2-6 straights & SFs, tw+pw<=1 in TRIPLET_PAIR, no wild+joker pair, no joker kicker).
    void generate(Mask bits, Move top, MoveList &out, bool allSingles = false, bool pruneKickers = false) const {
        out.n = 0;
        Mask wmask = rank[15] & bits;
        int wc = popcnt(wmask);
        int n = popcnt(bits);
        int t = top.t;
        if (t) out.add(0, 0, 0);
        if (t == 100) return;

        Mask jokers = (rank[13] | rank[14]) & bits;
        if (n >= 4 && popcnt(jokers) == 4) {
            out.add(jokers, 100, 15);
        }

        Mask pairs[15] = {};
        Mask triples[13] = {};
        for (int r = 0; r < 15; ++r) {
            Mask m = bits & rank[r];
            if (!m) continue;
            int k = popcnt(m);
            if (r < 13 && k + wc >= 4) {
                int jmin = imax(0, 4 - k);
                for (int j = jmin; j <= wc; ++j) {
                    Move z = {m | takeFirst(wmask, j), bombTypeForLen(k + j), r};
                    if (z.beats(top)) out.add(z.bits, z.t, z.r);
                }
            }
            if (!t || (t == 1 && r > top.r)) {
                if (allSingles) {
                    for (Mask b = m; b; b &= (b - 1u)) out.add(lsb(b), 1, r);
                } else {
                    out.add(lsb(m), 1, r);
                }
            }
            if (t > 4 || t == 1) continue;
            if (k >= 2 || (wc && r < 13)) {
                pairs[r] = (k >= 2) ? takeFirst(m, 2) : (m | lsb(wmask));
                if (!t || (t == 2 && r > top.r)) out.add(pairs[r], 2, r);
            }
            if (r < 13 && (k >= 3 || (k == 2 && wc))) {
                triples[r] = (k >= 3) ? takeFirst(m, 3) : (m | lsb(wmask));
                if (!t || (t == 3 && r > top.r)) out.add(triples[r], 3, r);
            }
        }
        if (wc && (!t || (t == 1 && 12 > top.r))) {
            out.add(lsb(wmask), 1, 12);
            if (allSingles && wc == 2) {
                out.add(wmask ^ lsb(wmask), 1, 12);
            }
        }
        if (n < 5) return;
        if (!t || t == 4) {
            int rstart = t ? (top.r + 1) : 0;
            if (pruneKickers && n > 8) {
                int candP[3], ncp = 0;
                int pcnt[13] = {};
                for (int p = 0; p < 13; ++p) {
                    if (pairs[p]) pcnt[p] = popcnt(bits & rank[p]);
                }
                for (int p = 0; p < 13 && ncp < 3; ++p) {
                    if (pairs[p] && pcnt[p] == 2) candP[ncp++] = p;
                }
                if (ncp < 2) {
                    for (int p = 0; p < 13 && ncp < 3; ++p) {
                        if (pairs[p] && pcnt[p] == 3) candP[ncp++] = p;
                    }
                }
                if (ncp < 2) {
                    for (int p = 0; p < 13 && ncp < 3; ++p) {
                        if (pairs[p] && pcnt[p] == 1) candP[ncp++] = p;
                    }
                }
                for (int r = rstart; r < 13; ++r) {
                    if (!triples[r]) continue;
                    for (int ci = 0; ci < ncp; ++ci) {
                        int p = candP[ci];
                        if (pairs[p] && !(triples[r] & pairs[p])) {
                            out.add(triples[r] | pairs[p], 4, r);
                        }
                    }
                }
            } else {
                for (int r = rstart; r < 13; ++r) {
                    if (!triples[r]) continue;
                    for (int p = 0; p < 13; ++p) {
                        // Disallow overlapping wild (enforces tw + pw <= 1 just like rules.py)
                        if (pairs[p] && !(triples[r] & pairs[p])) {
                            out.add(triples[r] | pairs[p], 4, r);
                        }
                    }
                }
            }
        }
        if (t > 30) return;
        if (liveRuns && (!t || t == 5 || t == 6 || t == 7)) {
            uint32_t rangeMask = (t == 5) ? 0x3FFu
                               : (t == 6) ? (0x3FFu << 10)
                               : (t == 7) ? (0x7FFu << 20)
                               : 0x7FFFFFFFu;
            for (uint32_t can = liveRuns & rangeMask; can; can &= (can - 1u)) {
                int i = ctz(can);
                const SeqDef &s = RUNS.s[i];
                if (t && s.top <= top.r) continue;
                Mask m = matchRun(bits, s, wmask);
                if (m) out.add(m, s.t, s.top);
            }
        }
        if (hasAnyFlush) {
            int fstart = (t == 30) ? imax(0, top.r - 1) : 0;
            if (fstart < 10) {
                uint32_t fRange = 0x3FFu & (~0u << fstart);
                for (int si = 0; si < 4; ++si) {
                    uint32_t can = static_cast<uint32_t>(liveFlush[si]) & fRange;
                    if (!can) continue;
                    Mask q = suit[si] & bits;
                    if (popcnt(q) + wc < 5) continue;
                    for (; can; can &= (can - 1u)) {
                        int i = ctz(can);
                        Mask m = matchRun(q, RUNS.s[i], wmask);
                        if (m) out.add(m, 30, i + 2);
                    }
                }
            }
        }
    }

    // Learnable group cost (lower = better hand residual).
    inline float groupCost(int k, int r) const {
        static constexpr float one[15] = {
            1.38f, 1.34f, 1.30f, 1.26f, 1.21f, 1.16f, 1.10f, 1.03f,
            0.95f, 0.85f, 0.74f, 0.59f, 0.30f, 0.12f, -0.07f
        };
        static constexpr float two[15] = {
            1.22f, 1.18f, 1.14f, 1.09f, 1.04f, 0.99f, 0.92f, 0.85f,
            0.76f, 0.66f, 0.53f, 0.35f, 0.10f, -0.08f, -0.18f
        };
        float rf = static_cast<float>(r) * (1.0f / 14.0f);
        if (k == 1) {
            float c = one[r] + w[0] + w[1] * rf;
            if (r >= 11) c += w[2] * static_cast<float>(r - 10) * 0.25f;
            if (r >= 6 && r <= 10) c += w[180];
            return c;
        }
        if (k == 2) {
            float c = two[r] + w[3] + w[4] * rf;
            if (r >= 11) c += w[5] * static_cast<float>(r - 10) * 0.25f;
            if (r >= 6 && r <= 10) c += w[181];
            return c;
        }
        if (k == 3) {
            return (0.99f - 0.041f * r - 0.026f * imax(r - 7, 0)) + w[6] + w[7] * rf;
        }
        float c = (-0.29f - 0.014f * r - 0.115f * imin(3, k - 4)) + w[8] + w[9] * rf + w[10] * static_cast<float>(imin(3, k - 4));
        if (k >= 5) c += w[183];
        return c;
    }

    inline float runCost(int t, int r) const {
        float rf = static_cast<float>(r) * (1.0f / 11.0f);
        if (t == 30) return (-0.61f - 0.011f * r) + w[11] + w[12] * rf + w[183];
        if (t == 7)  return (0.48f - 0.027f * r) + w[13];
        if (t == 6)  return (0.68f - 0.033f * r) + w[14];
        return (1.01f - 0.039f * r) + w[15] + w[16] * rf;
    }

    inline float moveCost(Move z) const {
        if (!z.t) return 0.0f;
        if (z.t == 100) return -0.85f + w[21];
        if (z.t == 30 || (z.t >= 5 && z.t <= 7)) return runCost(z.t, z.r);
        return groupCost(z.t == 4 ? 3 : popcnt(z.bits), z.r);
    }

    inline float turnWeight() const {
        return fclamp(0.21f + w[17] * 0.15f, 0.03f, 0.55f);
    }

    inline void consider(Plan &a, Plan b) const {
        float tw = turnWeight();
        if (b.cost + tw * b.turns < a.cost + tw * a.turns) a = b;
    }

    inline Plan simpleFromCnt(const uint8_t baseCnt[15], bool hasKingBomb, int add1 = -1, int add2 = -1) const {
        Plan p = {0.0f, 0, 0};
        int pairs[13], np = 0, nt = 0;
        for (int r = 0; r < 15; ++r) {
            int k = baseCnt[r] + (r == add1) + (r == add2);
            if (!k) continue;
            ++p.turns;
            p.cost += groupCost(k, r);
            if (k >= 4) ++p.powers;
            else if (k == 3) ++nt;
            else if (k == 2 && r < 13) pairs[np++] = r;
        }
        int match = imin(nt, np);
        float kickAdj = 0.025f + w[19] * 0.25f;
        for (int i = 0; i < match; ++i) {
            // Avoid blindly sacrificing AA/22 pairs if kickAdj makes keeping them better
            float savings = groupCost(2, pairs[i]) - kickAdj;
            if (savings > 0.0f || pairs[i] < 11) {
                p.cost -= savings;
                --p.turns;
            }
        }
        if (hasKingBomb) {
            --p.turns;
            ++p.powers;
            p.cost -= (0.59f + w[20] * 0.35f);
        }
        if (p.powers == 0 && nt == 0 && w[182] != 0.0f) {
            int lowSingles = 0;
            for (int r = 0; r < 6; ++r) {
                int k = baseCnt[r] + (r == add1) + (r == add2);
                if (k == 1) ++lowSingles;
            }
            if (lowSingles >= 2) p.cost += w[182] * static_cast<float>(lowSingles - 1) * 0.25f;
        }
        return p;
    }

    Plan byRank(Mask bits) const {
        uint8_t cnt[15];
        uint8_t act[13];
        int na = 0;
        for (int r = 0; r < 15; ++r) {
            uint8_t k = static_cast<uint8_t>(popcnt(rank[r] & bits));
            cnt[r] = k;
            if (r < 13 && k) act[na++] = static_cast<uint8_t>(r);
        }
        bool hasKingBomb = (cnt[13] == 2 && cnt[14] == 2);
        int wc = popcnt(rank[15] & bits);
        Plan best = simpleFromCnt(cnt, hasKingBomb);
        if (!wc) return best;
        float wildVal = 0.24f + w[18] * 0.20f;
        best.turns += wc;
        best.cost += wildVal * wc;
        int n = popcnt(bits);
        for (int ai = 0; ai < na; ++ai) {
            int i = act[ai];
            Plan q = simpleFromCnt(cnt, hasKingBomb, i);
            if (wc == 2) {
                ++q.turns;
                q.cost += wildVal;
                for (int aj = ai; aj < na; ++aj) {
                    int j = act[aj];
                    if (i == j && cnt[i] < 2) continue;
                    Plan a = simpleFromCnt(cnt, hasKingBomb, i, j);
                    // Trainer disallows spending both wilds on a 5-card full house
                    if (n == 5 && a.turns == 1 && !a.powers) continue;
                    consider(best, a);
                }
            }
            consider(best, q);
        }
        return best;
    }

    Plan plan(Mask bits) {
        if (!bits) return {0.0f, 0, 0};
        PlanCell &c = cache[(bits * 2654435761u) >> (32 - 13)];
        if (c.bits == bits && c.serial == serial) return c.p;

        int n = popcnt(bits);
        Plan best = byRank(bits);
        if (n >= 5 && (liveRuns || hasAnyFlush)) {
            Mask wmask = bits & rank[15];
            int wc = popcnt(wmask);
            // Straight Flushes (only pre-verified live flushes)
            if (hasAnyFlush) {
                for (int si = 0; si < 4; ++si) {
                    uint32_t alive = liveFlush[si];
                    if (!alive) continue;
                    Mask q = suit[si] & bits;
                    if (popcnt(q) + wc < 5) continue;
                    for (; alive; alive &= (alive - 1u)) {
                        int i = ctz(alive);
                        Mask m = matchRun(q, RUNS.s[i], wmask);
                        if (!m) continue;
                        Plan p = plan(bits ^ m);
                        p.cost += runCost(30, i + 2);
                        ++p.turns;
                        ++p.powers;
                        consider(best, p);
                    }
                }
            }
            // Ordinary sequences (only pre-verified live runs)
            uint32_t runMask = liveRuns & ((n == 5) ? 0x3FFu : 0x7FFFFFFFu);
            for (; runMask; runMask &= (runMask - 1u)) {
                int i = ctz(runMask);
                const SeqDef &s = RUNS.s[i];
                Mask m = matchRun(bits, s, wmask);
                if (!m) continue;
                if (n > 10) {
                    bool splitBomb = false;
                    int loose = 0;
                    for (int j = 0; j < s.n; ++j) {
                        int k = popcnt(bits & faceMask[s.v[j]]);
                        if (k >= 4) { splitBomb = true; break; }
                        if (k > 0 && k <= s.k) ++loose;
                    }
                    if (splitBomb || loose < (s.k == 1 ? 2 : 1)) continue;
                }
                Plan p = plan(bits ^ m);
                p.cost += runCost(s.t, s.top);
                ++p.turns;
                consider(best, p);
            }
        }
        c = {bits, serial, best};
        return best;
    }

    // Dynamic boss-rank bonus adjustment using strictly public unseen counts.
    inline float dynamicBossAdj(Mask bits, const PublicStats &ps) const {
        float adj = 0.0f;
        if (ps.top_single >= 0) {
            if (ps.top_single < 13) {
                int bossSingles = 0;
                for (int r = ps.top_single; r <= 14; ++r) {
                    if (popcnt(bits & rank[r]) == 1) ++bossSingles;
                }
                if (bossSingles >= 1) adj -= 0.14f + w[22] * 0.15f;
                if (bossSingles >= 2) adj -= w[177] * 0.15f;
            } else if (ps.top_single == 13) {
                int bossSingles = 0;
                for (int r = 13; r <= 14; ++r) {
                    if (popcnt(bits & rank[r]) == 1) ++bossSingles;
                }
                if (bossSingles >= 1) adj -= w[176] * 0.15f;
                if (bossSingles >= 2) adj -= w[177] * 0.15f;
            }
        }
        if (ps.top_pair >= 0 && ps.top_pair <= 13) {
            int bossPairs = 0;
            for (int r = ps.top_pair; r <= 14; ++r) {
                if (popcnt(bits & rank[r]) == 2) ++bossPairs;
            }
            if (ps.top_pair < 13 && bossPairs >= 1) adj -= 0.12f + w[23] * 0.15f;
            if (bossPairs >= 2) adj -= w[178] * 0.15f;
        }
        if (ps.top_triple >= 0 && ps.top_triple < 13) {
            for (int r = ps.top_triple; r < 13; ++r) {
                if (popcnt(bits & rank[r]) == 3) {
                    adj -= w[179] * 0.15f;
                    break;
                }
            }
        }
        return adj;
    }
};

// ============================================================================
// Board with Public Incremental Card Counting (zero hidden-hand leakage!)
// ============================================================================

struct Board {
    Mask hand[4];
    Move top;
    int player, owner, passes;
    int firstOut, secondOut, thirdOut, scale;
    int levelFace;            // 0..12 (0..11=3..A, 12=2)
    uint8_t unplayed[16];     // Public counts of all cards not yet played (power-indexed)
    uint8_t unplayed_sr[52];  // Exact public counts (0..2) of natural suit-rank (s*13 + face), excl. wildSlot

    inline int next(int p) const {
        do { p = (p + 1) & 3; } while (!hand[p]);
        return p;
    }
    inline int total() const {
        return popcnt(hand[0]) + popcnt(hand[1]) + popcnt(hand[2]) + popcnt(hand[3]);
    }
    inline bool over() const {
        return thirdOut >= 0 || (secondOut >= 0 && !((firstOut ^ secondOut) & 1));
    }

    inline void push(const Hand &hh, Move m) {
        if (m.t) {
            int ws = wildSlotForLevel(levelFace);
            Mask b = m.bits;
            while (b) {
                Mask lo = lsb(b);
                int idx = ctz(lo);
                int c = hh.slot[idx];
                int r = rankOfSlot(c, levelFace);
                if (unplayed[r] > 0) --unplayed[r];
                if (c < 52 && c != ws) {
                    int sr = (c & 3) * 13 + (c >> 2);
                    if (unplayed_sr[sr] > 0) --unplayed_sr[sr];
                }
                b ^= lo;
            }
            hand[player] ^= m.bits;
            if (!hand[player]) {
                if (firstOut < 0) firstOut = player;
                else if (secondOut < 0) secondOut = player;
                else thirdOut = player;
            }
            int mul = typeMult(m.t);
            if (mul > 1) scale = imin(32, scale * mul);
            owner = player;
            top = m;
            passes = 0;
        } else {
            int needed = (hand[0] != 0) + (hand[1] != 0) + (hand[2] != 0) + (hand[3] != 0) - (hand[owner] != 0);
            if (++passes >= needed) {
                player = hand[owner] ? owner : (owner ^ 2);
                owner = -1;
                top = {0, 0, 0};
                passes = 0;
                return;
            }
        }
        player = next(player);
    }

    inline void computePublicStats(int p, const Hand &hh, int maxOpp, PublicStats &ps, bool needSrMask = false) const {
        int tot = 0;
        for (int r = 0; r < 16; ++r) {
            int mine = popcnt(hh.rank[r] & hand[p]);
            int u = static_cast<int>(unplayed[r]) - mine;
            if (u < 0) u = 0;
            ps.unseen[r] = u;
            tot += u;
        }
        ps.total_unseen = tot;
        ps.max_opp = maxOpp;
        ps.level_face = levelFace;
        int w = ps.unseen[15];

        // O(15) precomputed suffix counts for single/pair non-bomb lookups
        int suf = 0;
        int pairSuf = 0;
        for (int r = 14; r >= 0; --r) {
            ps.higher_single[r] = static_cast<uint8_t>(suf + (r < 12 ? w : 0));
            ps.higher_pair[r] = static_cast<uint8_t>(pairSuf);
            suf += ps.unseen[r];
            if (ps.unseen[r] + (r < 13 ? w : 0) >= 2) ++pairSuf;
        }

        ps.top_single = -1;
        for (int r = 14; r >= 0; --r) {
            if (ps.unseen[r] > 0 || (r == 12 && w > 0)) { ps.top_single = r; break; }
        }
        ps.top_pair = -1;
        if (maxOpp >= 2) {
            for (int r = 14; r >= 0; --r) {
                int avail = ps.unseen[r] + (r < 13 ? w : 0);
                if (avail >= 2) { ps.top_pair = r; break; }
            }
        }
        ps.top_triple = -1;
        if (maxOpp >= 3) {
            int wu = imin(1, w);
            for (int r = 12; r >= 0; --r) {
                if (ps.unseen[r] + wu >= 3) { ps.top_triple = r; break; }
            }
        }

        ps.opp_max_bt = 0;
        ps.opp_max_br = -1;
        ps.opp_can_sf = false;
        ps.opp_sr_mask = 0ULL;
        if (maxOpp >= 4) {
            if (ps.unseen[13] >= 2 && ps.unseen[14] >= 2) {
                ps.opp_max_bt = 100;
                ps.opp_max_br = 15;
            } else {
                for (int r = 0; r < 13; ++r) {
                    int sz = imin(maxOpp, ps.unseen[r] + w);
                    if (sz >= 4) {
                        int bt = bombTypeForLen(sz);
                        if (bt > ps.opp_max_bt || (bt == ps.opp_max_bt && r > ps.opp_max_br)) {
                            ps.opp_max_bt = bt;
                            ps.opp_max_br = r;
                        }
                    }
                }
                if (maxOpp >= 5 && (needSrMask || ps.opp_max_bt < 30)) {
                    uint8_t mineSr[52] = {};
                    for (int si = 0; si < 4; ++si) {
                        Mask bm = hh.suit[si] & hand[p];
                        int base = si * 13;
                        while (bm) {
                            Mask lo = lsb(bm);
                            ++mineSr[base + (hh.slot[ctz(lo)] >> 2)];
                            bm ^= lo;
                        }
                    }
                    uint64_t oppSr = 0ULL;
                    for (int idx = 0; idx < 52; ++idx) {
                        if (static_cast<int>(unplayed_sr[idx]) > static_cast<int>(mineSr[idx])) {
                            oppSr |= (1ULL << idx);
                        }
                    }
                    ps.opp_sr_mask = oppSr;
                    if (oppSr) {
                        // Exact per-seat public suit-rank mask for potential opponent SF
                        for (int s = 0; s < 4 && !ps.opp_can_sf; ++s) {
                            uint32_t sm = static_cast<uint32_t>((oppSr >> (s * 13)) & 0x1FFFu);
                            if (popcnt(sm) + w < 5) continue;
                            for (int i = 9; i >= 0; --i) {
                                if (popcnt(sm & RUN_MASK.m[i]) + w >= 5) {
                                    ps.opp_can_sf = true;
                                    int topR = i + 2;
                                    if (30 > ps.opp_max_bt || (30 == ps.opp_max_bt && topR > ps.opp_max_br)) {
                                        ps.opp_max_bt = 30;
                                        ps.opp_max_br = topR;
                                    }
                                    break;
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    inline float payoff() const {
        int base = 3;
        if ((firstOut ^ secondOut) & 1) {
            base = ((firstOut ^ thirdOut) & 1) ? 1 : 2;
        }
        int chips = imin(24, base * scale);
        float val = 1.00f + 0.07f * base + 0.015f * imin(8, base * scale) + 0.003f * chips;
        return (firstOut & 1) ? -val : val;
    }
};

struct Option {
    Move m;
    float value;
    int original;
};

static inline bool canFinishWith(Move m, int n) {
    return n == popcnt(m.bits) && m.t < 20;
}

static inline bool dynamicLeaderSafe(Move m, int partner, int a, int b, const PublicStats &ps) {
    if (!partner || partner <= 3 || m.t >= 20) return true;
    if (isNonBombBoss(m, ps) && !(a && canFinishWith(m, a)) && !(b && canFinishWith(m, b))) return true;
    if (m.r >= 11 && !canFinishWith(m, a) && !canFinishWith(m, b)) return true;
    return false;
}

// ============================================================================
// Rich 240-Parameter Linear Policy + Optional 512-Param Factored Residual MLP
// ============================================================================

static inline void extractStateFeats(
    bool lead, bool team, bool mateGone, bool winningFirst, bool losing,
    int n, int partner, int a, int b, const Plan &old, int oldRace,
    int ownerLeft, bool lastIsNextOpp, const PublicStats &ps, float outS[MLP_STATE_DIM]
) {
    outS[0] = lead ? 1.0f : 0.0f;
    outS[1] = team ? 1.0f : 0.0f;
    outS[2] = mateGone ? 1.0f : 0.0f;
    outS[3] = winningFirst ? 1.0f : 0.0f;
    outS[4] = losing ? 1.0f : 0.0f;
    outS[5] = static_cast<float>(n) * (1.0f / 27.0f);
    outS[6] = static_cast<float>(partner) * (1.0f / 27.0f);
    outS[7] = static_cast<float>(a) * (1.0f / 27.0f);
    outS[8] = static_cast<float>(b) * (1.0f / 27.0f);
    outS[9] = static_cast<float>(old.turns) * (1.0f / 12.0f);
    outS[10] = static_cast<float>(old.powers) * 0.25f;
    outS[11] = static_cast<float>(oldRace) * 0.1f;
    outS[12] = lead ? 0.0f : static_cast<float>(ownerLeft) * (1.0f / 27.0f);
    outS[13] = lastIsNextOpp ? 1.0f : 0.0f;
    outS[14] = static_cast<float>(ps.opp_max_bt) * 0.01f;
    outS[15] = static_cast<float>(ps.unseen[15]) * 0.5f;
}

static inline void extractMoveFeats(
    bool isPass, bool power, int size, int r, float ctrl, float loss,
    bool nonBombBoss, bool hardWin, bool lastOne, int restRace, int restPowers,
    int wildUsed, int partner, int a, int b, float outM[MLP_MOVE_DIM]
) {
    outM[0] = isPass ? 1.0f : 0.0f;
    outM[1] = power ? 1.0f : 0.0f;
    outM[2] = isPass ? 0.0f : static_cast<float>(size) * (1.0f / 6.0f);
    outM[3] = isPass ? 0.0f : static_cast<float>(r) * (1.0f / 14.0f);
    outM[4] = isPass ? 0.0f : ctrl;
    outM[5] = isPass ? 0.0f : loss * (1.0f / 3.0f);
    outM[6] = nonBombBoss ? 1.0f : 0.0f;
    outM[7] = hardWin ? 1.0f : 0.0f;
    outM[8] = lastOne ? 1.0f : 0.0f;
    outM[9] = static_cast<float>(restRace) * 0.1f;
    outM[10] = static_cast<float>(restPowers) * 0.25f;
    outM[11] = static_cast<float>(wildUsed) * 0.5f;
    outM[12] = (!isPass && !power && partner > 0 && partner <= 6 && size == partner) ? 1.0f : 0.0f;
    outM[13] = (!isPass && !power && (size == a || size == b)) ? 1.0f : 0.0f;
}

static inline float evalMlpFromPrecomp(const float *w, const float hState[MLP_HIDDEN], const float M[MLP_MOVE_DIM]) {
    float acc = 0.0f;
    const float *Wm = w + MLP_WM_OFF;
    const float *vo = w + MLP_VO_OFF;
    for (int hi = 0; hi < MLP_HIDDEN; ++hi) {
        const float *row = Wm + hi * MLP_MOVE_DIM;
        float z = hState[hi];
        for (int mi = 0; mi < MLP_MOVE_DIM; ++mi) z += row[mi] * M[mi];
        acc += vo[hi] * tanhf(z);
    }
    return acc;
}

static int order(Hand &h, const Board &s, MoveList &moves, Option *out, bool root,
                 float *outState = nullptr, float *outMoves = nullptr) {
    int p = s.player;
    int mate = p ^ 2;
    int partner = popcnt(s.hand[mate]);
    int a = popcnt(s.hand[(p + 1) & 3]); // next_opp
    int b = popcnt(s.hand[(p + 3) & 3]); // prev_opp
    int danger = imin(posSmall(a), posSmall(b));
    int maxOpp = imax(a, b);
    int activeOpp = (a > 0) + (b > 0);
    Mask hand = s.hand[p];
    int n = popcnt(hand);
    int nextSeat = s.next(p);
    bool lead = (s.top.t == 0);
    bool team = (!lead && s.owner == mate);
    bool mateGone = (partner == 0);
    bool losing = (s.firstOut >= 0 && ((s.firstOut ^ p) & 1));
    bool winningFirst = (s.firstOut >= 0 && !((s.firstOut ^ p) & 1));
    int ownerLeft = lead ? 99 : popcnt(s.hand[s.owner]);
    bool lastIsNextOpp = (!lead && !team && s.owner == ((p + 1) & 3));
    bool closeMate = (partner > 0 && partner <= 5);
    bool lastChance = (!team && !lead && (ownerLeft <= 2 || (ownerLeft <= 5 && danger <= 4)));
    bool threat = (!lead && !team && ownerLeft <= 6);

    if (moves.n == 1) {
        out[0] = {moves.a[0], 0.0f, 0};
        return 1;
    }

    // Immediate finish-in-1 (respecting multiplier sign!)
    int k = 0;
    for (int i = 0; i < moves.n; ++i) {
        Move m = moves.a[i];
        if (m.bits == hand) {
            float v = 100.0f + (losing ? -1.0f : 1.0f) * typeMult(m.t) + 0.001f * m.t + 0.00001f * m.r;
            if (!k || out[0].value < v) out[0] = {m, v, i};
            k = 1;
        }
    }
    if (k) return 1;

    PublicStats ps;
    s.computePublicStats(p, h, maxOpp, ps);

    Plan old = h.plan(hand);
    int oldRace = imax(0, old.turns - old.powers);
    float oldAdj = old.cost + h.dynamicBossAdj(hand, ps);
    bool runner = (partner == 0 || n + 3 < partner || old.turns <= 4);
    bool isRunner = (!mateGone && n + 4 <= partner);
    bool isSupport = (!mateGone && partner + 4 <= n);
    bool safeMateLead = (!lead && team && dynamicLeaderSafe(s.top, partner, a, b, ps));
    float hurry = lastChance ? 1.0f : (threat ? 0.66f : (danger <= 5 ? 0.48f : 0.0f));
    float tw = h.turnWeight();
    float best = -1e9f;
    Mask wmask = hand & h.rank[15];
    const float *w = h.w;

    bool hasMlp = false;
    for (int hi = 0; hi < MLP_HIDDEN; ++hi) {
        if (w[MLP_VO_OFF + hi] != 0.0f) { hasMlp = true; break; }
    }
    float stateF[MLP_STATE_DIM];
    float hState[MLP_HIDDEN];
    bool needState = hasMlp || (outState != nullptr);
    if (needState) {
        extractStateFeats(lead, team, mateGone, winningFirst, losing,
                          n, partner, a, b, old, oldRace, ownerLeft, lastIsNextOpp, ps, stateF);
        if (outState) memcpy(outState, stateF, sizeof(stateF));
        if (hasMlp) {
            const float *Ws = w + MLP_WS_OFF;
            const float *bh = w + MLP_BH_OFF;
            for (int hi = 0; hi < MLP_HIDDEN; ++hi) {
                const float *row = Ws + hi * MLP_STATE_DIM;
                float z = bh[hi];
                for (int si = 0; si < MLP_STATE_DIM; ++si) z += row[si] * stateF[si];
                hState[hi] = z;
            }
        }
    }

    for (int i = 0; i < moves.n; ++i) {
        Move m = moves.a[i];
        if (!m.t) {
            float pval = 0.0f;
            if (!team && !lead) {
                pval += w[104] * (lastIsNextOpp ? 1.0f : -1.0f);
                if (ownerLeft <= 4) pval += w[105];
                if (winningFirst && ownerLeft <= 6) pval += w[133];
                if (losing && ownerLeft <= 5) pval += w[149];
                if (s.passes >= 1 && ownerLeft <= 6) pval += w[167];
                // v4 rich PASS features: w[184..195]
                if (old.powers >= 1 && ownerLeft > 4) pval += w[184];
                if (s.top.t >= 20) pval += w[185];
                if (s.top.t <= 2 && s.top.r >= 11 && n >= 12) pval += w[186];
                if (nextSeat == mate && partner > 0 && partner <= 6) pval += w[187];
                if (nextSeat != mate && popcnt(s.hand[nextSeat]) >= 10) pval += w[188];
                if (!lastIsNextOpp && b > 0 && b <= 5) pval += w[189];
                if (oldRace <= 2 && !hurry) pval += w[194];
                if (s.top.t >= 5 && s.top.t <= 7 && !hurry) pval += w[195];
            } else if (team) {
                if (mateGone) pval += w[106];
                else {
                    if (safeMateLead) pval += w[190];
                    else pval += w[191];
                    if (partner <= 5) pval += w[192];
                    if (partner >= 10 && isRunner) pval += w[193];
                }
            }
            if (hasMlp || outMoves) {
                float mf[MLP_MOVE_DIM];
                extractMoveFeats(true, false, 0, 0, 0.0f, 0.0f, false, false, false,
                                 oldRace, old.powers, 0, partner, a, b, mf);
                if (outMoves && root) memcpy(outMoves + i * MLP_MOVE_DIM, mf, sizeof(mf));
                if (hasMlp) pval += evalMlpFromPrecomp(w, hState, mf);
            }
            out[k++] = {m, pval, i};
            best = pval;
            continue;
        }
        int r = m.r, t = m.t;
        int size = popcnt(m.bits);
        bool power = (t >= 20);

        // In rollouts prune obviously awful teammate overrides / bomb-breaking openings
        if (!root && team && (partner <= 3 || s.top.t >= 20 || s.top.r >= 11)
            && !(a && canFinishWith(s.top, a)) && n > 7) {
            continue;
        }
        if (!root && n > 10 && t < 4 && r < 13 && popcnt(hand & h.rank[r]) >= 4 && !hurry) {
            continue;
        }

        Mask remMask = hand ^ m.bits;
        Plan rest = h.plan(remMask);
        int restRace = imax(0, rest.turns - rest.powers);
        float restAdj = rest.cost + h.dynamicBossAdj(remMask, ps);
        float loss = restAdj + h.moveCost(m) - oldAdj + tw * (rest.turns + 1 - old.turns);
        loss = fclamp(loss, 0.0f, 5.0f);

        bool lastOne = (rest.turns == 1);
        int left = n - size;
        float ctrl;
        bool nonBombBoss, hardWin;
        evalControl(m, ps, ctrl, nonBombBoss, hardWin);
        bool unstop = (rest.turns <= 3 && rest.turns - rest.powers <= 1);
        int wildUsed = popcnt(m.bits & wmask);
        float score = 0.0f;

        if (lead) {
            static constexpr float pref[8] = {0.0f, 0.06f, 0.17f, 0.26f, 0.58f, 0.39f, 0.60f, 0.84f};
            if (!power) {
                score = pref[t] + 0.54f * h.moveCost(m) + 0.02f * size;
                if (t <= 2 && r >= 12) score -= 0.23f;
                if (t == 5 && r <= 3) score -= 0.18f; // A-5 / 2-6 waste 2/A
                if (t == 1 && old.turns > 4 && old.turns - old.powers >= 3) score += 0.12f;
                if (t == 3 && r <= 6) score += 0.07f;
                if (t >= 5 && t <= 7) score += 0.26f;
                if ((t == 1 || t == 2) && rest.powers && r < 9) score += 0.20f;
                if (nonBombBoss && old.turns >= 4 && !lastOne) score -= 0.12f;
            } else {
                score = -0.61f - 0.07f * ctrl;
            }
            // Teammate feeding
            if (closeMate && !power && partner == size && r < 10 && (a != size || r >= 7)) {
                float feed = partner <= 2 ? 2.60f : (partner <= 3 ? 0.98f : 0.57f);
                score += feed * (1.0f - 0.067f * r) * ((!runner || old.turns > 2) ? 1.0f : 0.55f);
            }
            // Anti-opponent count avoidance
            if (danger <= 6 && !power) {
                if (size == a || size == b) {
                    float risk = size <= 2 ? 3.70f : (size == 3 ? 1.60f : 0.94f);
                    score -= risk * (1.0f - 0.96f * ctrl);
                }
                if (size > danger) score += 0.12f;
                if (size == a && t == 1 && r < 12) score -= 0.78f;
            }
            if (lastOne) {
                score += 0.70f + 1.25f * ctrl + (hardWin ? 0.45f : 0.0f);
                if (power) score += 1.18f;
                if (left == 1 && a == 1 && t == 1) score += 0.41f * ctrl;
            } else if (unstop && (power || hardWin)) {
                score += 1.85f;
            }
            if (power && losing && typeMult(t) > 1) score -= 1.25f;

            // Learnable lead residuals: w[24..55]
            score += w[power ? 31 : (23 + t)];
            if (power) {
                if (lastOne) score += w[32];
                if (hardWin) score += w[33];
                if (losing) score += w[34];
            } else {
                score += w[35] * ctrl + w[36] * loss;
                if (nonBombBoss) score += w[37];
                if (hardWin) score += w[38];
                if (lastOne) score += w[39] * ctrl + w[40] * (t >= 4);
                else {
                    if (t >= 5) score += w[41] * ctrl;
                    if (t <= 2) score += w[42] * ctrl;
                    if (t == 4) score += w[43] * ctrl;
                    if (n <= 10 && size >= 4) score += w[44];
                    if (n >= 16 && size >= 5) score += w[45];
                    if (t == 5 && r <= 3) score += w[46];
                }
                if (partner == size && size <= 2 && r < 10) score += w[47];
                if (partner == size && size >= 3 && size <= 5 && r < 10) score += w[48];
                if (a == size) score += w[49];
                if (b == size) score += w[50];
                if (a <= 2 && t == 1) score += w[51] * ctrl;
                if (b <= 2 && t == 1) score += w[52] * ctrl;
                if (runner) score += w[53] * (size >= 4 ? 1.0f : -0.25f);
                if (mateGone) score += w[54] * ctrl;
                if (unstop) score += w[55];
            }
        } else {
            // Following
            if (!power) {
                score = 0.83f * h.moveCost(m) + 0.28f * ctrl + 0.045f * size - 0.22f;
                if (t <= 2 && r >= 12) score -= 0.09f;
                if (r >= 13 && !hurry && n >= 10) score -= 0.14f;
                if (r < 10 && t <= 2 && !hurry) score += 0.15f;
                score += hurry * (0.35f + 1.35f * ctrl);
                if (nextSeat != mate && popcnt(s.hand[nextSeat]) == size && !team) {
                    score += 1.55f * (ctrl - 0.49f);
                    if (size == 1 && r >= 12) score += 0.35f;
                }
                if (lastOne) score += 0.96f + ctrl + (hardWin ? 0.35f : 0.0f);
                if (team) {
                    score -= 1.19f;
                    bool safeMate = dynamicLeaderSafe(s.top, partner, a, b, ps);
                    if (safeMate || mateGone) score -= 1.65f;
                    if (partner && partner <= 6) score -= 0.60f;
                    if (lastOne && partner > 5 && runner) score += 0.43f;
                    if (!lastOne && partner > 7 && size >= 5 && r <= 9 && runner) score += 0.59f;
                    if (a && canFinishWith(s.top, a) && a <= 2 && s.top.r < 11) score += 1.42f * ctrl;
                }
            } else {
                score = -1.04f + 0.13f * (old.powers - 1) + 0.14f * (old.turns <= 4)
                        - 0.03f * r - 0.15f * (t >= 30);
                if (lastOne) score += 3.70f;
                if (old.turns <= 3 && rest.powers > 0) score += 0.89f;
                if (!team) {
                    score += lastChance ? 2.94f : (threat ? 1.77f : (danger <= 5 ? 0.61f : 0.0f));
                    if (!ownerLeft && activeOpp == 1) score -= 0.90f;
                    if (!ownerLeft && danger < 6) score += 0.69f;
                    if (closeMate && !runner) score += 0.51f;
                    if (nextSeat != mate && canFinishWith(s.top, popcnt(s.hand[nextSeat]))) score += 1.11f;
                    if (s.top.t >= 20 && danger <= 8) score += 0.54f;
                } else {
                    score -= 2.80f;
                    if (a && canFinishWith(s.top, a) && a <= 2 && s.top.r < 11) score += 2.05f;
                }
                if (typeMult(t) > 1) {
                    score += losing ? -2.90f : (winningFirst ? 0.95f : 0.06f);
                }
            }

            // Learnable follow residuals: w[56..103]
            if (!power) {
                if (team) {
                    score += w[56] + w[57] * (size >= 3);
                    if (mateGone) score += w[58];
                    if (dynamicLeaderSafe(s.top, partner, a, b, ps)) score += w[59];
                    if (runner && s.top.r < 10) score += w[60];
                    if (a && a <= 4 && s.top.r < 12) score += w[61] * ctrl;
                    if (lastOne) score += w[62];
                } else {
                    score += w[63] + w[64] * ctrl + w[65] * (r >= 12) + w[66] * (r >= 13);
                    score += w[t == 1 ? 67 : (t == 2 ? 68 : (t == 3 || t == 4 ? 69 : 70))];
                    if (nonBombBoss) score += w[71];
                    if (hardWin) score += w[72];
                    if (n > 9) score += w[73] * hurry * ctrl;
                    if (lastOne) score += w[74];
                    if (unstop) score += w[75];
                    if (size >= 3 && n > 13) score += w[76] * ctrl;
                    if (nextSeat == mate) score += w[77] * ctrl;
                    if (lastIsNextOpp) score += w[78];
                    score += w[79] * loss;
                    if (n > 12) score += w[80] * ctrl;
                    else if (size <= 2) score += w[81] * ctrl;
                    if (danger <= 4) score += w[82] * ctrl;
                    if (left <= 4) score += w[83];
                    if (s.top.r <= 7 && r >= 12 && n >= 10 && !hurry) score += w[84]; // jump conservation
                    if (ownerLeft <= 5 && ownerLeft == size) score += w[85] * ctrl;
                    if (ps.max_opp >= 4 && ps.opp_max_bt == 0) score += w[86] * ctrl; // no opp bomb!
                    if (winningFirst) score += w[87] * ctrl;
                    if (losing) score += w[88] * ctrl;
                }
            } else if (!team) {
                score += w[89] + w[90] * (n >= 13) + w[91] * (danger <= 6) + w[92] * (danger > 6 && danger <= 12);
                score += w[93] * (!ownerLeft) + w[94] * (rest.powers > 0) + w[95] * (old.turns <= 4);
                score += w[96] * closeMate + w[97] * (s.top.t >= 20) + w[98] * (size >= 5);
                score += w[99] * (old.turns == 3) + w[100] * (t == 30) + w[101] * (lastOne || unstop);
                score += w[102] * (hardWin ? 1.0f : 0.0f);
                score += w[103] * (typeMult(t) > 1 ? (losing ? -1.0f : (winningFirst ? 1.0f : 0.0f)) : 0.0f);
            }
        }

        if (wildUsed && !power && !lastOne && n > 7) score -= 0.26f * wildUsed;
        if (wildUsed && power && t != 30 && size >= 5 && s.firstOut < 0) score -= 0.17f * wildUsed;
        score -= loss * (lead ? 1.48f : (lastChance ? 0.58f : (threat ? 0.83f : 1.10f)));
        if (lastOne && !team && !lead && left >= 4 && rest.powers) score += 0.74f;

        // Global residual & interaction terms: w[107..119]
        if (wildUsed && !power) score += w[107] * wildUsed;
        if (wildUsed && power && t != 30) score += w[108] * wildUsed;
        score += w[109] * (hardWin ? 1.0f : 0.0f);
        if (ps.total_unseen > 0 && !power && t == 1 && nonBombBoss && old.turns >= 3 && !hurry) {
            score += w[110];
        }
        if (ps.total_unseen > 0 && !power && t == 2 && nonBombBoss && old.turns >= 3 && !hurry) {
            score += w[111];
        }
        if (size >= 5 && !power && n >= 10) score += w[112];
        if (closeMate && team && !lead) score += w[113];
        if (old.powers >= 2 && power && !team && !lead && danger <= 8) score += w[114];
        if (s.secondOut >= 0) score += w[115] * ctrl; // 1v1 duel tempo
        if (!lead && !team && ownerLeft <= 3 && !power) score += w[116] * (size >= 2 ? 1.0f : ctrl);
        if (!lead && !team && s.top.t == 1 && s.top.r >= 12 && !power && r >= 13) score += w[117];
        if (lead && n <= 6 && !power && !lastOne) score += w[118] * ctrl;
        if (lead && t == 1 && n >= 15 && r <= 5) score += w[119];

        // Phase-specialized winningFirst residuals: w[120..135] (133 in pass branch)
        if (winningFirst) {
            if (lead) {
                score += w[power ? 121 : 120];
                score += w[122] * ctrl;
                if (size >= 4 && !power) score += w[123];
                if (lastOne) score += w[124];
                if (!power && (size == a || size == b)) score += w[125];
                if (t == 1 && r >= 12) score += w[135];
            } else {
                if (!power) {
                    score += w[126] + w[127] * ctrl + w[134] * loss;
                    if (danger <= 5) score += w[128] * ctrl;
                } else {
                    score += w[129];
                    if (ownerLeft <= 6) score += w[130];
                    if (typeMult(t) > 1) score += w[131];
                }
                if (lastOne) score += w[132];
            }
        }

        // Phase-specialized losing residuals: w[136..151] (149 in pass branch)
        if (losing) {
            if (lead) {
                if (!power) {
                    score += w[136];
                    if (closeMate && partner == size && r < 10) score += w[137];
                    if (size == danger) score += w[138];
                } else if (typeMult(t) == 1) {
                    score += w[140];
                }
                score += w[139] * ctrl;
            } else if (!team) {
                if (!power) {
                    score += w[141] + w[142] * ctrl + w[150] * loss;
                    if (ownerLeft <= 6) score += w[143];
                    if (nextSeat == mate) score += w[151];
                } else if (typeMult(t) == 1) {
                    score += w[144];
                    if (ownerLeft <= 5) score += w[145];
                } else {
                    score += w[146];
                }
            } else if (!power) {
                score += w[147];
                if (partner < n) score += w[148];
            }
        }

        // Pre-1st-Out team role, seat tempo, bomb sizing & structure: w[152..167] (167 in pass branch)
        if (isRunner && lead && !power && size >= 4) score += w[152];
        if (isRunner && !lead && !team && !power) score += w[153] * ctrl;
        if (isSupport && lead && !power && partner == size && r < 10) score += w[154];
        if (isSupport && !lead && !team && !power && r >= 12 && danger <= 8) score += w[155];
        if (isSupport && team && !power) score += w[156];
        if (lead && !power && a <= 5 && a < b) score += w[157] * ctrl;
        if (!lead && !team && lastIsNextOpp && a <= 6 && !power) score += w[158] * ctrl;
        if (!lead && !team && !lastIsNextOpp && b > 6 && !power && n >= 12) score += w[159];
        if (!lead && !team && power && ownerLeft == 4 && t == 20 && old.powers >= 2) {
            score += w[160] * (static_cast<float>(r) * (1.0f / 12.0f));
        }
        if (!lead && !team && power && ownerLeft == 5 && t >= 21) score += w[161];
        if (!lead && !team && power && t == 20 && s.firstOut < 0 && danger > 10 && old.turns >= 5) score += w[162];
        if (!power && !hurry && n > 10 && r < 13 && popcnt(hand & h.rank[r]) >= 4) score += w[163];
        if (lead && !power && n >= 14 && rest.turns < old.turns && size >= 5) score += w[164];
        if (lead && !power && rest.turns == 2 && rest.powers >= 1 && !lastOne) score += w[165] * ctrl;
        if (lead && !power && lastOne && !mateGone && partner >= 4 && hardWin) score += w[166];

        // Dynamic public card-counting interactions: w[168..175]
        if (lead && !power && nonBombBoss && ps.max_opp >= 4 && ps.opp_max_bt == 0) score += w[168];
        if (lead && !power && size >= 5 && ps.unseen[15] == 0) score += w[169];
        if (!power && t <= 2 && r == 12 && (ps.unseen[13] + ps.unseen[14] == 0)) score += w[170];
        if (!power && !team && old.powers >= 2 && ps.opp_max_bt <= 20) score += w[171] * ctrl;
        if (lead && !power && n == 2 && a == 1 && !hardWin) score += w[172];
        if (!lead && !team && !power && !hurry && s.top.t >= 5 && s.top.t <= 7) score += w[173];
        if (!lead && !team && !power && s.top.t == 4 && s.top.r <= 8) score += w[174];
        if (wildUsed > 0 && !power && n <= 8 && !lastOne) score += w[175];

        // v4 Race-distance & Jiefeng bomb-last setup features: w[196..211]
        if (lead && !power && rest.turns == 1 && rest.powers == 1) score += w[196];
        if (lead && power && oldRace >= 2 && s.firstOut < 0) score += w[197];
        if (!power && restRace < oldRace) score += w[198];
        if (!lead && !team && power && restRace <= 1 && s.firstOut < 0) score += w[199];
        if (old.powers >= 2 && rest.turns <= 3 && restRace <= 1 && (power || hardWin)) score += w[200];
        if (n <= danger && (mateGone || n <= partner) && !power && lead) score += w[201] * (size >= 4 ? 1.0f : -0.3f);
        if (!mateGone && partner + 3 <= n && !lead && !team && !power) score += w[202] * ctrl;
        if (!lead && !team && !power && t == 1 && lastIsNextOpp && r >= 10 && r <= 12) score += w[203];
        if (!lead && !team && !power && t == 2 && lastIsNextOpp && r >= 9 && r <= 12) score += w[204];
        if (!lead && !team && !power && t == 1 && nextSeat != mate && popcnt(s.hand[nextSeat]) <= 5) score += w[205] * ctrl;
        if (!lead && !team && !power && t == 2 && nextSeat != mate && popcnt(s.hand[nextSeat]) <= 6) score += w[206] * ctrl;
        if (!lead && !team && power && s.top.t >= 20 && hardWin) score += w[207];
        if (!lead && !team && power && s.top.t >= 20 && !hardWin) score += w[208];
        if (!lead && !team && ownerLeft == 1 && !power && t == 1) score += w[209] * ctrl;
        if (lead && !power && oldRace >= 4 && size >= 5) score += w[210];
        if (lead && !power && oldRace == 2 && nonBombBoss) score += w[211];

        // v4 Partner-adaptation, bomb sizing, exact SF/counting & seat tempo: w[212..239]
        if (!mateGone && partner >= 12 && n <= 9 && !power) {
            if (lead) score += w[212] * (size >= 4 ? 1.0f : ctrl);
            else if (!team) score += w[213] * ctrl;
            else score += w[214];
        }
        if (lead && !power && partner == 1 && size == 1 && r < 10 && a != 1) score += w[215];
        if (lead && !power && partner == 2 && size == 2 && r < 10 && a != 2) score += w[216];
        if (lead && !power && partner > 0 && partner <= 4 && size == partner && r >= 10) score += w[217];
        if (!lead && !team && power && t == 20 && ps.opp_max_bt >= 21 && ownerLeft > 4) score += w[218];
        if (!lead && !team && power && t >= 40 && !lastOne) score += w[219];
        if (!lead && !team && power && t == 30 && !lastOne) score += w[220];
        if (lead && power && t == 30 && lastOne) score += w[221];
        if (ps.opp_can_sf && !power && n <= 10 && rest.powers == 0) score += w[222];
        if (ps.opp_max_bt == 0 && !lead && !team && !power && nonBombBoss) score += w[223];
        if (ps.opp_max_bt == 0 && lead && !power && rest.turns == 2) score += w[224];
        if (!lead && !team && s.passes == 0 && nextSeat == mate && !power) score += w[225] * ctrl;
        if (!lead && !team && s.passes >= 1 && !power && ownerLeft <= 6) score += w[226] * ctrl;
        if (!lead && !team && s.passes >= 1 && power && ownerLeft <= 6) score += w[227];
        if (lead && !power && n >= 18 && t <= 2 && r >= 11) score += w[228];
        if (!lead && !team && !power && n >= 18 && r >= 13 && !hurry) score += w[229];
        if (winningFirst && !lead && !team && power && t == 20 && ownerLeft <= 7) score += w[230];
        if (winningFirst && lead && !power && t <= 2 && hardWin) score += w[231];
        if (losing && !mateGone && lead && !power && size <= 3 && partner <= 6) score += w[232];
        if (losing && !mateGone && !lead && team && !power && partner <= 6) score += w[233];
        if (s.secondOut >= 0 && lead && !power && nonBombBoss) score += w[234];
        if (s.secondOut >= 0 && !lead && !team && !power && hardWin) score += w[235];
        if (lead && !power && t == 4 && rest.powers >= 1) score += w[236];
        if (lead && !power && t == 6 && r <= 7) score += w[237];
        if (lead && !power && t == 7) score += w[238];
        if (!lead && !team && !power && t == 1 && s.top.r <= 6 && r >= 10 && r <= 12 && !hurry) score += w[239];

        if (hasMlp || outMoves) {
            float mf[MLP_MOVE_DIM];
            extractMoveFeats(false, power, size, r, ctrl, loss, nonBombBoss, hardWin, lastOne,
                             restRace, rest.powers, wildUsed, partner, a, b, mf);
            if (outMoves && root) memcpy(outMoves + i * MLP_MOVE_DIM, mf, sizeof(mf));
            if (hasMlp) score += evalMlpFromPrecomp(w, hState, mf);
        }

        if (root) {
            out[k++] = {m, score, i};
        } else if (score > best) {
            out[0] = {m, score, i};
            k = 1;
            best = score;
        }
    }

    if (!k) {
        out[0] = {moves.a[0], 0.0f, 0};
        return 1;
    }
    if (root) {
        for (int i = 1; i < k; ++i) {
            Option v = out[i];
            int j = i;
            while (j > 0 && out[j - 1].value < v.value) {
                out[j] = out[j - 1];
                --j;
            }
            out[j] = v;
        }
    }
    return k;
}

// ============================================================================
// Exact Certificate + General Multi-Seat TT Alpha-Beta + CRN-Matrix PIMC
// ============================================================================

static inline bool isStrictlyUnbeatable(Move m, const PublicStats &ps) {
    if (!m.t) return false;
    if (m.t >= 20) {
        if (m.t == 100 || ps.max_opp < 4 || ps.opp_max_bt == 0) return true;
        return (m.t > ps.opp_max_bt) || (m.t == ps.opp_max_bt && m.r >= ps.opp_max_br);
    }
    if (ps.max_opp >= 4 && ps.opp_max_bt > 0) return false;
    return countHigherNonBomb(m.t, m.r, ps) == 0;
}

static inline int maxUnseenSfRank(uint64_t unseenSrMask, int wilds) {
    if (!unseenSrMask) return -1;
    int best = -1;
    for (int s = 0; s < 4; ++s) {
        uint32_t sm = static_cast<uint32_t>((unseenSrMask >> (s * 13)) & 0x1FFFu);
        if (popcnt(sm) + wilds < 5) continue;
        for (int i = 9; i >= 0; --i) {
            if (popcnt(sm & RUN_MASK.m[i]) + wilds >= 5) {
                int topR = i + 2;
                if (topR > best) best = topR;
                break;
            }
        }
    }
    return best;
}

static inline bool oppCanFormBombOfLen(int len, Move m1, const PublicStats &ps, int maxSfRank) {
    if (len < 4 || len > 10) return false;
    int w = ps.unseen[15];
    if (len == 4) {
        if (ps.unseen[13] >= 2 && ps.unseen[14] >= 2 && m1.t < 100) return true;
        for (int r = 0; r < 13; ++r) {
            if (ps.unseen[r] + w >= 4 && (20 > m1.t || (20 == m1.t && r > m1.r))) return true;
        }
        return false;
    }
    if (len == 5) {
        if (maxSfRank >= 2 && (30 > m1.t || (30 == m1.t && maxSfRank > m1.r))) return true;
        for (int r = 0; r < 13; ++r) {
            if (ps.unseen[r] + w >= 5 && (21 > m1.t || (21 == m1.t && r > m1.r))) return true;
        }
        return false;
    }
    int bt = bombTypeForLen(len);
    for (int r = 0; r < 13; ++r) {
        if (ps.unseen[r] + w >= len && (bt > m1.t || (bt == m1.t && r > m1.r))) return true;
    }
    return false;
}

static inline bool oppCanFinishOn(Move m1, int a, int b, const PublicStats &ps, int maxSfRank) {
    int sz = popcnt(m1.bits);
    if (m1.t < 20 && (a == sz || b == sz) && countHigherNonBomb(m1.t, m1.r, ps) > 0) return true;
    if (oppCanFormBombOfLen(a, m1, ps, maxSfRank) || oppCanFormBombOfLen(b, m1, ps, maxSfRank)) return true;
    return false;
}

static inline bool findSingleMoveFinish(const Hand &h, Mask rem, Move &outM) {
    if (!rem || popcnt(rem) > 10) return false;
    MoveList ml;
    h.generate(rem, {0, 0, 0}, ml, false, false);
    bool found = false;
    int bestMult = -1, bestR = -1;
    for (int i = 0; i < ml.n; ++i) {
        Move m = ml.a[i];
        if (m.bits == rem) {
            int mul = typeMult(m.t);
            if (!found || mul > bestMult || (mul == bestMult && m.r > bestR)) {
                found = true;
                bestMult = mul;
                bestR = m.r;
                outM = m;
            }
        }
    }
    return found;
}

struct TTEntry {
    Mask h[4];
    uint32_t meta; // top.t(7)|top.r(4)|player(2)|(owner+1)(3)|passes(2)|(first+1)(3)|(second+1)(3)|scale(6)
    float val;
    uint16_t gen;
    uint8_t flag;  // 0=empty, 1=exact, 2=lower, 3=upper
    uint8_t pad;
};

struct DistillRec {
    uint32_t gameId;
    float S[MLP_STATE_DIM];
    float M0[MLP_MOVE_DIM];
    float lin0;
    float q0;
    float Mj[MLP_MOVE_DIM];
    float linj;
    float qj;
    float se;
    uint32_t nWorlds;
};

struct DistillBuf {
    DistillRec *data;
    int count;
    int cap;
    void push(const DistillRec &r) {
        if (count >= cap) return;
        data[count++] = r;
    }
};

struct Engine;
struct MaxWorldJob {
    const Engine *src;
    const Board *rootBoard;
    const Option *opt;
    const bool *alive;
    const int *unseen;
    const int *size;
    const int *pen;
    const int *extraPen;
    SearchCfg cfg;
    uint64_t rootSeed;
    int k;
    int startIter;
    int endIter;
    int aliveCount;
    int exactLim;
    bool useTwoPly;
    int tpStartIter;
    int level;
    float *sampVal; // [LIMIT * MAX_SAMP]
    int error;
};

// Exact deterministic 2-move & 3-move unstoppable exit (+ Jiefeng lock) certificate.
// v4 upgrades: partner-lead protection, losing zero-mult 2nd-place save, non-bomb Route B Jiefeng lock, exact opp_sr_mask.
static int findGuaranteedExitStatic(const Hand &h0, const Board &s, const Option *ranked, int n) {
    if (n <= 1 || n > 18) return -1;
    // Never blindly override/bomb a close teammate who currently owns the lead
    if (s.top.t > 0 && s.owner == 2) {
        int mateLeft = popcnt(s.hand[2]);
        if (mateLeft > 0 && mateLeft <= 5) return -1;
    }
    bool losing = (s.firstOut >= 0 && (s.firstOut & 1));
    int a = popcnt(s.hand[1]);
    int b = popcnt(s.hand[3]);
    int maxOpp = imax(a, b);
    Mask hand = s.hand[0];

    PublicStats ps;
    s.computePublicStats(0, h0, maxOpp, ps, true);
    int maxSfRank = (maxOpp >= 5) ? maxUnseenSfRank(ps.opp_sr_mask, ps.unseen[15]) : -1;

    int bestIdx = -1;
    float bestScore = -1e9f;
    bool foundTwoMove = false;

    for (int i = 0; i < n; ++i) {
        Move m1 = ranked[i].m;
        if (!m1.t) continue;
        Mask rem1 = hand ^ m1.bits;
        if (!rem1) continue; // handled by immediate finish-in-1
        int remN = popcnt(rem1);
        Move m2;
        if (remN <= 10 && findSingleMoveFinish(h0, rem1, m2)) {
            bool m1Unb = isStrictlyUnbeatable(m1, ps);
            bool m2Unb = isStrictlyUnbeatable(m2, ps);
            // When losing, only guarantee 2nd place with zero multiplier risk!
            if (losing) {
                if (m1Unb && typeMult(m1.t) == 1 && typeMult(m2.t) == 1) {
                    float ctrl2 = 0.0f;
                    bool nbb2 = false, hw2 = false;
                    evalControl(m2, ps, ctrl2, nbb2, hw2);
                    float sc = 100.0f + (m2Unb ? 80.0f : 30.0f * ctrl2) + 0.01f * m2.r;
                    if (!foundTwoMove || sc > bestScore) {
                        foundTwoMove = true;
                        bestScore = sc;
                        bestIdx = ranked[i].original;
                    }
                }
                continue;
            }
            // Route B: Leading with non-unbeatable m1 that opps cannot finish on, keeping unbeatable BOMB m2 to hijack the lead and lock Jiefeng
            // (Non-bomb m2 cannot interrupt an opponent who beats m1 and leads another pattern type!)
            if (!s.top.t && m2.t >= 20 && m2Unb && !oppCanFinishOn(m1, a, b, ps, maxSfRank)) {
                float sc = 200.0f + 5.0f * typeMult(m2.t) + 0.1f * m2.r - 0.05f * m1.r;
                if (!foundTwoMove || sc > bestScore) {
                    foundTwoMove = true;
                    bestScore = sc;
                    bestIdx = ranked[i].original;
                }
            }
            // Route A: Strictly unbeatable m1 -> 1-move finish m2
            if (m1Unb) {
                float ctrl2 = 0.0f;
                bool nbb2 = false, hw2 = false;
                evalControl(m2, ps, ctrl2, nbb2, hw2);
                float sc = 100.0f + (m2Unb ? 80.0f : 30.0f * ctrl2)
                         + 5.0f * (typeMult(m1.t) * typeMult(m2.t))
                         + (m2Unb ? 0.1f * m2.t + 0.01f * m2.r : 0.0f);
                if (!foundTwoMove || sc > bestScore) {
                    foundTwoMove = true;
                    bestScore = sc;
                    bestIdx = ranked[i].original;
                }
            }
        }
    }
    if (foundTwoMove) return bestIdx;
    if (losing) return -1;

    // 3-move route: only if strictly unbeatable m1 -> strictly unbeatable m2 -> 1-move finish m3
    MoveList ml2;
    for (int i = 0; i < n; ++i) {
        Move m1 = ranked[i].m;
        if (!m1.t) continue;
        Mask rem1 = hand ^ m1.bits;
        int remN = popcnt(rem1);
        if (!rem1 || remN > 12 || !isStrictlyUnbeatable(m1, ps)) continue;
        h0.generate(rem1, {0, 0, 0}, ml2, false, false);
        for (int j = 0; j < ml2.n; ++j) {
            Move m2 = ml2.a[j];
            Mask rem2 = rem1 ^ m2.bits;
            if (!rem2 || popcnt(rem2) > 10 || !isStrictlyUnbeatable(m2, ps)) continue;
            Move m3;
            if (findSingleMoveFinish(h0, rem2, m3)) {
                float ctrl3 = 0.0f;
                bool nbb3 = false, hw3 = false;
                evalControl(m3, ps, ctrl3, nbb3, hw3);
                float sc = 50.0f + (hw3 ? 20.0f : 10.0f * ctrl3)
                         + 2.0f * (typeMult(m1.t) * typeMult(m2.t) * typeMult(m3.t));
                if (sc > bestScore) {
                    bestScore = sc;
                    bestIdx = ranked[i].original;
                }
            }
        }
    }
    return bestIdx;
}

struct Engine {
    static constexpr int LIMIT = 14;
    Hand h[4];
    TTEntry tt[EXACT_TT_SIZE];
    float sampVal[LIMIT][MAX_SAMP];
    int budget;
    uint16_t ttGen;

    inline void nextTTGen() {
        if (++ttGen == 0) {
            memset(tt, 0, sizeof(tt));
            ttGen = 1;
        }
    }

    // General collision-free 2/3/4-player exact team Alpha-Beta solver
    float solveExact(Board s, float alpha, float beta) {
        if (s.over()) return s.payoff();
        if (--budget < 0) return 0.0f;

        uint32_t meta = static_cast<uint32_t>(s.top.t & 0x7F)
            | (static_cast<uint32_t>(s.top.r & 0xF) << 7)
            | (static_cast<uint32_t>(s.player & 3) << 11)
            | (static_cast<uint32_t>((s.owner + 1) & 7) << 13)
            | (static_cast<uint32_t>(s.passes & 3) << 16)
            | (static_cast<uint32_t>((s.firstOut + 1) & 7) << 18)
            | (static_cast<uint32_t>((s.secondOut + 1) & 7) << 21)
            | (static_cast<uint32_t>(s.scale & 0x3F) << 24);
        uint64_t hash = splitmix64(
            (static_cast<uint64_t>(s.hand[0]) << 27)
            ^ (static_cast<uint64_t>(s.hand[1]) << 14)
            ^ (static_cast<uint64_t>(s.hand[2]) << 31)
            ^ static_cast<uint64_t>(s.hand[3])
            ^ (static_cast<uint64_t>(meta) * 0x9e3779b185ebca87ULL)
        );
        TTEntry &c = tt[hash & (EXACT_TT_SIZE - 1)];
        float a0 = alpha, b0 = beta;
        if (c.gen == ttGen && c.flag && c.meta == meta
            && c.h[0] == s.hand[0] && c.h[1] == s.hand[1]
            && c.h[2] == s.hand[2] && c.h[3] == s.hand[3]) {
            if (c.flag == 1) return c.val;
            if (c.flag == 2 && c.val > alpha) alpha = c.val;
            else if (c.flag == 3 && c.val < beta) beta = c.val;
            if (alpha >= beta) return c.val;
        }

        MoveList moves;
        h[s.player].generate(s.hand[s.player], s.top, moves, h[s.player].hasAnyFlush, false);
        int n = moves.n;
        int prio[MAX_MOVES];
        Mask curH = s.hand[s.player];
        for (int i = 0; i < n; ++i) {
            Move m = moves.a[i];
            int v = (m.bits == curH ? 10000 : 0)
                  + (m.t >= 20 ? -50 : 0)
                  + (m.t == 0 ? -20 : popcnt(m.bits) * 16 + m.r);
            int j = i;
            while (j > 0 && prio[j - 1] < v) {
                prio[j] = prio[j - 1];
                moves.a[j] = moves.a[j - 1];
                --j;
            }
            prio[j] = v;
            moves.a[j] = m;
        }

        bool maximize = ((s.player & 1) == 0);
        float best = maximize ? -100.0f : 100.0f;
        for (int i = 0; i < n; ++i) {
            Board q = s;
            q.push(h[s.player], moves.a[i]);
            float v = solveExact(q, alpha, beta);
            if (budget < 0) return 0.0f;
            if (maximize) {
                if (v > best) best = v;
                if (v > alpha) alpha = v;
            } else {
                if (v < best) best = v;
                if (v < beta) beta = v;
            }
            if (alpha >= beta) break;
        }

        uint8_t flag = 1;
        if (best <= a0) flag = 3;
        else if (best >= b0) flag = 2;
        c.h[0] = s.hand[0]; c.h[1] = s.hand[1]; c.h[2] = s.hand[2]; c.h[3] = s.hand[3];
        c.meta = meta; c.val = best; c.gen = ttGen; c.flag = flag; c.pad = 0;
        return best;
    }

    float rollout(Board s, int maxSteps = 448) {
        MoveList moves;
        Option choice[1];
        for (int i = 0; i < maxSteps && !s.over(); ++i) {
            Hand &hand = h[s.player];
            hand.generate(s.hand[s.player], s.top, moves, false, true);
            if (moves.n == 1) {
                s.push(hand, moves.a[0]);
            } else {
                order(hand, s, moves, choice, false);
                s.push(hand, choice[0].m);
            }
        }
        return s.over() ? s.payoff() : 0.0f;
    }

    // Immediate next-player 2-ply lookahead (min for opponent, max for teammate)
    float rolloutTwoPly(Board s) {
        if (s.over()) return s.payoff();
        Hand &hand = h[s.player];
        MoveList moves;
        hand.generate(s.hand[s.player], s.top, moves, false, true);
        if (moves.n <= 1) {
            s.push(hand, moves.a[0]);
            return rollout(s);
        }
        Option opts[MAX_MOVES];
        int k = order(hand, s, moves, opts, true);
        int branches = imin(k, 2);
        bool maxTurn = ((s.player & 1) == 0);
        float bestV = maxTurn ? -1e9f : 1e9f;
        for (int bi = 0; bi < branches; ++bi) {
            Board q = s;
            q.push(hand, opts[bi].m);
            float v = rollout(q);
            if (maxTurn ? (v > bestV) : (v < bestV)) bestV = v;
        }
        return bestV;
    }

    // Enhanced belief-weighted determinization using:
    //   pen[128]      : 4 seats * (0..15 single pass pen, 16..31 pair pass pen)
    //   extra_pen[8]  : 4 seats * [bomb_absence_pen, low_pair_absence_pen]
    void deal(Board &s, const int *unseen, const int *size, const int *pen,
              const int *extraPen, float beliefScale, RNG &rng) {
        int pool[81], selected[81];
        int n = size[1] + size[2] + size[3];
        memcpy(pool, unseen, n * sizeof(int));

        int attempts = (s.secondOut >= 0 || beliefScale <= 0.0f) ? 1 : (n < 44 ? 8 : (n < 68 ? 4 : 1));
        float totalW = 0.0f;
        for (int k = 0; k < attempts; ++k) {
            for (int j = n - 1; j > 0; --j) {
                int a = rng.pick(j + 1);
                int tmp = pool[j];
                pool[j] = pool[a];
                pool[a] = tmp;
            }
            int cost = 0;
            if (attempts > 1) {
                int off = 0;
                for (int p = 1; p < 4; ++p) {
                    int freq[16] = {};
                    for (int j = 0; j < size[p]; ++j) ++freq[rankOfSlot(pool[off++], s.levelFace)];
                    const int *e = pen + 32 * p;
                    int hasBomb = 0;
                    int hasLowPair = 0;
                    for (int j = 0; j < 16; ++j) {
                        if (!freq[j]) continue;
                        cost += e[j] + (freq[j] >= 2 ? e[16 + j] : 0);
                        if (j < 13 && freq[j] + freq[15] >= 4) hasBomb = 1;
                        if (j <= 6 && freq[j] >= 2) hasLowPair = 1;
                    }
                    if (freq[13] >= 2 && freq[14] >= 2) hasBomb = 1;
                    if (extraPen) {
                        if (hasBomb) cost += extraPen[2 * p];
                        if (hasLowPair) cost += extraPen[2 * p + 1];
                    }
                }
            }
            float w = (attempts > 1) ? expf(-beliefScale * imin(1600, cost)) : 1.0f;
            totalW += w;
            if (!k || rng.uniform() * totalW < w) {
                memcpy(selected, pool, n * sizeof(int));
            }
        }
        for (int p = 1, off = 0; p < 4; ++p) {
            h[p].setup(selected + off, size[p], s.levelFace);
            off += size[p];
            s.hand[p] = h[p].all;
        }
    }

    static bool sameMove(const Hand &hand, Move a, Move b) {
        if (a.t != b.t || a.r != b.r) return false;
        if (a.bits == b.bits) return true;
        if (a.t != 1) return false;
        return hand.slot[ctz(a.bits)] == hand.slot[ctz(b.bits)];
    }

    inline float pairedSERange(int a, int b, int start, int end) const {
        int n = end - start;
        if (n <= 1) return 1.0f;
        float sd = 0.0f, sd2 = 0.0f;
        for (int i = start; i < end; ++i) {
            float d = sampVal[a][i] - sampVal[b][i];
            sd += d;
            sd2 += d * d;
        }
        float meanD = sd / n;
        float var = sd2 / n - meanD * meanD;
        if (var < 0.02f) var = 0.02f;
        return sqrtf(var / static_cast<float>(n - 1));
    }

    inline float pairedSE(int a, int b, int n) const {
        return pairedSERange(a, b, 0, n);
    }

    void evalWorlds(const Board &rootBoard, const Option *opt, const bool *alive,
                    const int *unseen, const int *size, const int *pen, const int *extraPen,
                    const SearchCfg &cfg, uint64_t rootSeed, int k, int startIter, int endIter,
                    int aliveCount, int exactLim, bool useTwoPly, int tpStartIter, int level,
                    float *outSamp) {
        int total = rootBoard.total();
        bool tryExactMulti = (rootBoard.secondOut < 0 && total <= exactLim);
        int exactBudget = (level >= 2) ? 8000 : 3500;
        for (int iter = startIter; iter < endIter; ++iter) {
            RNG wrng = {splitmix64(rootSeed ^ (static_cast<uint64_t>(iter + 1) * 0x9e3779b97f4a7c15ULL))};
            Board s = rootBoard;
            deal(s, unseen, size, pen, extraPen, cfg.belief_scale, wrng);
            bool tp = useTwoPly && (iter >= tpStartIter) && (aliveCount <= 4);
            bool doEx = tryExactMulti && (aliveCount <= 4 || iter >= tpStartIter);
            for (int j = 0; j < k; ++j) {
                if (!alive[j]) continue;
                Board b = s;
                b.push(h[0], opt[j].m);
                float v;
                if (doEx) {
                    nextTTGen();
                    budget = exactBudget;
                    v = solveExact(b, -100.0f, 100.0f);
                    if (budget < 0) v = tp ? rolloutTwoPly(b) : rollout(b);
                } else if (tp) {
                    v = rolloutTwoPly(b);
                } else {
                    v = rollout(b);
                }
                outSamp[j * MAX_SAMP + iter] = v;
            }
        }
    }

    int choose(Board s, MoveList &root, const int *unseen, const int *size,
               const int *pen, const int *extraPen, RNG &rng, int level,
               const SearchCfg &cfg, float *diagnostics,
               bool exactPool = true, bool allowParallel = false,
               DistillBuf *distill = nullptr, uint32_t gameId = 0);
};

static void runMaxWorldWorker(MaxWorldJob *job) {
    Engine *w = static_cast<Engine *>(malloc(sizeof(Engine)));
    if (!w) { job->error = 1; return; }
    w->ttGen = 0xFFFFu;
    w->budget = 0;
    for (int p = 0; p < 4; ++p) w->h[p].w = job->src->h[p].w;
    w->h[0].setup(job->src->h[0].slot, job->size[0], job->rootBoard->levelFace);
    w->h[0].all = job->rootBoard->hand[0];
    w->evalWorlds(*job->rootBoard, job->opt, job->alive, job->unseen, job->size,
                  job->pen, job->extraPen, job->cfg, job->rootSeed, job->k,
                  job->startIter, job->endIter, job->aliveCount, job->exactLim,
                  job->useTwoPly, job->tpStartIter, job->level, job->sampVal);
    free(w);
}

#ifdef _WIN32
static DWORD WINAPI winMaxWorldProc(LPVOID param) {
    runMaxWorldWorker(static_cast<MaxWorldJob *>(param));
    return 0;
}
#else
static void *posixMaxWorldProc(void *param) {
    runMaxWorldWorker(static_cast<MaxWorldJob *>(param));
    return nullptr;
}
#endif

static void dispatchWorlds(Engine &e, const Board &s, const Option *opt, const bool *alive,
                           const int *unseen, const int *size, const int *pen, const int *extraPen,
                           const SearchCfg &cfg, uint64_t rootSeed, int k, int startIter, int endIter,
                           int aliveCount, int exactLim, bool useTwoPly, int tpStartIter, int level,
                           bool allowParallel) {
    int count = endIter - startIter;
    if (!allowParallel || level < 2 || count < 16) {
        e.evalWorlds(s, opt, alive, unseen, size, pen, extraPen, cfg, rootSeed, k,
                     startIter, endIter, aliveCount, exactLim, useTwoPly, tpStartIter, level,
                     &e.sampVal[0][0]);
        return;
    }
    static constexpr int NT = 4;
    MaxWorldJob jobs[NT] = {};
    int per = count / NT, rem = count % NT, off = startIter;
    for (int i = 0; i < NT; ++i) {
        int cnt = per + (i < rem ? 1 : 0);
        jobs[i] = {&e, &s, opt, alive, unseen, size, pen, extraPen, cfg, rootSeed, k,
                   off, off + cnt, aliveCount, exactLim, useTwoPly, tpStartIter, level,
                   &e.sampVal[0][0], 0};
        off += cnt;
    }
#ifdef _WIN32
    HANDLE th[NT] = {};
    for (int i = 0; i < NT; ++i) th[i] = CreateThread(nullptr, 0, winMaxWorldProc, &jobs[i], 0, nullptr);
    WaitForMultipleObjects(NT, th, TRUE, INFINITE);
    for (int i = 0; i < NT; ++i) CloseHandle(th[i]);
#else
    pthread_t th[NT] = {};
    for (int i = 0; i < NT; ++i) pthread_create(&th[i], nullptr, posixMaxWorldProc, &jobs[i]);
    for (int i = 0; i < NT; ++i) pthread_join(th[i], nullptr);
#endif
    for (int i = 0; i < NT; ++i) {
        if (jobs[i].error) {
            e.evalWorlds(s, opt, alive, unseen, size, pen, extraPen, cfg, rootSeed, k,
                         jobs[i].startIter, jobs[i].endIter, aliveCount, exactLim, useTwoPly,
                         tpStartIter, level, &e.sampVal[0][0]);
        }
    }
}

int Engine::choose(Board s, MoveList &root, const int *unseen, const int *size,
                   const int *pen, const int *extraPen, RNG &rng, int level,
                   const SearchCfg &cfg, float *diagnostics,
                   bool exactPool, bool allowParallel,
                   DistillBuf *distill, uint32_t gameId) {
    Option ranked[MAX_MOVES];
    float tapState[MLP_STATE_DIM];
    float tapMoves[MAX_MOVES * MLP_MOVE_DIM];
    bool wantTap = (distill != nullptr && level > 0 && exactPool);
    int n = order(h[0], s, root, ranked, true, wantTap ? tapState : nullptr, wantTap ? tapMoves : nullptr);
    if (diagnostics) {
        for (int i = 0; i < n; ++i) diagnostics[ranked[i].original * 3] = ranked[i].value;
    }
    if (n == 1) return ranked[0].original;

    // Exact deterministic 2/3-move unstoppable exit (+ Jiefeng lock) certificate
    if (exactPool && cfg.use_exit_cert > 0.5f && ranked[0].value < 90.0f) {
        int cert = findGuaranteedExitStatic(h[0], s, ranked, n);
        if (cert >= 0) {
            if (diagnostics) {
                diagnostics[cert * 3 + 1] = 2.0f;
                diagnostics[cert * 3 + 2] = -2.0f;
            }
            return cert;
        }
    }
    if (!level) return ranked[0].original;

    int total = s.total();
    // Exact 1v1 Alpha-Beta endgame solver (0 hidden info, extended to total <= 32 via suit isomorphism!)
    if (s.secondOut >= 0 && total <= 32) {
        deal(s, unseen, size, pen, extraPen, 0.0f, rng);
        nextTTGen();
        budget = (level >= 2) ? 450000 : 200000;
        float best = -100.0f;
        int answer = 0;
        for (int i = 0; i < n; ++i) {
            Board q = s;
            q.push(h[0], ranked[i].m);
            float v = solveExact(q, best, 100.0f);
            if (budget < 0) break;
            if (diagnostics) {
                diagnostics[ranked[i].original * 3 + 1] = v;
                diagnostics[ranked[i].original * 3 + 2] = -1.0f;
            }
            if (v > best) {
                answer = i;
                best = v;
            }
        }
        if (budget >= 0) return ranked[answer].original;
    }

    int danger = imin(posSmall(size[1]), posSmall(size[3]));
    int partner = size[2];
    // Quiet-opening early return: skip noisy high-variance PIMC in calm early hands
    bool tacticalClash = (n >= 2 && (ranked[0].value - ranked[1].value) < 0.35f
                          && (ranked[0].m.t == 0 || ranked[1].m.t == 0
                              || ranked[0].m.t >= 20 || ranked[1].m.t >= 20));
    if (level >= 1 && !distill && total > cfg.quiet_max_total
        && danger > 6 && (partner == 0 || partner > 5) && s.firstOut < 0 && !tacticalClash) {
        return ranked[0].original;
    }

    // Pattern-diverse root candidate selection (anti kicker-flooding)
    Option opt[LIMIT];
    int k = 0;
    bool late = (total <= 38 || danger <= 5);
    int limit = late ? (level >= 2 ? 12 : 9) : (total < 66 ? 6 : 5);
    int passIdx = -1, powerIdx = -1, strongPowerIdx = -1, feedIdx = -1;
    int seenPattern[16] = {};
    int seenCount = 0;

    for (int i = 0; i < n; ++i) {
        Move m = ranked[i].m;
        if (!m.t) passIdx = i;
        if (m.t >= 20) {
            if (powerIdx < 0) powerIdx = i;
            if (strongPowerIdx < 0 || m.t > ranked[strongPowerIdx].m.t
                || (m.t == ranked[strongPowerIdx].m.t && m.r > ranked[strongPowerIdx].m.r)) {
                strongPowerIdx = i;
            }
        }
        if (feedIdx < 0 && !s.top.t && m.t > 0 && m.t < 20 && partner > 0 && partner <= 5
            && popcnt(m.bits) == partner) {
            feedIdx = i;
        }
        if (k >= limit || (ranked[0].value - ranked[i].value) > (late ? 4.8f : 1.90f)) continue;
        bool unique = true;
        int sameTR = 0;
        for (int j = 0; j < k; ++j) {
            Move b = opt[j].m;
            if (sameMove(h[0], m, b) || (m.t == 1 && b.t == 1 && b.r == m.r
                && ranked[i].value <= opt[j].value + 0.001f && !late)) {
                unique = false;
                break;
            }
            if (total > 20 && m.t == b.t && m.r == b.r) ++sameTR;
        }
        if (unique && sameTR < 2) {
            opt[k++] = ranked[i];
            if (m.t > 0 && m.t < 20) {
                bool foundT = false;
                for (int si = 0; si < seenCount; ++si) if (seenPattern[si] == m.t) foundT = true;
                if (!foundT && seenCount < 16) seenPattern[seenCount++] = m.t;
            }
        }
    }

    int forceSlots[4] = {
        passIdx,
        (s.top.t || late) ? powerIdx : -1,
        (s.top.t && (danger <= 8 || late) && strongPowerIdx != powerIdx) ? strongPowerIdx : -1,
        feedIdx,
    };
    float forceGap = late ? 4.5f : 2.1f;
    for (int slot = 0; slot < 4; ++slot) {
        int sp = forceSlots[slot];
        if (sp < 0) continue;
        bool found = false;
        for (int j = 0; j < k; ++j) {
            if (opt[j].original == ranked[sp].original) { found = true; break; }
        }
        if (!found && k < LIMIT && ranked[sp].value >= ranked[0].value - forceGap) {
            opt[k++] = ranked[sp];
        }
    }
    // Force up to 2 diverse non-bomb pattern types not yet represented in opt[]
    int addedTypes = 0;
    for (int i = 0; i < n && addedTypes < 2 && k < LIMIT; ++i) {
        Move m = ranked[i].m;
        if (m.t <= 0 || m.t >= 20) continue;
        if (ranked[i].value < ranked[0].value - forceGap) break;
        bool foundT = false;
        for (int si = 0; si < seenCount; ++si) if (seenPattern[si] == m.t) { foundT = true; break; }
        if (foundT) continue;
        opt[k++] = ranked[i];
        if (seenCount < 16) seenPattern[seenCount++] = m.t;
        ++addedTypes;
    }
    if (k <= 1) return opt[0].original;

    int baseSamples = total > 44 ? 44 : total > 34 ? 76 : total > 24 ? 112 : 152;
    if (late && total > 34) baseSamples = static_cast<int>(baseSamples * 1.35f);
    if (level >= 2) baseSamples = static_cast<int>(baseSamples * 2.5f);
    int samples = imin(MAX_SAMP, imax(24, static_cast<int>(baseSamples * cfg.sample_scale)));
    bool useTwoStage = (cfg.stage2_ratio > 0.05f && samples >= 32);
    int n1 = useTwoStage ? imax(20, static_cast<int>(samples * (1.0f - cfg.stage2_ratio))) : samples;
    int n2 = samples - n1;

    bool alive[LIMIT] = {};
    for (int j = 0; j < k; ++j) alive[j] = true;
    int aliveCount = k;
    int cnt[LIMIT] = {};
    int exactLim = static_cast<int>(cfg.exact_multi_total);
    bool useTwoPly = (s.secondOut < 0 && total > exactLim && total <= static_cast<int>(cfg.two_ply_total));
    int tpWin = (level >= 2) ? 20 : 10;
    int tpStart = imax(0, samples - tpWin);
    uint64_t rootSeed = splitmix64(rng.x ^ 0xd1b54a32d192ed03ULL);
    rng.next();

    // Stage 1: evaluate all diverse candidates on n1 CRN worlds
    dispatchWorlds(*this, s, opt, alive, unseen, size, pen, extraPen, cfg, rootSeed, k,
                   0, n1, aliveCount, exactLim, useTwoPly, tpStart, level, allowParallel);
    for (int j = 0; j < k; ++j) cnt[j] = n1;

    float sdMult = late ? cfg.late_sd_mult : cfg.mid_sd_mult;
    float priorMult = late ? cfg.late_prior_mult : cfg.mid_prior_mult;
    float gap[LIMIT] = {};
    float mean1[LIMIT] = {};
    float reg1[LIMIT] = {};
    for (int j = 0; j < k; ++j) {
        gap[j] = fclamp(opt[0].value - opt[j].value, 0.0f, 2.5f);
        float sm = 0.0f;
        for (int i = 0; i < n1; ++i) sm += sampVal[j][i];
        mean1[j] = sm / n1;
        reg1[j] = mean1[j] - priorMult * gap[j];
    }

    int best1 = 1;
    for (int j = 2; j < k; ++j) {
        if (reg1[j] > reg1[best1]) best1 = j;
    }

    // Record Stage-1 distillation data for clean wide coverage when collecting
    if (distill && n1 >= 24 && !useTwoStage) {
        for (int j = 1; j < k; ++j) {
            float se = pairedSERange(j, 0, 0, n1);
            if (se > 1e-5f) {
                DistillRec rec;
                rec.gameId = gameId;
                memcpy(rec.S, tapState, sizeof(rec.S));
                memcpy(rec.M0, tapMoves + opt[0].original * MLP_MOVE_DIM, sizeof(rec.M0));
                rec.lin0 = opt[0].value;
                rec.q0 = mean1[0];
                memcpy(rec.Mj, tapMoves + opt[j].original * MLP_MOVE_DIM, sizeof(rec.Mj));
                rec.linj = opt[j].value;
                rec.qj = mean1[j];
                rec.se = se;
                rec.nWorlds = static_cast<uint32_t>(n1);
                distill->push(rec);
            }
        }
    }

    // Two-stage unbiased sample-splitting confirmation (eliminates Winner's Curse!)
    if (useTwoStage && n2 > 0) {
        // Early exit if even the best Stage-1 challenger lags opt[0] clearly
        if (!distill && reg1[best1] + 0.60f * pairedSERange(best1, 0, 0, n1) < reg1[0]) {
            if (diagnostics) {
                for (int j = 0; j < k; ++j) {
                    int ix = opt[j].original * 3;
                    diagnostics[ix + 1] = mean1[j];
                    diagnostics[ix + 2] = static_cast<float>(n1);
                }
            }
            return opt[0].original;
        }

        // Select ONLY opt[0], best1, and at most one close runner-up best2 for Stage 2
        int best2 = -1;
        for (int j = 1; j < k; ++j) {
            if (j == best1) continue;
            if (best2 < 0 || reg1[j] > reg1[best2]) best2 = j;
        }
        for (int j = 0; j < k; ++j) alive[j] = false;
        alive[0] = true;
        alive[best1] = true;
        aliveCount = 2;
        if (best2 > 0 && reg1[best2] + 0.75f * pairedSERange(best1, best2, 0, n1) >= reg1[best1]) {
            alive[best2] = true;
            aliveCount = 3;
        }

        // Stage 2: FRESH independent CRN worlds [n1 .. samples)
        dispatchWorlds(*this, s, opt, alive, unseen, size, pen, extraPen, cfg, rootSeed, k,
                       n1, samples, aliveCount, exactLim, useTwoPly, tpStart, level, allowParallel);
        for (int j = 0; j < k; ++j) if (alive[j]) cnt[j] = samples;

        float meanAll[LIMIT] = {};
        float mean2[LIMIT] = {};
        float regAll[LIMIT] = {};
        for (int j = 0; j < k; ++j) {
            if (!alive[j]) {
                meanAll[j] = mean1[j];
                continue;
            }
            float s1 = 0.0f, s2 = 0.0f;
            for (int i = 0; i < n1; ++i) s1 += sampVal[j][i];
            for (int i = n1; i < samples; ++i) s2 += sampVal[j][i];
            mean2[j] = s2 / n2;
            meanAll[j] = (s1 + s2) / samples;
            regAll[j] = meanAll[j] - priorMult * gap[j];
        }

        if (diagnostics) {
            for (int j = 0; j < k; ++j) {
                int ix = opt[j].original * 3;
                diagnostics[ix + 1] = meanAll[j];
                diagnostics[ix + 2] = static_cast<float>(cnt[j]);
            }
        }
        if (distill) {
            for (int j = 1; j < k; ++j) {
                int nw = alive[j] ? samples : n1;
                if (nw < 24) continue;
                float se = pairedSERange(j, 0, 0, nw);
                if (se > 1e-5f) {
                    DistillRec rec;
                    rec.gameId = gameId;
                    memcpy(rec.S, tapState, sizeof(rec.S));
                    memcpy(rec.M0, tapMoves + opt[0].original * MLP_MOVE_DIM, sizeof(rec.M0));
                    rec.lin0 = opt[0].value;
                    rec.q0 = alive[j] ? meanAll[0] : mean1[0];
                    memcpy(rec.Mj, tapMoves + opt[j].original * MLP_MOVE_DIM, sizeof(rec.Mj));
                    rec.linj = opt[j].value;
                    rec.qj = alive[j] ? meanAll[j] : mean1[j];
                    rec.se = se;
                    rec.nWorlds = static_cast<uint32_t>(nw);
                    distill->push(rec);
                }
            }
        }

        // Best surviving challenger must pass BOTH combined threshold AND independent Stage-2 confirmation!
        int best = -1;
        for (int j = 1; j < k; ++j) {
            if (!alive[j]) continue;
            if (best < 0 || regAll[j] > regAll[best]) best = j;
        }
        if (best > 0) {
            float seAll = pairedSERange(best, 0, 0, samples);
            float stage2Diff = (mean2[best] - priorMult * gap[best]) - mean2[0];
            if (regAll[best] - regAll[0] > sdMult * seAll + 0.003f && stage2Diff > 0.0f) {
                return opt[best].original;
            }
        }
        return opt[0].original;
    }

    // Single-stage fallback (when stage2_ratio <= 0.05)
    if (diagnostics) {
        for (int j = 0; j < k; ++j) {
            int ix = opt[j].original * 3;
            diagnostics[ix + 1] = mean1[j];
            diagnostics[ix + 2] = static_cast<float>(n1);
        }
    }
    if (reg1[best1] - reg1[0] > sdMult * pairedSERange(best1, 0, 0, n1) + 0.003f) {
        return opt[best1].original;
    }
    return opt[0].original;
}

// ============================================================================
// Multi-Threaded Self-Play Batch Evaluator (for Antithetic OpenAI-ES & League)
// ============================================================================

struct BatchJob {
    const float *cand;
    const float *cand_mate;
    const float *opp;
    const float *opp_mate;
    const float *cand_cfg;
    const float *opp_cfg;
    int dealStart;
    int dealEnd;
    uint64_t seed;
    int level;
    int levelMode;            // -1 = cycle all 13 levels (d % 13), 0..12 = fixed levelFace
    DistillBuf *distill;
    // outputs
    double sumValue;
    double sumScore;
    double sumBase;
    int wins;
    int dwWins;
    int dwLosses;
    int error;
};

static void recordPassEvidence(
    int pen[4][128], int extraPen[4][8],
    int passer, int owner, Move top, int ownerLeft, const int left[4]
) {
    if (!top.t || ((passer ^ owner) & 1) == 0) return;
    int relP = (passer - owner) & 3;
    (void)relP;
    // Record against all observers' relative index frames
    int sev = (ownerLeft <= 3) ? 98 : ((ownerLeft <= 7) ? 45 : 17);
    for (int obs = 0; obs < 4; ++obs) {
        if (obs == passer) continue;
        int p = (passer - obs) & 3;
        if (!left[passer]) continue;
        if (top.t == 1 || top.t == 2) {
            int *e = pen[obs];
            for (int j = top.r + 1; j < 16; ++j) {
                if (j == 15 && (top.t == 2 || top.r >= 12)) continue;
                int ix = 32 * p + 16 * (top.t - 1) + j;
                int add = static_cast<int>(sev * (j >= 12 ? 0.6f : 1.0f));
                e[ix] = imin(245, e[ix] + add);
            }
        }
        // Bomb-absence evidence when urgent opp <= 5 is not stopped
        int bombPen = (ownerLeft <= 3) ? 85 : ((ownerLeft <= 5) ? 50 : 0);
        if (bombPen > 0) {
            extraPen[obs][2 * p] = imin(220, extraPen[obs][2 * p] + bombPen);
        }
    }
}

static void runBatchWorker(BatchJob *job) {
    Engine *e = static_cast<Engine *>(calloc(1, sizeof(Engine)));
    if (!e) { job->error = 1; return; }
    Engine *sub = nullptr;
    if (job->level > 0) {
        sub = static_cast<Engine *>(calloc(1, sizeof(Engine)));
        if (!sub) { free(e); job->error = 1; return; }
    }
    SearchCfg cCfg = defaultSearchCfg(job->cand_cfg);
    SearchCfg oCfg = defaultSearchCfg(job->opp_cfg);

    int baseDeck[108];
    for (int i = 0; i < 108; ++i) baseDeck[i] = i % 54;

    MoveList moves;
    double sumVal = 0.0, sumScore = 0.0, sumBase = 0.0;
    int wins = 0, dwW = 0, dwL = 0;

    for (int d = job->dealStart; d < job->dealEnd; ++d) {
        RNG rng = {splitmix64(job->seed ^ static_cast<uint64_t>(d))};
        int deck[108];
        memcpy(deck, baseDeck, sizeof(deck));
        for (int j = 107; j > 0; --j) {
            int at = rng.pick(j + 1);
            int tmp = deck[j];
            deck[j] = deck[at];
            deck[at] = tmp;
        }
        int lead = 0;
        for (int j = 0; j < 108; ++j) {
            if (deck[j] == 1) { lead = j / 27; break; } // D3 starter
        }
        int lf = (job->levelMode < 0) ? (d % 13) : imax(0, imin(12, job->levelMode));
        int ws = wildSlotForLevel(lf);
        uint8_t initUnplayed[16] = {};
        uint8_t initUnplayedSr[52] = {};
        for (int j = 0; j < 108; ++j) {
            int c = deck[j];
            ++initUnplayed[rankOfSlot(c, lf)];
            if (c < 52 && c != ws) ++initUnplayedSr[(c & 3) * 13 + (c >> 2)];
        }

        for (int side = 0; side < 2; ++side) {
            Board s = {};
            s.player = lead;
            s.owner = -1;
            s.firstOut = s.secondOut = s.thirdOut = -1;
            s.scale = 1;
            s.levelFace = lf;
            memcpy(s.unplayed, initUnplayed, 16);
            memcpy(s.unplayed_sr, initUnplayedSr, 52);
            const float *candMate = job->cand_mate ? job->cand_mate : job->cand;
            const float *oppMate = job->opp_mate ? job->opp_mate : job->opp;
            for (int p = 0; p < 4; ++p) {
                e->h[p].setup(deck + p * 27, 27, lf);
                bool isCandTeam = ((p & 1) == side);
                bool isMateSeat = (p >= 2);
                e->h[p].w = isCandTeam ? (isMateSeat ? candMate : job->cand)
                                       : (isMateSeat ? oppMate : job->opp);
                s.hand[p] = e->h[p].all;
            }
            int pen[4][128] = {};
            int extraPen[4][8] = {};
            int left[4] = {27, 27, 27, 27};
            uint32_t gid = static_cast<uint32_t>(d * 2 + side);

            for (int turn = 0; turn < 480 && !s.over(); ++turn) {
                int p = s.player;
                Hand &hh = e->h[p];
                hh.generate(s.hand[p], s.top, moves, job->level > 0, job->level == 0);
                Move chosen;
                bool isCand = ((p & 1) == side);
                if (moves.n == 1) {
                    chosen = moves.a[0];
                } else if (job->level == 0) {
                    Option ranked0[MAX_MOVES];
                    int rn = order(hh, s, moves, ranked0, true);
                    int cert = -1;
                    if ((isCand ? cCfg : oCfg).use_exit_cert > 0.5f && ranked0[0].value < 90.0f) {
                        Board vb = {};
                        for (int r = 0; r < 4; ++r) vb.hand[r] = s.hand[(p + r) & 3];
                        vb.top = s.top; vb.player = 0;
                        vb.owner = (s.owner < 0) ? -1 : ((s.owner - p) & 3);
                        vb.passes = s.passes;
                        vb.firstOut = (s.firstOut < 0) ? -1 : ((s.firstOut - p) & 3);
                        vb.secondOut = (s.secondOut < 0) ? -1 : ((s.secondOut - p) & 3);
                        vb.thirdOut = -1; vb.scale = s.scale; vb.levelFace = lf;
                        memcpy(vb.unplayed, s.unplayed, 16);
                        memcpy(vb.unplayed_sr, s.unplayed_sr, 52);
                        cert = findGuaranteedExitStatic(hh, vb, ranked0, rn);
                    }
                    chosen = (cert >= 0) ? moves.a[cert] : ranked0[0].m;
                } else {
                    int unseenSlots[81], ucnt = 0;
                    int relSize[4], relPen[128], relExtra[8];
                    for (int r = 0; r < 4; ++r) {
                        int seat = (p + r) & 3;
                        relSize[r] = popcnt(s.hand[seat]);
                        if (r > 0) {
                            Mask bm = s.hand[seat];
                            while (bm) {
                                Mask lo = lsb(bm);
                                unseenSlots[ucnt++] = e->h[seat].slot[ctz(lo)];
                                bm ^= lo;
                            }
                        }
                    }
                    memcpy(relPen, pen[p], sizeof(relPen));
                    memcpy(relExtra, extraPen[p], sizeof(relExtra));

                    Board vb = {};
                    vb.hand[0] = s.hand[p];
                    for (int r = 1; r < 4; ++r) vb.hand[r] = (1u << relSize[r]) - 1u;
                    vb.top = s.top;
                    vb.player = 0;
                    vb.owner = (s.owner < 0) ? -1 : ((s.owner - p) & 3);
                    vb.passes = s.passes;
                    vb.firstOut = (s.firstOut < 0) ? -1 : ((s.firstOut - p) & 3);
                    vb.secondOut = (s.secondOut < 0) ? -1 : ((s.secondOut - p) & 3);
                    vb.thirdOut = -1;
                    vb.scale = s.scale;
                    vb.levelFace = lf;
                    memcpy(vb.unplayed, s.unplayed, 16);
                    memcpy(vb.unplayed_sr, s.unplayed_sr, 52);

                    const float *rollW = isCand ? job->cand : job->opp;
                    for (int r = 0; r < 4; ++r) sub->h[r].w = rollW;
                    sub->h[0].setup(e->h[p].slot, 27, lf);
                    sub->h[0].all = s.hand[p];
                    RNG subRng = {splitmix64(rng.x ^ static_cast<uint64_t>(turn * 31 + p))};
                    int ix = sub->choose(vb, moves, unseenSlots, relSize, relPen, relExtra,
                                         subRng, job->level, isCand ? cCfg : oCfg, nullptr,
                                         true, false, job->distill, gid);
                    chosen = moves.a[ix];
                }

                if (!chosen.t) {
                    recordPassEvidence(pen, extraPen, p, s.owner, s.top, left[s.owner], left);
                } else {
                    left[p] -= popcnt(chosen.bits);
                }
                s.push(hh, chosen);
            }
            if (!s.over()) { free(sub); free(e); job->error = 2; return; }
            int base = 300;
            if ((s.firstOut ^ s.secondOut) & 1) {
                base = ((s.firstOut ^ s.thirdOut) & 1) ? 100 : 200;
            }
            bool candWin = ((s.firstOut & 1) == side);
            int signedBase = candWin ? base : -base;
            int finalScore = imin(2400, base * s.scale);
            int signedScore = candWin ? finalScore : -finalScore;
            if (candWin) ++wins;
            if (signedBase == 300) ++dwW;
            else if (signedBase == -300) ++dwL;
            sumBase += signedBase;
            sumScore += signedScore;
            // Win-first + balanced team rank fitness for phase-specialized training
            sumVal += (candWin ? 0.78 : -0.78)
                    + 0.17 * (static_cast<double>(signedBase) / 300.0)
                    + 0.05 * (static_cast<double>(signedScore) / 600.0);
        }
    }
    free(sub);
    free(e);
    job->sumValue = sumVal;
    job->sumScore = sumScore;
    job->sumBase = sumBase;
    job->wins = wins;
    job->dwWins = dwW;
    job->dwLosses = dwL;
}

#ifdef _WIN32
static DWORD WINAPI winThreadProc(LPVOID param) {
    runBatchWorker(static_cast<BatchJob *>(param));
    return 0;
}
#else
static void *posixThreadProc(void *param) {
    runBatchWorker(static_cast<BatchJob *>(param));
    return nullptr;
}
#endif

} // namespace

// ============================================================================
// Exported C ABI
// ============================================================================

API int gd_version() { return ENGINE_VERSION; }
API int gd_param_count() { return PARAMS; }

API int gd_generate(const int *hand, int n, int type, int rank, int level_face, int *out) {
    if (n < 1 || n > 27 || rank < 0 || rank > 15 || type < 0 || (type == 30 && rank < 2)
        || level_face < 0 || level_face > 12) return -1;
    for (int j = 0; j < n; ++j) if (hand[j] < 0 || hand[j] > 53) return -1;
    Hand h = {};
    h.setup(hand, n, level_face);
    MoveList moves;
    h.generate(h.all, {0, type, rank}, moves, true, false);
    for (int i = 0; i < moves.n; ++i) {
        out[3 * i] = static_cast<int>(moves.a[i].bits);
        out[3 * i + 1] = moves.a[i].t;
        out[3 * i + 2] = moves.a[i].r;
    }
    return moves.n;
}

API int gd_pick(
    const int *cards, const int *moves, int n, const int *info,
    const int *pen, const int *extraPen, uint64_t seed, int level,
    const float *weights, const float *searchCfg, float *out
) {
    if (!weights || n < 1 || n > MAX_MOVES || info[0] < 1 || level < 0 || level > 2) return -1;
    Board board = {};
    int total = 0;
    for (int p = 0; p < 4; ++p) {
        if (info[p] < 0 || info[p] > 27) return -1;
        total += info[p];
        board.hand[p] = (info[p] == 32) ? 0xFFFFFFFFu : ((1u << info[p]) - 1u);
    }
    if (total > 108) return -1;
    // Validate our own hand slots
    for (int j = 0; j < info[0]; ++j) {
        int c = cards[j];
        if (c < 0 || c > 53) return -1;
    }
    if (info[12] < 0 || info[12] > 12) return -1;
    int lf = info[12];
    int ws = wildSlotForLevel(lf);
    board.levelFace = lf;
    bool exactPool = (total > info[0] && cards[info[0]] >= 0);
    if (exactPool) {
        for (int j = 0; j < total; ++j) {
            int c = cards[j];
            if (c < 0 || c > 53) return -1;
            ++board.unplayed[rankOfSlot(c, lf)];
            if (c < 52 && c != ws) {
                ++board.unplayed_sr[(c & 3) * 13 + (c >> 2)];
            }
        }
    } else {
        if (level > 0) return -1;
        // Incomplete history: use conservative full-deck upper bound so low cards never look like bosses!
        for (int r = 0; r < 12; ++r) board.unplayed[r] = 8;
        board.unplayed[12] = 6;
        board.unplayed[13] = 2;
        board.unplayed[14] = 2;
        board.unplayed[15] = 2;
        for (int si = 0; si < 4; ++si) {
            for (int r = 0; r < 13; ++r) {
                board.unplayed_sr[si * 13 + r] = (si == 0 && r == lf) ? 0 : 2;
            }
        }
    }
    if (info[4] < 0 || info[5] < 0 || info[5] > 15 || info[6] < 0 || info[6] > 10 ||
        info[7] < -1 || info[7] > 3 || (info[4] && info[7] < 0) ||
        (info[4] == 30 && info[5] < 2) || info[8] < 0 || info[8] > 3 ||
        info[9] < -1 || info[9] > 3 || info[10] < -1 || info[10] > 3 ||
        info[11] < 1 || info[11] > 32 || (level && total == info[0])) {
        return -1;
    }
    board.top = {(info[6] == 0) ? 0u : ((1u << info[6]) - 1u), info[4], info[5]};
    board.owner = info[7];
    board.passes = info[8];
    board.firstOut = info[9];
    board.secondOut = info[10];
    board.thirdOut = -1;
    board.scale = info[11];

    MoveList root;
    root.n = n;
    for (int i = 0; i < n; ++i) {
        Move m = {static_cast<Mask>(moves[3 * i]), moves[3 * i + 1], moves[3 * i + 2]};
        if ((m.t > 7 && m.t < 20) || (m.bits & ~board.hand[0]) || (!m.bits != !m.t) ||
            m.r < 0 || m.r > 15 || (m.t > 0 && m.t < 20 && m.r >= 15) ||
            (m.t == 30 && m.r < 2) || m.t < 0 || m.t > 100 || (m.t > 44 && m.t != 100)) {
            return -1;
        }
        root.a[i] = m;
    }

    Engine *e = static_cast<Engine *>(calloc(1, sizeof(Engine)));
    if (!e) return -1;
    for (int i = 0; i < 4; ++i) e->h[i].w = weights;
    e->h[0].setup(cards, info[0], lf);
    RNG rng = {seed ? seed : 17ULL};
    SearchCfg cfg = defaultSearchCfg(searchCfg);
    int zeroPen[128] = {};
    int pick = e->choose(board, root, cards + info[0], info, pen ? pen : zeroPen,
                         extraPen, rng, level, cfg, out, exactPool, level >= 2);
    free(e);
    return pick;
}

API double gd_eval_batch_ex(
    const float *cand, const float *cand_mate, const float *opp, const float *opp_mate,
    int deals, uint64_t seed, int level, int level_mode, int num_threads,
    const float *cand_cfg, const float *opp_cfg, double *stats
) {
    if (!cand || !opp || deals < 1 || !seed) return -99.0;
    if (num_threads < 1) num_threads = 1;
    if (num_threads > 32) num_threads = 32;
    if (num_threads > deals) num_threads = deals;

    BatchJob jobs[32] = {};
    int per = deals / num_threads;
    int rem = deals % num_threads;
    int off = 0;
    for (int i = 0; i < num_threads; ++i) {
        int cnt = per + (i < rem ? 1 : 0);
        jobs[i].cand = cand;
        jobs[i].cand_mate = cand_mate;
        jobs[i].opp = opp;
        jobs[i].opp_mate = opp_mate;
        jobs[i].cand_cfg = cand_cfg;
        jobs[i].opp_cfg = opp_cfg;
        jobs[i].dealStart = off;
        jobs[i].dealEnd = off + cnt;
        jobs[i].seed = seed;
        jobs[i].level = level;
        jobs[i].levelMode = level_mode;
        jobs[i].distill = nullptr;
        off += cnt;
    }

    if (num_threads == 1) {
        runBatchWorker(&jobs[0]);
    } else {
#ifdef _WIN32
        HANDLE th[32] = {};
        for (int i = 0; i < num_threads; ++i) {
            th[i] = CreateThread(nullptr, 0, winThreadProc, &jobs[i], 0, nullptr);
        }
        WaitForMultipleObjects(static_cast<DWORD>(num_threads), th, TRUE, INFINITE);
        for (int i = 0; i < num_threads; ++i) CloseHandle(th[i]);
#else
        pthread_t th[32] = {};
        for (int i = 0; i < num_threads; ++i) {
            pthread_create(&th[i], nullptr, posixThreadProc, &jobs[i]);
        }
        for (int i = 0; i < num_threads; ++i) pthread_join(th[i], nullptr);
#endif
    }

    double sumVal = 0.0, sumScore = 0.0, sumBase = 0.0;
    int wins = 0, dwW = 0, dwL = 0;
    for (int i = 0; i < num_threads; ++i) {
        if (jobs[i].error) return -99.0;
        sumVal += jobs[i].sumValue;
        sumScore += jobs[i].sumScore;
        sumBase += jobs[i].sumBase;
        wins += jobs[i].wins;
        dwW += jobs[i].dwWins;
        dwL += jobs[i].dwLosses;
    }
    double games = static_cast<double>(deals * 2);
    if (stats) {
        stats[0] = wins / games;
        stats[1] = sumScore / games;
        stats[2] = sumBase / games;
        stats[3] = static_cast<double>(dwW - dwL) / deals;
    }
    return sumVal / games;
}

API double gd_eval_batch(
    const float *cand, const float *opp, int deals, uint64_t seed,
    int level, int num_threads, const float *cand_cfg, const float *opp_cfg,
    double *stats
) {
    return gd_eval_batch_ex(cand, nullptr, opp, nullptr, deals, seed, level, 12, num_threads, cand_cfg, opp_cfg, stats);
}

API int gd_collect_distill(
    const float *weights, const float *search_cfg, int deals, uint64_t seed,
    int level, int level_mode, int num_threads, int max_records, const char *out_path
) {
    if (!weights || !out_path || deals < 1 || !seed || max_records < 100) return -1;
    if (level < 1) level = 1;
    if (num_threads < 1) num_threads = 1;
    if (num_threads > 32) num_threads = 32;
    if (num_threads > deals) num_threads = deals;

    int capPer = imax(16, (max_records + num_threads - 1) / num_threads);
    DistillBuf bufs[32] = {};
    BatchJob jobs[32] = {};
    int per = deals / num_threads, rem = deals % num_threads, off = 0;
    for (int i = 0; i < num_threads; ++i) {
        bufs[i].data = static_cast<DistillRec *>(malloc(sizeof(DistillRec) * static_cast<size_t>(capPer)));
        bufs[i].count = 0;
        bufs[i].cap = bufs[i].data ? capPer : 0;
        int cnt = per + (i < rem ? 1 : 0);
        jobs[i].cand = weights;
        jobs[i].opp = weights;
        jobs[i].cand_cfg = search_cfg;
        jobs[i].opp_cfg = search_cfg;
        jobs[i].dealStart = off;
        jobs[i].dealEnd = off + cnt;
        jobs[i].seed = seed;
        jobs[i].level = level;
        jobs[i].levelMode = level_mode;
        jobs[i].distill = &bufs[i];
        off += cnt;
    }

    if (num_threads == 1) {
        runBatchWorker(&jobs[0]);
    } else {
#ifdef _WIN32
        HANDLE th[32] = {};
        for (int i = 0; i < num_threads; ++i) th[i] = CreateThread(nullptr, 0, winThreadProc, &jobs[i], 0, nullptr);
        WaitForMultipleObjects(static_cast<DWORD>(num_threads), th, TRUE, INFINITE);
        for (int i = 0; i < num_threads; ++i) CloseHandle(th[i]);
#else
        pthread_t th[32] = {};
        for (int i = 0; i < num_threads; ++i) pthread_create(&th[i], nullptr, posixThreadProc, &jobs[i]);
        for (int i = 0; i < num_threads; ++i) pthread_join(th[i], nullptr);
#endif
    }

    int totalRec = 0;
    for (int i = 0; i < num_threads; ++i) {
        if (!jobs[i].error) totalRec += bufs[i].count;
    }
    if (totalRec > max_records) totalRec = max_records;

    FILE *fp = fopen(out_path, "wb");
    if (!fp) {
        for (int i = 0; i < num_threads; ++i) free(bufs[i].data);
        return -2;
    }
    uint32_t hdr[4] = {0x47444D34u, 1u, static_cast<uint32_t>(totalRec), 0u};
    fwrite(hdr, sizeof(uint32_t), 4, fp);
    int written = 0;
    for (int i = 0; i < num_threads && written < totalRec; ++i) {
        int take = imin(bufs[i].count, totalRec - written);
        if (take > 0) fwrite(bufs[i].data, sizeof(DistillRec), static_cast<size_t>(take), fp);
        written += take;
    }
    fclose(fp);
    for (int i = 0; i < num_threads; ++i) free(bufs[i].data);
    return written;
}

API int gd_train_mlp(
    const char *data_path, const float *init_weights, float *out_weights,
    int epochs, float lr, float l2_reg, uint64_t seed, float *metrics_out
) {
    if (!data_path || !init_weights || !out_weights || epochs < 1) return -1;
    FILE *fp = fopen(data_path, "rb");
    if (!fp) return -2;
    uint32_t hdr[4] = {};
    if (fread(hdr, sizeof(uint32_t), 4, fp) != 4 || hdr[0] != 0x47444D34u || hdr[1] != 1u || hdr[2] < 100) {
        fclose(fp);
        return -3;
    }
    int nRec = static_cast<int>(hdr[2]);
    DistillRec *recs = static_cast<DistillRec *>(malloc(sizeof(DistillRec) * static_cast<size_t>(nRec)));
    if (!recs) { fclose(fp); return -4; }
    if (static_cast<int>(fread(recs, sizeof(DistillRec), static_cast<size_t>(nRec), fp)) != nRec) {
        free(recs);
        fclose(fp);
        return -5;
    }
    fclose(fp);

    memcpy(out_weights, init_weights, sizeof(float) * PARAMS);
    // Split 90/10 train/val by gameId hash so same game never leaks across split
    int *trainIdx = static_cast<int *>(malloc(sizeof(int) * static_cast<size_t>(nRec)));
    int *valIdx = static_cast<int *>(malloc(sizeof(int) * static_cast<size_t>(nRec)));
    if (!trainIdx || !valIdx) { free(trainIdx); free(valIdx); free(recs); return -6; }
    int nTr = 0, nVa = 0;
    for (int i = 0; i < nRec; ++i) {
        if ((splitmix64(recs[i].gameId ^ 0xA5A5A5A5ULL) % 10ULL) == 0ULL) valIdx[nVa++] = i;
        else trainIdx[nTr++] = i;
    }
    if (nTr < 50 || nVa < 20) {
        free(trainIdx); free(valIdx); free(recs);
        return -7;
    }

    // Initialize MLP weights (Xavier-like small init, small v_out so initial residual is near 0)
    RNG rng = {seed ? seed : 20261226ULL};
    float p[MLP_PARAMS];
    float m[MLP_PARAMS] = {};
    float v[MLP_PARAMS] = {};
    float grad[MLP_PARAMS];
    const int wsLen = MLP_HIDDEN * MLP_STATE_DIM;
    const int wmOff = wsLen;
    const int bhOff = wmOff + MLP_HIDDEN * MLP_MOVE_DIM;
    const int voOff = bhOff + MLP_HIDDEN;
    for (int i = 0; i < wsLen; ++i) p[i] = (rng.uniform() * 2.0f - 1.0f) * 0.18f;
    for (int i = 0; i < MLP_HIDDEN * MLP_MOVE_DIM; ++i) p[wmOff + i] = (rng.uniform() * 2.0f - 1.0f) * 0.20f;
    for (int i = 0; i < MLP_HIDDEN; ++i) {
        p[bhOff + i] = 0.0f;
        p[voOff + i] = (rng.uniform() * 2.0f - 1.0f) * 0.04f;
    }

    const float beta1 = 0.9f, beta2 = 0.999f, eps = 1e-8f;
    const int batchSize = 512;
    int step = 0;
    float bestValLoss = 1e9f;
    float bestP[MLP_PARAMS];
    memcpy(bestP, p, sizeof(p));
    float finalValAcc = 0.0f, baseValAcc = 0.0f;

    auto evalSplit = [&](const int *idxs, int count, const float *par, float &outLoss, float &outAcc, float &outBaseAcc) {
        double lossSum = 0.0, wSum = 0.0;
        double accSum = 0.0, baseSum = 0.0, accW = 0.0;
        for (int ii = 0; ii < count; ++ii) {
            const DistillRec &r = recs[idxs[ii]];
            float dq = r.qj - r.q0;
            float se = r.se > 0.08f ? r.se : 0.08f;
            float conf = fclamp(fabsf(dq) / se, 0.0f, 3.0f);
            if (conf < 0.05f) continue;
            float f0 = 0.0f, fj = 0.0f;
            for (int hi = 0; hi < MLP_HIDDEN; ++hi) {
                float zs = par[bhOff + hi];
                for (int si = 0; si < MLP_STATE_DIM; ++si) zs += par[hi * MLP_STATE_DIM + si] * r.S[si];
                float z0 = zs, zj = zs;
                int rowM = wmOff + hi * MLP_MOVE_DIM;
                for (int mi = 0; mi < MLP_MOVE_DIM; ++mi) {
                    z0 += par[rowM + mi] * r.M0[mi];
                    zj += par[rowM + mi] * r.Mj[mi];
                }
                f0 += par[voOff + hi] * tanhf(z0);
                fj += par[voOff + hi] * tanhf(zj);
            }
            float dLin = fclamp(r.linj - r.lin0, -2.5f, 2.5f);
            // Predict clipped Q-difference minus scaled linear prior gap using MLP residual
            float target = fclamp(dq, -0.80f, 0.80f);
            float pred = (fj - f0) + 0.08f * dLin;
            float err = pred - target;
            float ae = fabsf(err);
            float hub = (ae <= 0.25f) ? (0.5f * err * err) : (0.25f * (ae - 0.125f));
            lossSum += conf * hub;
            wSum += conf;
            if (fabsf(dq) > 0.6f * se) {
                accSum += (pred * dq > 0.0f) ? 1.0 : 0.0;
                baseSum += (dLin * dq > 0.0f) ? 1.0 : 0.0;
                accW += 1.0;
            }
        }
        outLoss = static_cast<float>(wSum > 0.0 ? lossSum / wSum : 1e9);
        outAcc = static_cast<float>(accW > 0.0 ? accSum / accW : 0.0);
        outBaseAcc = static_cast<float>(accW > 0.0 ? baseSum / accW : 0.0);
    };

    float trLoss = 0.0f, trAcc = 0.0f, trBase = 0.0f, vaLoss = 0.0f;
    evalSplit(valIdx, nVa, p, bestValLoss, finalValAcc, baseValAcc);

    for (int ep = 0; ep < epochs; ++ep) {
        // Fisher-Yates shuffle trainIdx
        for (int i = nTr - 1; i > 0; --i) {
            int j = rng.pick(i + 1);
            int tmp = trainIdx[i]; trainIdx[i] = trainIdx[j]; trainIdx[j] = tmp;
        }
        float curLr = lr * (0.20f + 0.80f * (1.0f - static_cast<float>(ep) / static_cast<float>(imax(1, epochs))));
        for (int start = 0; start < nTr; start += batchSize) {
            int end = imin(nTr, start + batchSize);
            memset(grad, 0, sizeof(grad));
            float wSum = 0.0f;
            for (int ii = start; ii < end; ++ii) {
                const DistillRec &r = recs[trainIdx[ii]];
                float dq = r.qj - r.q0;
                float se = r.se > 0.08f ? r.se : 0.08f;
                float conf = fclamp(fabsf(dq) / se, 0.0f, 3.0f);
                if (conf < 0.05f) continue;

                float a0[MLP_HIDDEN], aj[MLP_HIDDEN];
                float f0 = 0.0f, fj = 0.0f;
                for (int hi = 0; hi < MLP_HIDDEN; ++hi) {
                    float zs = p[bhOff + hi];
                    for (int si = 0; si < MLP_STATE_DIM; ++si) zs += p[hi * MLP_STATE_DIM + si] * r.S[si];
                    float z0 = zs, zj = zs;
                    int rowM = wmOff + hi * MLP_MOVE_DIM;
                    for (int mi = 0; mi < MLP_MOVE_DIM; ++mi) {
                        z0 += p[rowM + mi] * r.M0[mi];
                        zj += p[rowM + mi] * r.Mj[mi];
                    }
                    a0[hi] = tanhf(z0);
                    aj[hi] = tanhf(zj);
                    f0 += p[voOff + hi] * a0[hi];
                    fj += p[voOff + hi] * aj[hi];
                }
                float dLin = fclamp(r.linj - r.lin0, -2.5f, 2.5f);
                float target = fclamp(dq, -0.80f, 0.80f);
                float pred = (fj - f0) + 0.08f * dLin;
                float err = pred - target;
                float dLoss = conf * fclamp(err, -0.25f, 0.25f);
                wSum += conf;

                for (int hi = 0; hi < MLP_HIDDEN; ++hi) {
                    float daj = dLoss * p[voOff + hi] * (1.0f - aj[hi] * aj[hi]);
                    float da0 = -dLoss * p[voOff + hi] * (1.0f - a0[hi] * a0[hi]);
                    float das = daj + da0;
                    grad[voOff + hi] += dLoss * (aj[hi] - a0[hi]);
                    grad[bhOff + hi] += das;
                    int rowS = hi * MLP_STATE_DIM;
                    for (int si = 0; si < MLP_STATE_DIM; ++si) grad[rowS + si] += das * r.S[si];
                    int rowM = wmOff + hi * MLP_MOVE_DIM;
                    for (int mi = 0; mi < MLP_MOVE_DIM; ++mi) {
                        grad[rowM + mi] += daj * r.Mj[mi] + da0 * r.M0[mi];
                    }
                }
            }
            if (wSum < 1e-4f) continue;
            float invW = 1.0f / wSum;
            ++step;
            float bc1 = 1.0f - powf(beta1, static_cast<float>(step));
            float bc2 = 1.0f - powf(beta2, static_cast<float>(step));
            for (int i = 0; i < MLP_PARAMS; ++i) {
                float gi = grad[i] * invW + l2_reg * p[i];
                m[i] = beta1 * m[i] + (1.0f - beta1) * gi;
                v[i] = beta2 * v[i] + (1.0f - beta2) * gi * gi;
                float mh = m[i] / bc1;
                float vh = v[i] / bc2;
                p[i] -= curLr * mh / (sqrtf(vh) + eps);
                p[i] = fclamp(p[i], -2.5f, 2.5f);
            }
        }
        evalSplit(valIdx, nVa, p, vaLoss, finalValAcc, baseValAcc);
        if (vaLoss < bestValLoss) {
            bestValLoss = vaLoss;
            memcpy(bestP, p, sizeof(p));
        }
    }
    evalSplit(trainIdx, nTr, bestP, trLoss, trAcc, trBase);
    evalSplit(valIdx, nVa, bestP, vaLoss, finalValAcc, baseValAcc);
    memcpy(out_weights + MLP_WS_OFF, bestP, sizeof(float) * MLP_PARAMS);
    if (metrics_out) {
        metrics_out[0] = static_cast<float>(nTr);
        metrics_out[1] = static_cast<float>(nVa);
        metrics_out[2] = trLoss;
        metrics_out[3] = vaLoss;
        metrics_out[4] = trAcc;
        metrics_out[5] = finalValAcc;
        metrics_out[6] = baseValAcc;
    }
    free(trainIdx); free(valIdx); free(recs);
    return nRec;
}
