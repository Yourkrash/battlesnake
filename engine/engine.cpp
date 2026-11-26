// Battlesnake engine: bitboard minimax with alpha-beta and time control.
// Compiled as a shared library and called from server.py through ctypes.
//
// Rules implemented: standard 11x11 (also any board with <=126 cells):
//   - 4-neighbour movement, no wrapping
//   - movement removes the old tail first, then adds the new head
//   - feeding happens after movement: health is reset to 100 and one extra
//     segment is placed on top of the current tail (duplicate tail cell)
//   - head-to-head: longer snake survives, equal lengths both die
//   - health is reduced by one per turn; reaching zero without food is death

#include <cstdint>
#include <cstring>
#include <cmath>
#include <chrono>
#include <algorithm>
#include <cstdlib>

using U128 = unsigned __int128;

static const int MAXN = 128;
static const double INF = 1e18;
static const double WIN_VALUE = 1e7;

static inline U128 bit(int i) { return ((U128)1) << i; }
static inline bool hasbit(U128 m, int i) { return (bool)((m >> i) & 1); }

// ---------------------------------------------------------------------------
// Tunable evaluation weights.  Order is shared with bot.py / local/tune.py.
enum WeightIndex {
    W_LEN = 0,
    W_HEALTH,
    W_VORO,
    W_FOOD,
    W_MOB,
    W_TRAP,
    W_STARVE,
    W_HEAD,
    W_CENTER,
    W_URGENCY,
    W_EAT,
    W_N
};

static double gBaseWt[W_N] = {
    5.0,    // length difference
    0.25,   // health difference
    1.8,    // exclusive territory difference
    9.0,    // food closeness difference
    32.0,   // immediate mobility difference
    30.0,   // trapped / low-space penalty
    60.0,   // starvation risk
    0.5,    // head-to-head pressure
    0.5,    // centre control
    1.5,    // health urgency multiplier
    45.0    // bonus for actually eating (prevents "camp next to food")
};
static thread_local double gWt[W_N];

extern "C" void bs_set_params(const double* p, int n) {
    if (!p) return;
    for (int i = 0; i < n && i < W_N; ++i) gBaseWt[i] = p[i];
}

extern "C" int bs_num_params() { return W_N; }

// ---------------------------------------------------------------------------
static thread_local int gW = 11, gH = 11, gN = 121;
static thread_local U128 gAll = 0;
static const int gDx[4] = {0, 0, -1, 1};   // up, down, left, right
static const int gDy[4] = {1, -1, 0, 0};
static thread_local int gNbr[MAXN][4];

static inline int lowestBit(U128 x) {
    uint64_t lo = (uint64_t)x;
    if (lo) return __builtin_ctzll(lo);
    uint64_t hi = (uint64_t)(x >> 64);
    return 64 + __builtin_ctzll(hi);
}

static void initGeometry(int W, int H) {
    gW = W;
    gH = H;
    gN = W * H;
    gAll = (gN >= MAXN) ? ~(U128)0 : (bit(gN) - 1);
    for (int y = 0; y < H; ++y) {
        for (int x = 0; x < W; ++x) {
            int c = y * W + x;
            for (int d = 0; d < 4; ++d) {
                int nx = x + gDx[d], ny = y + gDy[d];
                gNbr[c][d] = (nx < 0 || nx >= W || ny < 0 || ny >= H)
                                 ? -1
                                 : ny * W + nx;
            }
        }
    }
}

static inline int manhattan(int a, int b) {
    return std::abs(a % gW - b % gW) + std::abs(a / gW - b / gW);
}

// ---------------------------------------------------------------------------
struct Snake {
    uint8_t body[MAXN];  // circular buffer, head-first order
    uint8_t hp;          // index of head inside body[]
    uint8_t len;
    uint8_t head;
    uint8_t tail;
    uint8_t dir;         // last movement direction, 4 = unknown
    int health;
};

struct State {
    U128 occ[2];
    uint8_t cnt[2][MAXN];  // body segment count per cell (duplicates matter)
    U128 food;
    Snake s[2];
    int turn;
};

static inline int tailIndex(const Snake& s) {
    return (s.hp + s.len - 1) % MAXN;
}

static inline void blockedAfterTails(const State& st, U128& blocked) {
    U128 o0 = st.occ[0], o1 = st.occ[1];
    uint8_t t0 = st.s[0].tail, t1 = st.s[1].tail;
    if (st.cnt[0][t0] == 1) o0 &= ~bit(t0);
    if (st.cnt[1][t1] == 1) o1 &= ~bit(t1);
    blocked = o0 | o1;
}

// ---------------------------------------------------------------------------
static int bfsDist(int start, U128 passable, uint8_t* dist) {
    for (int i = 0; i < gN; ++i) dist[i] = 255;
    int q[MAXN];
    int qh = 0, qt = 0;
    dist[start] = 0;
    q[qt++] = start;
    int cnt = 0;
    while (qh < qt) {
        int c = q[qh++];
        ++cnt;
        for (int d = 0; d < 4; ++d) {
            int nb = gNbr[c][d];
            if (nb < 0 || dist[nb] != 255) continue;
            if (!hasbit(passable, nb)) continue;
            dist[nb] = (uint8_t)(dist[c] + 1);
            q[qt++] = nb;
        }
    }
    return cnt;
}

static int safeMoveCount(const State& st, int i) {
    U128 blocked;
    blockedAfterTails(st, blocked);
    int cnt = 0;
    for (int d = 0; d < 4; ++d) {
        int nh = gNbr[st.s[i].head][d];
        if (nh >= 0 && !hasbit(blocked, nh)) ++cnt;
    }
    return cnt;
}

// ---------------------------------------------------------------------------
// Static evaluation, always from the point of view of snake 0 (us).
static double evalState(const State& st) {
    const Snake& A = st.s[0];
    const Snake& B = st.s[1];
    double score = 0.0;

    score += gWt[W_LEN] * (double)(A.len - B.len);
    score += gWt[W_HEALTH] * (double)(A.health - B.health);

    U128 occA = st.occ[0], occB = st.occ[1];
    U128 freeMask = gAll & ~(occA | occB);
    // A tail segment that is the only one on its cell will move away next turn.
    if (st.cnt[0][A.tail] == 1) freeMask |= bit(A.tail);
    if (st.cnt[1][B.tail] == 1) freeMask |= bit(B.tail);

    uint8_t dA[MAXN], dB[MAXN];
    int areaA = bfsDist(A.head, freeMask, dA);
    int areaB = bfsDist(B.head, freeMask, dB);

    // Voronoi ownership of empty cells.
    int vA = 0, vB = 0;
    for (int c = 0; c < gN; ++c) {
        if (!hasbit(freeMask, c)) continue;
        int a = dA[c], b = dB[c];
        if (a < 255 && (b == 255 || a < b)) ++vA;
        else if (b < 255 && (a == 255 || b < a)) ++vB;
    }
    score += gWt[W_VORO] * (double)(vA - vB);

    // Food proximity and starvation use the distance over empty cells.
    double closeA = 0.0, closeB = 0.0;
    int nearA = 999, nearB = 999;
    U128 fbits = st.food;
    while (fbits) {
        int c = lowestBit(fbits);
        fbits &= fbits - 1;
        if (dA[c] < 255) {
            closeA += 6.0 / (1.0 + (double)dA[c]);
            nearA = std::min(nearA, (int)dA[c]);
        }
        if (dB[c] < 255) {
            closeB += 6.0 / (1.0 + (double)dB[c]);
            nearB = std::min(nearB, (int)dB[c]);
        }
    }
    double healthLowA = std::max(0.0, 45.0 - (double)A.health);
    double healthLowB = std::max(0.0, 45.0 - (double)B.health);
    double urgency = gWt[W_URGENCY] *
                     (1.0 + (healthLowA + healthLowB) / 45.0);
    score += gWt[W_FOOD] * urgency * (closeA - closeB);

    // Starvation risk: if we cannot reach any food before health runs out.
    if (A.health < 50) {
        if (nearA == 999) {
            score -= gWt[W_STARVE] * (double)(60 - A.health);
        } else {
            int slack = nearA - (A.health - 1);
            if (slack > 0) score -= gWt[W_STARVE] * (double)slack;
        }
    }
    if (B.health < 50) {
        if (nearB == 999) {
            score += gWt[W_STARVE] * (double)(60 - B.health);
        } else {
            int slack = nearB - (B.health - 1);
            if (slack > 0) score += gWt[W_STARVE] * (double)slack;
        }
    }

    // Empty cells are the real breathing room.  A long snake that can only
    // see very few empty cells is in danger even if its own body is large.
    // Self-trapping is the most common cause of death in long duels, so this
    // term uses the full remaining length instead of a fraction of it.
    int emptySlackA = areaA - A.len;
    int emptySlackB = areaB - B.len;
    if (emptySlackA < 0)
        score -= gWt[W_TRAP] * (double)(-emptySlackA);
    if (emptySlackB < 0)
        score += gWt[W_TRAP] * (double)(-emptySlackB);
    if (areaA <= 1 && A.len > 2) score -= 2500.0;
    if (areaB <= 1 && B.len > 2) score += 2500.0;

    // Immediate mobility.
    int mobA = safeMoveCount(st, 0);
    int mobB = safeMoveCount(st, 1);
    score += gWt[W_MOB] * (double)(mobA - mobB);
    if (mobA == 0 && mobB > 0) score -= 3000.0;
    if (mobB == 0 && mobA > 0) score += 3000.0;

    // Head-to-head pressure.
    int hd = manhattan(A.head, B.head);
    if (hd == 1) {
        if (A.len > B.len) score += gWt[W_HEAD] * 30.0;
        else if (A.len < B.len) score -= gWt[W_HEAD] * 60.0;
    }

    // Slight preference for the centre.
    int cx = gW / 2, cy = gH / 2;
    int cA = std::abs(A.head % gW - cx) + std::abs(A.head / gW - cy);
    int cB = std::abs(B.head % gW - cx) + std::abs(B.head / gW - cy);
    score += gWt[W_CENTER] * (double)(cB - cA);

    return score;
}

// ---------------------------------------------------------------------------
struct StepResult {
    bool terminal;
    double value;
};

static bool applyMove(const State& in, int mv0, int mv1, State& out,
                      double& termValue, int maxTurns) {
    int nh[2];
    bool inb[2], eat[2];
    for (int i = 0; i < 2; ++i) {
        nh[i] = gNbr[in.s[i].head][i == 0 ? mv0 : mv1];
        inb[i] = nh[i] >= 0;
        eat[i] = inb[i] && hasbit(in.food, nh[i]);
    }

    U128 blocked;
    blockedAfterTails(in, blocked);

    bool dead[2] = {false, false};
    bool bodyHit[2] = {false, false};
    for (int i = 0; i < 2; ++i) {
        if (!inb[i]) bodyHit[i] = true;
        else if (hasbit(blocked, nh[i])) bodyHit[i] = true;
    }

    if (inb[0] && inb[1] && nh[0] == nh[1]) {
        if (bodyHit[0] || bodyHit[1]) {
            dead[0] = dead[1] = true;
        } else {
            if (in.s[0].len > in.s[1].len) dead[1] = true;
            else if (in.s[1].len > in.s[0].len) dead[0] = true;
            else dead[0] = dead[1] = true;
        }
    } else {
        dead[0] = bodyHit[0];
        dead[1] = bodyHit[1];
    }

    // Starvation: movement costs one health; food is consumed afterwards and
    // can save a snake that would otherwise reach zero.
    for (int i = 0; i < 2; ++i) {
        if (dead[i]) continue;
        if (!eat[i] && in.s[i].health - 1 <= 0) dead[i] = true;
    }

    if (dead[0] || dead[1]) {
        if (dead[0] && dead[1]) termValue = 0.0;
        else if (dead[1]) termValue = WIN_VALUE;
        else termValue = -WIN_VALUE;
        return true;
    }

    out = in;
    for (int i = 0; i < 2; ++i) {
        int mv = (i == 0) ? mv0 : mv1;
        Snake& s = out.s[i];

        // Movement: always remove one tail segment.
        uint8_t tOld = in.s[i].tail;
        if (out.cnt[i][tOld] > 0) --out.cnt[i][tOld];
        if (out.cnt[i][tOld] == 0) out.occ[i] &= ~bit(tOld);

        // Add the new head.
        int nhp = (in.s[i].hp + MAXN - 1) % MAXN;
        s.hp = (uint8_t)nhp;
        s.body[nhp] = (uint8_t)nh[i];
        if (out.cnt[i][nh[i]] < 255) ++out.cnt[i][nh[i]];
        out.occ[i] |= bit(nh[i]);
        s.head = (uint8_t)nh[i];
        s.len = in.s[i].len;
        s.dir = (uint8_t)mv;
        s.tail = s.body[(nhp + s.len - 1) % MAXN];

        // Health.
        int h = in.s[i].health - 1;
        if (eat[i]) h = 100;
        s.health = h;

        // Feeding: additional segment on top of the current tail.  The cap is
        // only a safety net; a real 11x11 snake never gets this long.
        if (eat[i] && in.s[i].len < MAXN - 2) {
            uint8_t tCell = s.tail;
            int idx = (nhp + s.len) % MAXN;
            s.body[idx] = tCell;
            if (out.cnt[i][tCell] < 255) ++out.cnt[i][tCell];
            out.occ[i] |= bit(tCell);
            s.len = (uint8_t)(in.s[i].len + 1);
            s.tail = tCell;
        }
    }

    for (int i = 0; i < 2; ++i) {
        if (eat[i]) out.food &= ~bit(nh[i]);
    }
    out.turn = in.turn + 1;

    if (maxTurns > 0 && out.turn >= maxTurns) {
        if (out.s[0].len > out.s[1].len) termValue = WIN_VALUE;
        else if (out.s[1].len > out.s[0].len) termValue = -WIN_VALUE;
        else termValue = 0.0;
        return true;
    }
    return false;
}

// ---------------------------------------------------------------------------
static int genMoves(const State& st, int i, int outMoves[4]) {
    U128 blocked;
    blockedAfterTails(st, blocked);
    int n = 0;
    int fallback[4];
    int nf = 0;
    for (int d = 0; d < 4; ++d) {
        int nh = gNbr[st.s[i].head][d];
        fallback[nf++] = d;
        if (nh < 0) continue;
        if (hasbit(blocked, nh)) continue;
        outMoves[n++] = d;
    }
    if (n == 0) {
        for (int k = 0; k < nf; ++k) outMoves[n++] = fallback[k];
    }
    return n;
}

static int moveHeuristic(const State& st, int i, int d, U128 blocked) {
    int nh = gNbr[st.s[i].head][d];
    if (nh < 0) return -1000000;
    int h = 0;
    if (hasbit(st.food, nh)) h += 20000;
    if (hasbit(blocked, nh)) h -= 50000;

    int freeN = 0;
    for (int k = 0; k < 4; ++k) {
        int nb = gNbr[nh][k];
        if (nb >= 0 && !hasbit(blocked, nb)) ++freeN;
    }
    h += freeN * 60;

    int cx = gW / 2, cy = gH / 2;
    h -= (std::abs(nh % gW - cx) + std::abs(nh / gW - cy)) * 2;

    int other = 1 - i;
    int oh = st.s[other].head;
    int dist = manhattan(nh, oh);
    if (dist == 1) {
        if (st.s[i].len > st.s[other].len) h += 150;
        else h -= 250;
    }
    if (st.s[i].health < 40) {
        int best = 999;
        U128 fbits = st.food;
        while (fbits) {
            int c = lowestBit(fbits);
            fbits &= fbits - 1;
            best = std::min(best, manhattan(nh, c));
        }
        if (best < 999) h -= best * 12;
    }
    return h;
}

static void orderMoves(const State& st, int i, int* moves, int n) {
    if (n <= 1) return;
    U128 blocked;
    blockedAfterTails(st, blocked);
    int score[4];
    for (int k = 0; k < n; ++k) score[k] = moveHeuristic(st, i, moves[k], blocked);
    for (int a = 0; a < n; ++a) {
        int best = a;
        for (int b = a + 1; b < n; ++b)
            if (score[b] > score[best]) best = b;
        if (best != a) {
            std::swap(moves[a], moves[best]);
            std::swap(score[a], score[best]);
        }
    }
}

// ---------------------------------------------------------------------------
static thread_local std::chrono::steady_clock::time_point gDeadline;
static thread_local bool gTimeUp = false;
static thread_local uint64_t gNodes = 0;
static thread_local int gLastDepth = 0;
static thread_local uint64_t gLastNodes = 0;
static thread_local double gLastValue = 0.0;

static inline bool checkTime() {
    if ((++gNodes & 511) == 0) {
        if (std::chrono::steady_clock::now() >= gDeadline) gTimeUp = true;
    }
    return gTimeUp;
}

static inline double eatReward(const State& st, int mv0, int mv1, int depth) {
    double scale = 1.0 + 0.05 * (double)depth;
    double r = 0.0;
    int h0 = gNbr[st.s[0].head][mv0];
    if (h0 >= 0 && hasbit(st.food, h0)) r += gWt[W_EAT] * scale;
    int h1 = gNbr[st.s[1].head][mv1];
    if (h1 >= 0 && hasbit(st.food, h1)) r -= gWt[W_EAT] * scale;
    return r;
}

static double searchMax(const State& st, int depth, double alpha, double beta,
                        int maxTurns) {
    if (gTimeUp) return 0.0;
    if (checkTime()) return 0.0;
    if (depth <= 0) return evalState(st);

    int mA[4], mB[4];
    int nA = genMoves(st, 0, mA);
    int nB = genMoves(st, 1, mB);
    orderMoves(st, 0, mA, nA);
    orderMoves(st, 1, mB, nB);

    double best = -INF;
    for (int ia = 0; ia < nA; ++ia) {
        double worst = INF;
        for (int ib = 0; ib < nB; ++ib) {
            State ns;
            double tv = 0.0;
            bool term = applyMove(st, mA[ia], mB[ib], ns, tv, maxTurns);
            double v;
            if (term) {
                if (tv > 0) v = tv + depth * 0.01;
                else if (tv < 0) v = tv - depth * 0.01;
                else v = 0.0;
            } else {
                double nb = std::min(beta, worst);
                v = eatReward(st, mA[ia], mB[ib], depth) +
                    searchMax(ns, depth - 1, alpha, nb, maxTurns);
            }
            if (gTimeUp) return 0.0;
            if (v < worst) worst = v;
            if (worst <= alpha) break;
        }
        if (worst > best) best = worst;
        if (best > alpha) alpha = best;
        if (alpha >= beta) break;
    }
    return best;
}

static thread_local uint64_t gRng = 0;
static inline uint64_t nextRand() {
    if (gRng == 0) {
        gRng = (uint64_t)std::chrono::steady_clock::now()
                   .time_since_epoch()
                   .count() ^
               (uint64_t)(uintptr_t)&gRng;
    }
    gRng ^= gRng << 13;
    gRng ^= gRng >> 7;
    gRng ^= gRng << 17;
    return gRng;
}

static bool searchRoot(const State& st, int depth, int& bestMove,
                       double& bestValue, int maxTurns) {
    int mA[4], mB[4];
    int nA = genMoves(st, 0, mA);
    int nB = genMoves(st, 1, mB);
    orderMoves(st, 0, mA, nA);
    orderMoves(st, 1, mB, nB);

    double alpha = -INF, beta = INF;
    double best = -INF;
    int bm = mA[0];
    int tieMoves[4];
    int nTies = 0;

    for (int ia = 0; ia < nA; ++ia) {
        double worst = INF;
        bool exact = true;
        for (int ib = 0; ib < nB; ++ib) {
            State ns;
            double tv = 0.0;
            bool term = applyMove(st, mA[ia], mB[ib], ns, tv, maxTurns);
            double v;
            if (term) {
                if (tv > 0) v = tv + depth * 0.01;
                else if (tv < 0) v = tv - depth * 0.01;
                else v = 0.0;
            } else {
                double nb = std::min(beta, worst);
                v = eatReward(st, mA[ia], mB[ib], depth) +
                    searchMax(ns, depth - 1, alpha, nb, maxTurns);
            }
            if (gTimeUp) return false;
            if (v < worst) worst = v;
            if (worst <= alpha) {
                exact = false;
                break;
            }
        }
        if (worst > best + 1e-9) {
            best = worst;
            bm = mA[ia];
            nTies = 1;
            tieMoves[0] = mA[ia];
        } else if (exact && std::abs(worst - best) <= 1e-9 && nTies < 4) {
            tieMoves[nTies++] = mA[ia];
        }
        if (best > alpha) alpha = best;
        if (alpha >= beta) break;
    }
    if (nTies > 1) bm = tieMoves[nextRand() % nTies];
    bestMove = bm;
    bestValue = best;
    return true;
}

// ---------------------------------------------------------------------------
static inline int dirFromDelta(int dx, int dy) {
    if (dx == 0 && dy == 1) return 0;
    if (dx == 0 && dy == -1) return 1;
    if (dx == -1 && dy == 0) return 2;
    if (dx == 1 && dy == 0) return 3;
    return 4;
}

extern "C" {

// Returns direction 0=up, 1=down, 2=left, 3=right.
int bs_decide(int W, int H,
              int myHealth, const int* myBody, int myLen,
              int oppHealth, const int* oppBody, int oppLen,
              const int* food, int nFood,
              int turn, int timeMs, int maxTurns,
              const double* params, int nParams) {
    if (W <= 0 || H <= 0 || W * H > MAXN - 2 || myLen <= 0 ||
        myLen > MAXN - 2 || oppLen <= 0 || oppLen > MAXN - 2) {
        return 0;
    }
    initGeometry(W, H);
    if (timeMs < 20) timeMs = 20;
    if (timeMs > 480) timeMs = 480;

    if (params && nParams > 0) {
        for (int i = 0; i < nParams && i < W_N; ++i) gWt[i] = params[i];
    } else {
        for (int i = 0; i < W_N; ++i) gWt[i] = gBaseWt[i];
    }

    State st;
    std::memset(&st, 0, sizeof(st));
    st.turn = turn;
    st.food = 0;

    const int* bodies[2] = {myBody, oppBody};
    int lens[2] = {myLen, oppLen};
    int health[2] = {myHealth, oppHealth};

    for (int i = 0; i < 2; ++i) {
        Snake& s = st.s[i];
        s.hp = 0;
        s.len = (uint8_t)lens[i];
        for (int k = 0; k < lens[i]; ++k) {
            int cell = bodies[i][k];
            if (cell < 0 || cell >= gN) cell = 0;
            s.body[k] = (uint8_t)cell;
            ++st.cnt[i][cell];
            st.occ[i] |= bit(cell);
        }
        s.head = s.body[0];
        s.tail = s.body[lens[i] - 1];
        s.health = health[i];
        s.dir = 4;
        if (lens[i] >= 2) {
            int hx = s.head % gW, hy = s.head / gW;
            int nx = s.body[1] % gW, ny = s.body[1] / gW;
            s.dir = (uint8_t)dirFromDelta(hx - nx, hy - ny);
        }
    }

    for (int k = 0; k < nFood; ++k) {
        int cell = food[k];
        if (cell >= 0 && cell < gN) st.food |= bit(cell);
    }

    // Always have a legal-ish fallback.
    int moves[4];
    int n = genMoves(st, 0, moves);
    orderMoves(st, 0, moves, n);
    int fallback = moves[0];

    gDeadline = std::chrono::steady_clock::now() +
                std::chrono::milliseconds(timeMs);
    gTimeUp = false;
    gNodes = 0;

    int bestMove = fallback;
    for (int depth = 1; depth <= 18; ++depth) {
        int bm = fallback;
        double bv = 0.0;
        bool ok = searchRoot(st, depth, bm, bv, maxTurns);
        if (!ok) break;
        bestMove = bm;
        gLastDepth = depth;
        gLastValue = bv;
        if (bv > WIN_VALUE * 0.5) break;
        if (gTimeUp) break;
        if (std::chrono::steady_clock::now() >= gDeadline) break;
    }
    gLastNodes = gNodes;
    if (bestMove < 0 || bestMove > 3) bestMove = fallback;
    return bestMove;
}

int bs_last_depth() { return gLastDepth; }
unsigned long long bs_last_nodes() { return (unsigned long long)gLastNodes; }
double bs_last_value() { return gLastValue; }

}  // extern "C"
