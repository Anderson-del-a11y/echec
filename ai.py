"""
ai.py — Interface IA du jeu d'échecs.

Le moteur est engine.py (alpha-bêta, approfondissement itératif, quiétude, table de transposition).
L'ancien minimax sur les objets Pygame a été supprimé : il n'y a plus qu'un seul moteur de recherche.
Arbitrage des règles côté serveur : rules.py (validé contre engine.py et python-chess par les tests).

Options utiles en partie « Contre l'IA » (désactivées pour l'aventure et l'aide, qui doivent rester
reproductibles) :
  use_book=True  → livre d'ouvertures (book.py)
  tt=<dict>      → table de transposition conservée d'un coup à l'autre (voir Game._ai_tt)
Multi-cœurs optionnel : variable CHESS_WORKERS (voir parallel.py).
"""
import logging
import threading

logger = logging.getLogger(__name__)

# Garde-fou : une recherche ne dépasse jamais ce délai (utile sur un téléphone lent). Mettre None
# pour une recherche strictement reproductible (génération / vérification des niveaux).
SAFETY_SECONDS = 12.0


def get_best_move(game, ai_color, depth=2, time_limit="default", use_book=False, tt=None):
    """
    Calcule et retourne le meilleur coup pour `ai_color` avec le moteur rapide (engine.py).
    depth : 1-2 = facile (sans quiétude), 3 = moyen, 4+ = difficile / expert (plus profond).
    Retourne (piece, row, col) ou None si aucun coup disponible.
    """
    from engine import Engine
    e = Engine.from_game(game, ai_color)
    m = _choose(e, depth, SAFETY_SECONDS if time_limit == "default" else time_limit, use_book, tt)
    return _to_board_move(game, m)


def get_hint(game, color, depth=5, time_limit=4.0):
    """Meilleur coup « sur le moment » pour `color` : retourne (piece, row, col) ou None."""
    return get_best_move(game, color, depth=depth, time_limit=time_limit)


def _choose(engine, depth, limit, use_book, tt):
    if use_book:
        import book
        m = book.pick(engine)
        if m is not None:
            return m
    import parallel
    workers = parallel.configured_workers()
    if workers > 1 and depth >= parallel.MIN_DEPTH:
        m, _score = parallel.best_move_parallel(engine, depth, limit, workers)
        return m
    if tt is not None:
        engine.tt = tt
    m, _score = engine.best_move(depth, limit, keep_tt=tt is not None)
    return m


def _to_board_move(game, m):
    if m is None:
        return None
    f, t = m & 63, (m >> 6) & 63
    piece = game.board.board[f >> 3][f & 7]
    if piece == 0:
        return None
    return piece, t >> 3, t & 7


class AsyncSearch:
    """
    Recherche du meilleur coup dans un thread, sans bloquer la boucle d'affichage.

    La position est copiée (liste de 64 entiers) AVANT le lancement du thread : le thread ne
    touche jamais aux objets Pygame. Utilisation :
        s = AsyncSearch(game, color, depth)         # démarre
        ...
        if s.done:                                  # à tester à chaque image
            res = s.resolve(game)                   # (piece, row, col) ou None
    """

    def __init__(self, game, color, depth, time_limit="default", use_book=False, tt=None):
        from engine import Engine
        self._engine = Engine.from_game(game, color)
        self._depth = depth
        self._limit = SAFETY_SECONDS if time_limit == "default" else time_limit
        self._use_book = use_book
        self._tt = tt
        self._move = None
        self.done = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        try:
            self._move = _choose(self._engine, self._depth, self._limit, self._use_book, self._tt)
        except Exception:          # une erreur de recherche ne doit jamais figer le jeu
            logger.exception("échec de la recherche IA (profondeur %s)", self._depth)
            self._move = None
        finally:
            self.done = True

    def resolve(self, game):
        """Convertit le coup trouvé en (piece, row, col) sur le plateau actuel, ou None."""
        return _to_board_move(game, self._move)"""
ai.py — Moteur IA pour le jeu d'échecs
Algorithme : moteur rapide engine.py (alpha-bêta, approfondissement itératif, quiétude…)
(l'ancien minimax reste disponible : legacy_minimax_move)
Évaluation  : valeurs matérielles + tables de poids positionnels (PST)
Optimisations :
- Tri des coups (captures d'abord) au lieu de random.shuffle -> alpha-bêta plus efficace
"""

from constants import WHITE, BLACK

# ──────────────────────────────────────────────────────────────────────────────
#  Valeurs matérielles des pièces
# ──────────────────────────────────────────────────────────────────────────────
PIECE_VALUE = {
    "Pawn":   100,
    "Knight": 320,
    "Bishop": 330,
    "Rook":   500,
    "Queen":  900,
    "King":   20000,
}

# ──────────────────────────────────────────────────────────────────────────────
#  Tables de poids positionnels (du point de vue des Blancs)
#  Chaque table est indexée [row][col], row 0 = côté des Noirs (rangée 8)
# ──────────────────────────────────────────────────────────────────────────────
PST_PAWN = [
    [ 0,  0,  0,  0,  0,  0,  0,  0],
    [50, 50, 50, 50, 50, 50, 50, 50],
    [10, 10, 20, 30, 30, 20, 10, 10],
    [ 5,  5, 10, 25, 25, 10,  5,  5],
    [ 0,  0,  0, 20, 20,  0,  0,  0],
    [ 5, -5,-10,  0,  0,-10, -5,  5],
    [ 5, 10, 10,-20,-20, 10, 10,  5],
    [ 0,  0,  0,  0,  0,  0,  0,  0],
]

PST_KNIGHT = [
    [-50,-40,-30,-30,-30,-30,-40,-50],
    [-40,-20,  0,  0,  0,  0,-20,-40],
    [-30,  0, 10, 15, 15, 10,  0,-30],
    [-30,  5, 15, 20, 20, 15,  5,-30],
    [-30,  0, 15, 20, 20, 15,  0,-30],
    [-30,  5, 10, 15, 15, 10,  5,-30],
    [-40,-20,  0,  5,  5,  0,-20,-40],
    [-50,-40,-30,-30,-30,-30,-40,-50],
]

PST_BISHOP = [
    [-20,-10,-10,-10,-10,-10,-10,-20],
    [-10,  0,  0,  0,  0,  0,  0,-10],
    [-10,  0,  5, 10, 10,  5,  0,-10],
    [-10,  5,  5, 10, 10,  5,  5,-10],
    [-10,  0, 10, 10, 10, 10,  0,-10],
    [-10, 10, 10, 10, 10, 10, 10,-10],
    [-10,  5,  0,  0,  0,  0,  5,-10],
    [-20,-10,-10,-10,-10,-10,-10,-20],
]

PST_ROOK = [
    [ 0,  0,  0,  0,  0,  0,  0,  0],
    [ 5, 10, 10, 10, 10, 10, 10,  5],
    [-5,  0,  0,  0,  0,  0,  0, -5],
    [-5,  0,  0,  0,  0,  0,  0, -5],
    [-5,  0,  0,  0,  0,  0,  0, -5],
    [-5,  0,  0,  0,  0,  0,  0, -5],
    [-5,  0,  0,  0,  0,  0,  0, -5],
    [ 0,  0,  0,  5,  5,  0,  0,  0],
]

PST_QUEEN = [
    [-20,-10,-10, -5, -5,-10,-10,-20],
    [-10,  0,  0,  0,  0,  0,  0,-10],
    [-10,  0,  5,  5,  5,  5,  0,-10],
    [ -5,  0,  5,  5,  5,  5,  0, -5],
    [  0,  0,  5,  5,  5,  5,  0, -5],
    [-10,  5,  5,  5,  5,  5,  0,-10],
    [-10,  0,  5,  0,  0,  0,  0,-10],
    [-20,-10,-10, -5, -5,-10,-10,-20],
]

PST_KING_MID = [
    [-30,-40,-40,-50,-50,-40,-40,-30],
    [-30,-40,-40,-50,-50,-40,-40,-30],
    [-30,-40,-40,-50,-50,-40,-40,-30],
    [-30,-40,-40,-50,-50,-40,-40,-30],
    [-20,-30,-30,-40,-40,-30,-30,-20],
    [-10,-20,-20,-20,-20,-20,-20,-10],
    [ 20, 20,  0,  0,  0,  0, 20, 20],
    [ 20, 30, 10,  0,  0, 10, 30, 20],
]

PST_MAP = {
    "Pawn":   PST_PAWN,
    "Knight": PST_KNIGHT,
    "Bishop": PST_BISHOP,
    "Rook":   PST_ROOK,
    "Queen":  PST_QUEEN,
    "King":   PST_KING_MID,
}


# ──────────────────────────────────────────────────────────────────────────────
#  Évaluation statique du plateau
# ──────────────────────────────────────────────────────────────────────────────
def evaluate(board_grid, ai_color):
    """
    Score positif = avantage pour l'IA.
    Combine valeur matérielle + bonus positionnel (PST).
    """
    score = 0
    for row in range(8):
        for col in range(8):
            piece = board_grid[row][col]
            if piece == 0:
                continue

            pst = PST_MAP.get(piece.type)
            if piece.color == WHITE:
                pos_bonus = pst[row][col] if pst else 0
            else:
                pos_bonus = pst[7 - row][col] if pst else 0

            value = PIECE_VALUE.get(piece.type, 0) + pos_bonus
            if piece.color == ai_color:
                score += value
            else:
                score -= value
    return score


# ──────────────────────────────────────────────────────────────────────────────
#  Tri des coups (captures d'abord)
# ──────────────────────────────────────────────────────────────────────────────
def score_move_simple(game, piece, row, col, ai_color):
    """
    Heuristique rapide pour trier les coups :
    - si capture: valeur de la pièce capturée (priorité)
    - sinon: légère pénalité/bonus neutre
    """
    target = game.board.board[row][col]

    # capture normale
    if target != 0 and target.color != piece.color:
        return PIECE_VALUE.get(target.type, 0) + 1000

    # en passant : cible vide sur la case d'arrivée mais capture réelle via en_passant_col
    if piece.type == "Pawn" and col != piece.col and target == 0:
        if game.en_passant_col is not None and col == game.en_passant_col:
            # on capture une pièce sur la rangée d'origine
            captured = game.board.board[piece.row][game.en_passant_col]
            if captured != 0 and captured.type == "Pawn" and captured.color != piece.color:
                return PIECE_VALUE.get(captured.type, 0) + 800

    # non-capture : pas prioritaire
    return 0


# ──────────────────────────────────────────────────────────────────────────────
#  Collecte de tous les coups légaux d'un joueur
# ──────────────────────────────────────────────────────────────────────────────
def get_all_moves(game, color, ai_color):
    """
    Retourne une liste de (piece, row, col) pour tous les coups légaux
    du joueur `color`, triée par priorité.
    """
    moves = []
    orig_turn = game.turn
    game.turn = color

    for r in range(game.rows):
        for c in range(game.cols):
            piece = game.board.board[r][c]
            if piece == 0 or piece.color != color:
                continue

            legal = game._legal_moves(piece)
            for (mr, mc) in legal:
                moves.append((piece, mr, mc))

    game.turn = orig_turn

    # Tri : captures d'abord
    moves.sort(key=lambda m: score_move_simple(game, m[0], m[1], m[2], ai_color), reverse=True)
    return moves


# ──────────────────────────────────────────────────────────────────────────────
#  Application / annulation d'un coup (sans historique ni rendu)
# ──────────────────────────────────────────────────────────────────────────────
MATE_SCORE = 1_000_000


def _vulnerable_pawns(game):
    """Liste des pions actuellement marqués « prenables en passant »."""
    res = []
    for row in game.board.board:
        for p in row:
            if p != 0 and p.type == "Pawn" and p.en_passant_vulnerable:
                res.append(p)
    return res


def _clear_vulnerable(game):
    for row in game.board.board:
        for p in row:
            if p != 0 and p.type == "Pawn":
                p.en_passant_vulnerable = False


def apply_move(game, piece, row, col):
    """
    Applique un coup (y compris roque, prise en passant, promotion en Dame)
    et retourne les infos nécessaires pour annuler avec undo_move().
    """
    b = game.board.board
    orig_row, orig_col = piece.row, piece.col
    captured        = b[row][col]
    orig_first_move = getattr(piece, "first_move", None)
    orig_has_moved  = getattr(piece, "has_moved", None)
    orig_ep_col     = game.en_passant_col
    orig_ep_row     = game.en_passant_row
    old_flags       = _vulnerable_pawns(game)

    # En passant ?
    ep_removed, ep_removed_pos = None, None
    if (piece.type == "Pawn" and col != orig_col and b[row][col] == 0
            and game.en_passant_col is not None and col == game.en_passant_col):
        ep_removed_pos = (orig_row, game.en_passant_col)
        ep_removed     = b[orig_row][game.en_passant_col]
        b[orig_row][game.en_passant_col] = 0
        captured = ep_removed

    # Roque ? (déplacer aussi la tour)
    castle = None
    if piece.type == "King" and abs(col - orig_col) == 2:
        rook_from = 7 if col > orig_col else 0
        rook_to   = col - 1 if col > orig_col else col + 1
        rook = b[orig_row][rook_from]
        if rook != 0:
            castle = (rook, orig_row, rook_from, rook_to, getattr(rook, "has_moved", None))
            b[orig_row][rook_from] = 0
            b[orig_row][rook_to] = rook
            rook.row, rook.col = orig_row, rook_to
            rook.x, rook.y = rook_to * rook.square, orig_row * rook.square
            rook.has_moved = True

    b[orig_row][orig_col] = 0
    b[row][col] = piece
    piece.row, piece.col = row, col
    piece.x = col * piece.square
    piece.y = row * piece.square

    if hasattr(piece, "first_move"):
        piece.first_move = False
    if hasattr(piece, "has_moved"):
        piece.has_moved = True

    # Promotion automatique en Dame
    promoted = False
    if piece.type == "Pawn" and row == (0 if piece.color == WHITE else 7):
        from Pieces import Queen as QClass
        ikey = "w_queen" if piece.color == WHITE else "b_queen"
        b[row][col] = QClass(piece.square, game.images[ikey], piece.color, "Queen", row, col)
        promoted = True

    # Drapeaux en passant : tous remis à zéro, puis posé si double poussée
    _clear_vulnerable(game)
    if piece.type == "Pawn" and abs(row - orig_row) == 2:
        game.en_passant_col = orig_col
        game.en_passant_row = row
        piece.en_passant_vulnerable = True
    else:
        game.en_passant_col = None
        game.en_passant_row = None

    return {
        "piece": piece, "orig_row": orig_row, "orig_col": orig_col,
        "dest_row": row, "dest_col": col, "captured": captured,
        "ep_removed": ep_removed, "ep_removed_pos": ep_removed_pos,
        "orig_first_move": orig_first_move, "orig_has_moved": orig_has_moved,
        "orig_ep_col": orig_ep_col, "orig_ep_row": orig_ep_row,
        "castle": castle, "promoted": promoted, "old_flags": old_flags,
    }


def undo_move(game, info):
    """Annule un coup à partir des infos retournées par apply_move()."""
    b        = game.board.board
    piece    = info["piece"]
    orig_row, orig_col = info["orig_row"], info["orig_col"]
    dest_row, dest_col = info["dest_row"], info["dest_col"]

    b[dest_row][dest_col] = 0
    b[orig_row][orig_col] = piece
    piece.row, piece.col = orig_row, orig_col
    piece.x = orig_col * piece.square
    piece.y = orig_row * piece.square

    if info["orig_first_move"] is not None:
        piece.first_move = info["orig_first_move"]
    if info["orig_has_moved"] is not None:
        piece.has_moved = info["orig_has_moved"]

    if info["castle"]:
        rook, rrow, rook_from, rook_to, rook_moved = info["castle"]
        b[rrow][rook_to] = 0
        b[rrow][rook_from] = rook
        rook.row, rook.col = rrow, rook_from
        rook.x, rook.y = rook_from * rook.square, rrow * rook.square
        rook.has_moved = rook_moved

    if info["ep_removed_pos"]:
        r, c = info["ep_removed_pos"]
        b[r][c] = info["ep_removed"]
    elif info["captured"] != 0 and info["captured"] is not None:
        b[dest_row][dest_col] = info["captured"]

    game.en_passant_col = info["orig_ep_col"]
    game.en_passant_row = info["orig_ep_row"]
    _clear_vulnerable(game)
    for p in info["old_flags"]:
        p.en_passant_vulnerable = True


# ──────────────────────────────────────────────────────────────────────────────
#  Minimax avec élagage Alpha-Bêta
# ──────────────────────────────────────────────────────────────────────────────
def minimax(game, depth, alpha, beta, maximizing, ai_color):
    if depth == 0:
        return evaluate(game.board.board, ai_color), None

    opponent = BLACK if ai_color == WHITE else WHITE
    current_color = ai_color if maximizing else opponent

    moves = get_all_moves(game, current_color, ai_color)
    if not moves:
        # Aucun coup légal : mat (très mauvais pour le camp au trait) ou pat (nul)
        saved_turn = game.turn
        game.turn = current_color
        in_check = game._is_in_check()
        game.turn = saved_turn
        if in_check:
            # Préférer les mats rapides (depth plus grand = mat plus proche)
            mate = MATE_SCORE + depth
            return (-mate if current_color == ai_color else mate), None
        return 0, None

    best_move = None

    if maximizing:
        max_eval = float('-inf')
        for (piece, r, c) in moves:
            info = apply_move(game, piece, r, c)
            score, _ = minimax(game, depth - 1, alpha, beta, False, ai_color)
            undo_move(game, info)

            if score > max_eval:
                max_eval = score
                best_move = (piece, r, c)

            alpha = max(alpha, score)
            if beta <= alpha:
                break
        return max_eval, best_move

    else:
        min_eval = float('inf')
        for (piece, r, c) in moves:
            info = apply_move(game, piece, r, c)
            score, _ = minimax(game, depth - 1, alpha, beta, True, ai_color)
            undo_move(game, info)

            if score < min_eval:
                min_eval = score
                best_move = (piece, r, c)

            beta = min(beta, score)
            if beta <= alpha:
                break
        return min_eval, best_move


# ──────────────────────────────────────────────────────────────────────────────
#  Interface publique
# ──────────────────────────────────────────────────────────────────────────────
# Garde-fou : une recherche ne dépasse jamais ce délai (utile sur un téléphone lent). Mettre None
# pour une recherche strictement reproductible (génération / vérification des niveaux).
SAFETY_SECONDS = 12.0


def get_best_move(game, ai_color, depth=2, time_limit="default"):
    """
    Calcule et retourne le meilleur coup pour `ai_color` avec le moteur rapide (engine.py).
    depth : 1-2 = facile (sans quiétude), 3 = moyen, 4+ = difficile / expert (plus profond).
    Retourne (piece, row, col) ou None si aucun coup disponible.
    """
    from engine import best_move_from_game
    tl = SAFETY_SECONDS if time_limit == "default" else time_limit
    res = best_move_from_game(game, ai_color, depth, tl)
    if res is None:
        return None
    piece, row, col, _score = res
    return piece, row, col


def get_hint(game, color, depth=5, time_limit=4.0):
    """Meilleur coup « sur le moment » pour `color` : retourne (piece, row, col) ou None."""
    return get_best_move(game, color, depth=depth, time_limit=time_limit)


def legacy_minimax_move(game, ai_color, depth=2):
    """Ancien moteur (minimax sur les objets du jeu), conservé pour les tests de comparaison."""
    _, best = minimax(game, depth, float('-inf'), float('inf'), True, ai_color)
    return best
