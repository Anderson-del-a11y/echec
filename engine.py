# -*- coding: utf-8 -*-
"""
engine.py — Moteur d'échecs rapide et autonome (sans Pygame), utilisé par l'IA et par l'aide.

Pourquoi un moteur à part ?  L'ancien minimax travaillait directement sur les objets Pygame du
plateau (lents) : impossible d'aller au-delà de 3 demi-coups. Ici le plateau est une simple
liste de 64 entiers, avec :
  - alpha-bêta en négamax, approfondissement itératif, table de transposition (Zobrist)
  - tri des coups (coup de la table, captures MVV-LVA, coups « killer », historique)
  - recherche de quiétude (captures), extension d'échec, coup nul, réductions tardives
  - évaluation : matériel + tables de position, roi (milieu / finale), « mop-up » (pousser le
    roi adverse vers le bord quand on est largement devant → mats plus rapides)

Mêmes règles que le jeu (voir rules.py) : roque (si droits), prise en passant, promotion
(l'IA promeut toujours en Dame), fin de partie : mat, pat, ou rois seuls / roi + un fou ou un
cavalier contre roi (nulle). Pas de règle de répétition ni des 50 coups (le jeu n'en a pas).

Niveaux de profondeur (paramètre `depth`) :
  1, 2   : recherche pure de 1 / 2 demi-coups, sans quiétude (comportement « historique », facile)
  3      : 3 demi-coups + quiétude
  4, 5.. : + extension d'échec, coup nul et réductions (plus on monte, plus l'IA joue en profondeur)
Le résultat ne dépend que de la profondeur (pas de l'horloge) : les niveaux sont reproductibles.
Un « délai de sécurité » optionnel évite qu'un téléphone lent ne reste figé.
"""
import random
import time

# ── Pièces : blanc > 0, noir < 0 ───────────────────────────────────────────────
P, N, B, R, Q, K = 1, 2, 3, 4, 5, 6
NAMES = {P: "Pawn", N: "Knight", B: "Bishop", R: "Rook", Q: "Queen", K: "King"}
CODES = {v: k for k, v in NAMES.items()}
FEN_CODES = {"p": P, "n": N, "b": B, "r": R, "q": Q, "k": K}

VALUE = {P: 100, N: 320, B: 330, R: 500, Q: 900, K: 0}
NPM_VALUE = {P: 0, N: 320, B: 330, R: 500, Q: 900, K: 0}      # matériel « lourd » (hors pions)
MATE = 100000
INF = 10 ** 9
WHITE, BLACK = 1, -1

# ── Tables de position (vue des Blancs, ligne 0 = rangée 8) ────────────────────────
_PST = {
    P: [[0, 0, 0, 0, 0, 0, 0, 0], [50, 50, 50, 50, 50, 50, 50, 50], [10, 10, 20, 30, 30, 20, 10, 10],
        [5, 5, 10, 25, 25, 10, 5, 5], [0, 0, 0, 20, 20, 0, 0, 0], [5, -5, -10, 0, 0, -10, -5, 5],
        [5, 10, 10, -20, -20, 10, 10, 5], [0, 0, 0, 0, 0, 0, 0, 0]],
    N: [[-50, -40, -30, -30, -30, -30, -40, -50], [-40, -20, 0, 0, 0, 0, -20, -40],
        [-30, 0, 10, 15, 15, 10, 0, -30], [-30, 5, 15, 20, 20, 15, 5, -30],
        [-30, 0, 15, 20, 20, 15, 0, -30], [-30, 5, 10, 15, 15, 10, 5, -30],
        [-40, -20, 0, 5, 5, 0, -20, -40], [-50, -40, -30, -30, -30, -30, -40, -50]],
    B: [[-20, -10, -10, -10, -10, -10, -10, -20], [-10, 0, 0, 0, 0, 0, 0, -10],
        [-10, 0, 5, 10, 10, 5, 0, -10], [-10, 5, 5, 10, 10, 5, 5, -10],
        [-10, 0, 10, 10, 10, 10, 0, -10], [-10, 10, 10, 10, 10, 10, 10, -10],
        [-10, 5, 0, 0, 0, 0, 5, -10], [-20, -10, -10, -10, -10, -10, -10, -20]],
    R: [[0, 0, 0, 0, 0, 0, 0, 0], [5, 10, 10, 10, 10, 10, 10, 5], [-5, 0, 0, 0, 0, 0, 0, -5],
        [-5, 0, 0, 0, 0, 0, 0, -5], [-5, 0, 0, 0, 0, 0, 0, -5], [-5, 0, 0, 0, 0, 0, 0, -5],
        [-5, 0, 0, 0, 0, 0, 0, -5], [0, 0, 0, 5, 5, 0, 0, 0]],
    Q: [[-20, -10, -10, -5, -5, -10, -10, -20], [-10, 0, 0, 0, 0, 0, 0, -10],
        [-10, 0, 5, 5, 5, 5, 0, -10], [-5, 0, 5, 5, 5, 5, 0, -5], [0, 0, 5, 5, 5, 5, 0, -5],
        [-10, 5, 5, 5, 5, 5, 0, -10], [-10, 0, 5, 0, 0, 0, 0, -10],
        [-20, -10, -10, -5, -5, -10, -10, -20]],
}
_KING_MG = [[-30, -40, -40, -50, -50, -40, -40, -30]] * 4 + [
    [-20, -30, -30, -40, -40, -30, -30, -20], [-10, -20, -20, -20, -20, -20, -20, -10],
    [20, 20, 0, 0, 0, 0, 20, 20], [20, 30, 10, 0, 0, 10, 30, 20]]
_KING_EG = [[-50, -30, -30, -30, -30, -30, -30, -50], [-30, -20, -10, -10, -10, -10, -20, -30],
            [-30, -10, 20, 30, 30, 20, -10, -30], [-30, -10, 30, 40, 40, 30, -10, -30],
            [-30, -10, 30, 40, 40, 30, -10, -30], [-30, -10, 20, 30, 30, 20, -10, -30],
            [-30, -30, 0, 0, 0, 0, -30, -30], [-50, -30, -30, -30, -30, -30, -30, -50]]

# PSQ[code][sq] : valeur du point de vue des Blancs (noir = négatif)
PSQ = {}
for _t in (P, N, B, R, Q):
    PSQ[_t] = [VALUE[_t] + _PST[_t][s >> 3][s & 7] for s in range(64)]
    PSQ[-_t] = [-(VALUE[_t] + _PST[_t][7 - (s >> 3)][s & 7]) for s in range(64)]
PSQ[K] = [0] * 64
PSQ[-K] = [0] * 64
KMG = [_KING_MG[s >> 3][s & 7] for s in range(64)]                 # roi blanc
KMG_B = [_KING_MG[7 - (s >> 3)][s & 7] for s in range(64)]         # roi noir
KEG = [_KING_EG[s >> 3][s & 7] for s in range(64)]
KEG_B = [_KING_EG[7 - (s >> 3)][s & 7] for s in range(64)]
CMD = [max(3 - (s >> 3), (s >> 3) - 4) + max(3 - (s & 7), (s & 7) - 4) for s in range(64)]   # distance au centre

# ── Zobrist ────────────────────────────────────────────────────────────────────
_rng = random.Random(20240607)
ZP = {c: [_rng.getrandbits(64) for _ in range(64)] for c in (-6, -5, -4, -3, -2, -1, 1, 2, 3, 4, 5, 6)}
ZCASTLE = [_rng.getrandbits(64) for _ in range(16)]
ZEP = [_rng.getrandbits(64) for _ in range(65)]
ZSIDE = _rng.getrandbits(64)

# ── Tables de déplacement ──────────────────────────────────────────────────────
def _on(r, c):
    return 0 <= r < 8 and 0 <= c < 8

KNIGHT_T = [[(s >> 3) * 8 + 0 for _ in ()] for s in range(64)]
KNIGHT_T, KING_T, RAYS = [], [], []
PAWN_FROM = {WHITE: [], BLACK: []}     # PAWN_FROM[couleur][sq] : cases d'où un pion de cette couleur attaque sq
for _s in range(64):
    _r, _c = _s >> 3, _s & 7
    KNIGHT_T.append([(_r + dr) * 8 + _c + dc for dr, dc in
                     ((-2, 1), (-2, -1), (-1, 2), (-1, -2), (1, 2), (1, -2), (2, 1), (2, -1))
                     if _on(_r + dr, _c + dc)])
    KING_T.append([(_r + dr) * 8 + _c + dc for dr, dc in
                   ((-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1))
                   if _on(_r + dr, _c + dc)])
    rays = []
    for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)):
        ray, rr, cc = [], _r + dr, _c + dc
        while _on(rr, cc):
            ray.append(rr * 8 + cc)
            rr += dr
            cc += dc
        rays.append(ray)
    RAYS.append(rays)
    # un pion blanc en (r+1, c±1) attaque (r, c) ; un pion noir en (r-1, c±1)
    PAWN_FROM[WHITE].append([(_r + 1) * 8 + _c + dc for dc in (-1, 1) if _on(_r + 1, _c + dc)])
    PAWN_FROM[BLACK].append([(_r - 1) * 8 + _c + dc for dc in (-1, 1) if _on(_r - 1, _c + dc)])
ROOK_RAYS = [r[0:4] for r in RAYS]
BISHOP_RAYS = [r[4:8] for r in RAYS]
ALL_RAYS = RAYS

CASTLE_MASK = [15] * 64
CASTLE_MASK[60] = 15 & ~3
CASTLE_MASK[63] = 15 & ~1
CASTLE_MASK[56] = 15 & ~2
CASTLE_MASK[4] = 15 & ~12
CASTLE_MASK[7] = 15 & ~4
CASTLE_MASK[0] = 15 & ~8

_CAP_ORDER = {P: 1, N: 2, B: 3, R: 4, Q: 5, K: 6}


class Timeout(Exception):
    pass


def sq_name(s):
    return "abcdefgh"[s & 7] + str(8 - (s >> 3))


def move_str(m):
    return sq_name(m & 63) + sq_name((m >> 6) & 63) + ("q" if m >> 12 else "")


class Engine:
    """Position + recherche. Les coups sont des entiers : from | to << 6 | promotion << 12."""

    def __init__(self):
        self.b = [0] * 64
        self.side = WHITE
        self.castle = 0
        self.ep = -1
        self.ksq = [-1, -1]            # [roi blanc, roi noir]
        self.score = 0                 # matériel + tables, point de vue des Blancs
        self.wmat = 0
        self.bmat = 0                  # matériel (pions compris, sans le roi)
        self.wnpm = 0
        self.bnpm = 0                  # matériel lourd (sans pions)
        self.ncnt = 0                  # pièces hors rois
        self.key = 0
        self.stack = []
        self.tt = {}
        self.killers = [[0, 0] for _ in range(64)]
        self.history = {}
        self.nodes = 0
        self.deadline = None
        self.cfg = (False, False, False, False)

    # ── Construction ──────────────────────────────────────────────────────────
    @classmethod
    def from_placement(cls, placement, side=WHITE, castle=0, ep=-1):
        e = cls()
        for r, rank in enumerate(placement.split("/")):
            c = 0
            for ch in rank:
                if ch.isdigit():
                    c += int(ch)
                else:
                    code = FEN_CODES[ch.lower()]
                    e.b[r * 8 + c] = code if ch.isupper() else -code
                    c += 1
        e.side, e.castle, e.ep = side, castle, ep
        e._recompute()
        return e

    @classmethod
    def from_game(cls, game, side):
        """Construit la position à partir d'un objet Game (plateau Pygame). side = WHITE/BLACK du jeu."""
        e = cls()
        grid = game.board.board
        wk = bk = None
        for r in range(8):
            for c in range(8):
                p = grid[r][c]
                if p != 0:
                    code = CODES[p.type]
                    e.b[r * 8 + c] = code if p.color == "white" else -code
        e.side = WHITE if side == "white" else BLACK
        # droits de roque : roi et tour d'origine encore intacts
        cs = 0
        for home, kbit, qbit, col in ((7, 1, 2, "white"), (0, 4, 8, "black")):
            king = grid[home][4]
            if king != 0 and king.type == "King" and king.color == col and not king.has_moved:
                rk = grid[home][7]
                if rk != 0 and rk.type == "Rook" and rk.color == col and not rk.has_moved:
                    cs |= kbit
                rq = grid[home][0]
                if rq != 0 and rq.type == "Rook" and rq.color == col and not rq.has_moved:
                    cs |= qbit
        e.castle = cs
        # prise en passant : pion adverse marqué « vulnérable »
        ep = -1
        for r in range(8):
            for c in range(8):
                p = grid[r][c]
                if p != 0 and p.type == "Pawn" and getattr(p, "en_passant_vulnerable", False):
                    if p.color != side:                     # le trait est à `side` : c'est son adversaire qui vient de pousser
                        ep = (r + (1 if p.color == "white" else -1)) * 8 + c
        e.ep = ep
        e._recompute()
        return e

    def _recompute(self):
        b = self.b
        self.score = self.wmat = self.bmat = self.wnpm = self.bnpm = self.ncnt = 0
        self.key = 0
        for s in range(64):
            p = b[s]
            if p:
                self.score += PSQ[p][s]
                self.key ^= ZP[p][s]
                t = abs(p)
                if t == K:
                    self.ksq[0 if p > 0 else 1] = s
                else:
                    self.ncnt += 1
                    if p > 0:
                        self.wmat += VALUE[t]
                        self.wnpm += NPM_VALUE[t]
                    else:
                        self.bmat += VALUE[t]
                        self.bnpm += NPM_VALUE[t]
        self.key ^= ZCASTLE[self.castle] ^ ZEP[self.ep if self.ep >= 0 else 64]
        if self.side == BLACK:
            self.key ^= ZSIDE

    # ── Attaques ──────────────────────────────────────────────────────────────
    def attacked(self, sq, by):
        """La case sq est-elle attaquée par la couleur `by` (WHITE=1 / BLACK=-1) ?"""
        b = self.b
        pawn, knight, king = by * P, by * N, by * K
        for s in PAWN_FROM[by][sq]:
            if b[s] == pawn:
                return True
        for s in KNIGHT_T[sq]:
            if b[s] == knight:
                return True
        for s in KING_T[sq]:
            if b[s] == king:
                return True
        rook, queen, bishop = by * R, by * Q, by * B
        for ray in ROOK_RAYS[sq]:
            for s in ray:
                p = b[s]
                if p:
                    if p == rook or p == queen:
                        return True
                    break
        for ray in BISHOP_RAYS[sq]:
            for s in ray:
                p = b[s]
                if p:
                    if p == bishop or p == queen:
                        return True
                    break
        return False

    def in_check(self):
        return self.attacked(self.ksq[0 if self.side == WHITE else 1], -self.side)

    # ── Génération (pseudo-légale) ────────────────────────────────────────────
    def gen(self, captures_only=False):
        """Liste de (priorité, coup). Les coups illégaux (roi en échec) sont filtrés au make()."""
        b = self.b
        side = self.side
        out = []
        add = out.append
        for s in range(64):
            p = b[s]
            if p == 0 or (p > 0) != (side > 0):
                continue
            t = p if p > 0 else -p
            if t == P:
                r = s >> 3
                d = -8 if side == WHITE else 8
                last = 0 if side == WHITE else 7
                to = s + d
                if 0 <= to < 64:
                    nr = to >> 3
                    if b[to] == 0:
                        if nr == last:
                            add((9500, s | to << 6 | 1 << 12))
                        elif not captures_only:
                            add((0, s | to << 6))
                            if r == (6 if side == WHITE else 1) and b[to + d] == 0:
                                add((0, s | (to + d) << 6))
                    c = s & 7
                    for dc in (-1, 1):
                        cc = c + dc
                        if 0 <= cc < 8:
                            tt = to + dc
                            v = b[tt]
                            if v and (v > 0) != (side > 0):
                                pr = abs(v)
                                if nr == last:
                                    add((10000 + 10 * pr + 9000, s | tt << 6 | 1 << 12))
                                else:
                                    add((10000 + 10 * pr - 1, s | tt << 6))
                            elif v == 0 and tt == self.ep:
                                add((10000 + 10 - 1, s | tt << 6))
            elif t == N or t == K:
                for to in (KNIGHT_T[s] if t == N else KING_T[s]):
                    v = b[to]
                    if v == 0:
                        if not captures_only:
                            add((0, s | to << 6))
                    elif (v > 0) != (side > 0):
                        add((10000 + 10 * abs(v) - t, s | to << 6))
                if t == K and not captures_only and self.castle:
                    self._castling(s, side, add)
            else:
                rays = ROOK_RAYS[s] if t == R else BISHOP_RAYS[s] if t == B else ALL_RAYS[s]
                for ray in rays:
                    for to in ray:
                        v = b[to]
                        if v == 0:
                            if not captures_only:
                                add((0, s | to << 6))
                        else:
                            if (v > 0) != (side > 0):
                                add((10000 + 10 * abs(v) - t, s | to << 6))
                            break
        return out

    def _castling(self, s, side, add):
        b = self.b
        home = 60 if side == WHITE else 4
        if s != home:
            return
        foe = -side
        kb, qb = (1, 2) if side == WHITE else (4, 8)
        rook = side * R
        if self.castle & kb and b[home + 3] == rook and b[home + 1] == 0 and b[home + 2] == 0 \
                and not self.attacked(home, foe) and not self.attacked(home + 1, foe) \
                and not self.attacked(home + 2, foe):
            add((0, home | (home + 2) << 6))
        if self.castle & qb and b[home - 4] == rook and b[home - 1] == 0 and b[home - 2] == 0 \
                and b[home - 3] == 0 and not self.attacked(home, foe) and not self.attacked(home - 1, foe) \
                and not self.attacked(home - 2, foe):
            add((0, home | (home - 2) << 6))

    # ── Jouer / annuler ───────────────────────────────────────────────────────
    def make(self, m):
        """Joue le coup. Retourne False (et annule) si le roi reste en échec."""
        b = self.b
        f, t, pr = m & 63, (m >> 6) & 63, m >> 12
        p = b[f]
        cap = b[t]
        side = self.side
        ap = p if p > 0 else -p
        capsq = t
        ep_cap = False
        if ap == P and cap == 0 and t == self.ep and (f & 7) != (t & 7):
            capsq = t + 8 if side == WHITE else t - 8
            cap = b[capsq]
            ep_cap = True
        self.stack.append((m, p, cap, capsq, self.castle, self.ep, self.key, self.score, self.wmat, self.bmat,
                           self.wnpm, self.bnpm, self.ncnt, self.ksq[0], self.ksq[1]))
        key = self.key ^ ZCASTLE[self.castle] ^ ZEP[self.ep if self.ep >= 0 else 64] ^ ZSIDE
        score = self.score
        key ^= ZP[p][f]
        score -= PSQ[p][f]
        newp = p
        if pr:
            newp = side * Q
            if side == WHITE:
                self.wmat += 800
                self.wnpm += 900
            else:
                self.bmat += 800
                self.bnpm += 900
        key ^= ZP[newp][t]
        score += PSQ[newp][t]
        if cap:
            ac = cap if cap > 0 else -cap
            key ^= ZP[cap][capsq]
            score -= PSQ[cap][capsq]
            self.ncnt -= 1
            if cap > 0:
                self.wmat -= VALUE[ac]
                self.wnpm -= NPM_VALUE[ac]
            else:
                self.bmat -= VALUE[ac]
                self.bnpm -= NPM_VALUE[ac]
            if ep_cap:
                b[capsq] = 0
        b[t] = newp
        b[f] = 0
        if ap == K:
            self.ksq[0 if side == WHITE else 1] = t
            if t - f == 2 or f - t == 2:                       # roque : déplacer la tour
                if t > f:
                    rf, rt = f + 3, f + 1
                else:
                    rf, rt = f - 4, f - 1
                rk = b[rf]
                b[rt] = rk
                b[rf] = 0
                key ^= ZP[rk][rf] ^ ZP[rk][rt]
                score += PSQ[rk][rt] - PSQ[rk][rf]
        cs = self.castle & CASTLE_MASK[f] & CASTLE_MASK[t]
        key ^= ZCASTLE[cs]
        self.castle = cs
        if ap == P and (t - f == 16 or f - t == 16):
            self.ep = (f + t) >> 1
        else:
            self.ep = -1
        key ^= ZEP[self.ep if self.ep >= 0 else 64]
        self.key = key
        self.score = score
        self.side = -side
        if self.attacked(self.ksq[0 if side == WHITE else 1], -side):
            self.unmake()
            return False
        return True

    def unmake(self):
        (m, p, cap, capsq, self.castle, self.ep, self.key, self.score, self.wmat, self.bmat,
         self.wnpm, self.bnpm, self.ncnt, wk, bk) = self.stack.pop()
        self.ksq[0], self.ksq[1] = wk, bk
        b = self.b
        f, t = m & 63, (m >> 6) & 63
        self.side = WHITE if p > 0 else BLACK
        b[t] = 0
        b[f] = p
        if cap:
            b[capsq] = cap
        if (p == K or p == -K) and (t - f == 2 or f - t == 2):
            if t > f:
                rf, rt = f + 3, f + 1
            else:
                rf, rt = f - 4, f - 1
            b[rf] = b[rt]
            b[rt] = 0

    def make_null(self):
        self.stack.append((0, 0, 0, 0, self.castle, self.ep, self.key, self.score, self.wmat, self.bmat,
                           self.wnpm, self.bnpm, self.ncnt, self.ksq[0], self.ksq[1]))
        self.key ^= ZSIDE ^ ZEP[self.ep if self.ep >= 0 else 64] ^ ZEP[64]
        self.ep = -1
        self.side = -self.side

    def unmake_null(self):
        (_, _, _, _, self.castle, self.ep, self.key, self.score, self.wmat, self.bmat,
         self.wnpm, self.bnpm, self.ncnt, wk, bk) = self.stack.pop()
        self.side = -self.side

    # ── Aides publiques ───────────────────────────────────────────────────────
    def legal_moves(self):
        res = []
        for _, m in self.gen():
            if self.make(m):
                self.unmake()
                res.append(m)
        return res

    def push(self, m):
        ok = self.make(m)
        assert ok, "coup illégal " + move_str(m)

    def pop(self):
        self.unmake()

    def insufficient(self):
        """Rois seuls, ou roi + un fou / cavalier : nulle immédiate (comme le jeu)."""
        n = self.ncnt
        if n == 0:
            return True
        if n == 1:
            for p in self.b:
                if p and abs(p) in (B, N):
                    return True
        return False

    def status(self):
        """'playing' | 'check' | 'checkmate' | 'stalemate' | 'kings_draw' (trait à self.side)."""
        if self.insufficient():
            return "kings_draw"
        chk = self.in_check()
        for _, m in self.gen():
            if self.make(m):
                self.unmake()
                return "check" if chk else "playing"
        return "checkmate" if chk else "stalemate"

    # ── Évaluation ────────────────────────────────────────────────────────────
    def evaluate(self):
        """Score du point de vue du camp au trait."""
        s = self.score
        wk, bk = self.ksq
        npm = self.wnpm + self.bnpm
        if npm > 3600:
            ph = 1.0
        else:
            ph = npm / 3600.0
        s += int(KMG[wk] * ph + KEG[wk] * (1 - ph)) - int(KMG_B[bk] * ph + KEG_B[bk] * (1 - ph))
        adv = self.wmat - self.bmat
        if adv > 250 and self.bnpm <= 1000:
            s += 5 * CMD[bk] * 1 + 2 * (14 - abs((wk >> 3) - (bk >> 3)) - abs((wk & 7) - (bk & 7)))
        elif adv < -250 and self.wnpm <= 1000:
            s -= 5 * CMD[wk] * 1 + 2 * (14 - abs((wk >> 3) - (bk >> 3)) - abs((wk & 7) - (bk & 7)))
        return s if self.side == WHITE else -s

    # ── Recherche ─────────────────────────────────────────────────────────────
    def _check_time(self):
        if self.deadline is not None and time.time() > self.deadline:
            raise Timeout()

    def _order(self, moves, ply, ttm):
        k1, k2 = self.killers[ply]
        hist = self.history
        res = []
        for pri, m in moves:
            if m == ttm:
                pri = 2_000_000
            elif pri == 0:
                if m == k1:
                    pri = 9000
                elif m == k2:
                    pri = 8000
                else:
                    pri = hist.get(m, 0)
            res.append((pri, m))
        res.sort(reverse=True)
        return res

    def qsearch(self, alpha, beta, ply, qd):
        self.nodes += 1
        if not (self.nodes & 2047):
            self._check_time()
        if self.insufficient():
            return 0
        stand = self.evaluate()
        if stand >= beta:
            return stand
        if stand > alpha:
            alpha = stand
        if qd <= 0:
            return stand
        moves = self.gen(True)
        moves.sort(reverse=True)
        for pri, m in moves:
            # élagage « delta » : même en gagnant la pièce, on reste loin d'alpha
            if pri < 19000 and stand + 200 + (pri - 10000) // 10 * 100 < alpha:
                continue
            if not self.make(m):
                continue
            sc = -self.qsearch(-beta, -alpha, ply + 1, qd - 1)
            self.unmake()
            if sc >= beta:
                return sc
            if sc > alpha:
                alpha = sc
        return alpha

    def search(self, depth, alpha, beta, ply, null_ok):
        self.nodes += 1
        if not (self.nodes & 2047):
            self._check_time()
        if self.insufficient():
            return 0
        qs, ext, nullm, lmr = self.cfg
        chk = self.in_check()
        if chk and ext and ply < 40:
            depth += 1
        if depth <= 0:
            return self.qsearch(alpha, beta, ply, 6) if qs else self.evaluate()
        orig_alpha = alpha
        key = self.key
        ent = self.tt.get(key)
        ttm = 0
        if ent is not None:
            ed, flag, esc, ttm = ent
            if ed >= depth and ply > 0:
                if esc > MATE - 1000:
                    esc -= ply
                elif esc < -MATE + 1000:
                    esc += ply
                if flag == 0:
                    return esc
                if flag == 1 and esc >= beta:
                    return esc
                if flag == 2 and esc <= alpha:
                    return esc
        # coup nul
        side_npm = self.wnpm if self.side == WHITE else self.bnpm
        if nullm and null_ok and depth >= 3 and not chk and side_npm > 0 and beta < MATE - 1000:
            self.make_null()
            sc = -self.search(depth - 3, -beta, -beta + 1, ply + 1, False)
            self.unmake_null()
            if sc >= beta:
                return beta
        moves = self._order(self.gen(), ply, ttm)
        best = -INF
        bestm = 0
        legal = 0
        for pri, m in moves:
            if not self.make(m):
                continue
            legal += 1
            quiet = pri < 10000
            if legal == 1:
                sc = -self.search(depth - 1, -beta, -alpha, ply + 1, True)
            else:
                red = 1 if (lmr and depth >= 3 and legal > 4 and quiet and not chk) else 0
                sc = -self.search(depth - 1 - red, -alpha - 1, -alpha, ply + 1, True)
                if sc > alpha and (red or sc < beta):
                    sc = -self.search(depth - 1, -beta, -alpha, ply + 1, True)
            self.unmake()
            if sc > best:
                best, bestm = sc, m
                if sc > alpha:
                    alpha = sc
                    if alpha >= beta:
                        if quiet:
                            ks = self.killers[ply]
                            if ks[0] != m:
                                ks[1] = ks[0]
                                ks[0] = m
                            self.history[m] = self.history.get(m, 0) + depth * depth
                        break
        if legal == 0:
            return -(MATE - ply) if chk else 0
        flag = 0 if orig_alpha < best < beta else (1 if best >= beta else 2)
        sv = best
        if sv > MATE - 1000:
            sv += ply
        elif sv < -MATE + 1000:
            sv -= ply
        if len(self.tt) < 400000:
            self.tt[key] = (depth, flag, sv, bestm)
        return best

    def best_move(self, depth=3, time_limit=None):
        """Meilleur coup pour le camp au trait. Retourne (coup, score) ou (None, 0).
        Le score est du point de vue du camp au trait (≥ MATE-1000 : mat forcé)."""
        self.tt.clear()
        self.history.clear()
        self.killers = [[0, 0] for _ in range(64)]
        self.nodes = 0
        depth = max(1, depth)
        self.cfg = (depth >= 3, depth >= 4, depth >= 4, depth >= 5)
        self.deadline = time.time() + time_limit if time_limit else None
        root = [m for _, m in self.gen() if self._legal(m)]
        if not root:
            return None, 0
        if len(root) == 1:
            return root[0], 0
        root = [m for _, m in sorted([(self._root_pri(m), m) for m in root], reverse=True)]
        base = len(self.stack)
        best_m, best_s = root[0], 0
        for d in range(1, depth + 1):
            if depth <= 2 and d < depth:
                continue
            try:
                alpha, cur_best, cur_s, scored = -INF, None, -INF, []
                for i, m in enumerate(root):
                    self.make(m)
                    if i == 0:
                        sc = -self.search(d - 1, -INF, INF, 1, True)
                    else:
                        sc = -self.search(d - 1, -alpha - 1, -alpha, 1, True)
                        if sc > alpha:
                            sc = -self.search(d - 1, -INF, -alpha, 1, True)
                    self.unmake()
                    scored.append((sc, m))
                    if sc > cur_s:
                        cur_s, cur_best = sc, m
                        alpha = sc
                best_m, best_s = cur_best, cur_s
                root = [m for _, m in sorted(scored, key=lambda x: -x[0])]
                if best_s > MATE - 1000:       # mat trouvé : inutile d'aller plus loin
                    break
            except Timeout:
                while len(self.stack) > base:
                    self.unmake_null() if self.stack[-1][0] == 0 and self.stack[-1][1] == 0 else self.unmake()
                break
        return best_m, best_s

    # -- internes de best_move
    def _legal(self, m):
        if self.make(m):
            self.unmake()
            return True
        return False

    def _root_pri(self, m):
        f, t = m & 63, (m >> 6) & 63
        v = self.b[t]
        return (10 * abs(v) - abs(self.b[f])) if v else 0


def best_move_from_game(game, color, depth=3, time_limit=None):
    """Interface avec le jeu Pygame : retourne (piece, row, col, score) ou None."""
    e = Engine.from_game(game, color)
    m, sc = e.best_move(depth, time_limit)
    if m is None:
        return None
    f, t = m & 63, (m >> 6) & 63
    piece = game.board.board[f >> 3][f & 7]
    return piece, t >> 3, t & 7, sc
