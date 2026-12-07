import math
import pygame
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from board import Board
from display import present as _present, mouse_pos as _mouse_pos, IS_ANDROID
from Pieces import Rook
from constants import (
    WHITE, BLACK,
    COLOR_GOLD,
    BORDER, BOARD_SIZE,
    PANEL_WIDTH, PANEL_PAD, COMPACT,
)
try:
    from ai import get_best_move
except ImportError:
    get_best_move = None



class Game:
    def __init__(self, width, height, rows, cols, square, win, images,
                 name_white="Blanc", name_black="Noir", ai_color=None, ai_depth=2,
                 network=None, my_color=None):
        self.win     = win
        self.images  = images
        self.square  = square
        self.width   = width
        self.height  = height
        self.rows    = rows
        self.cols    = cols

        self.name_white = name_white
        self.name_black = name_black

        # ai_color : couleur jouee par l'IA (WHITE ou BLACK), None = humain vs humain
        self.ai_color = ai_color
        self.ai_depth = ai_depth
        self.ai_depth_label = {1: "Facile", 2: "Facile+", 3: "Moyen", 4: "Difficile", 5: "Expert"}.get(ai_depth, f"Niv.{ai_depth}")

        # Réseau : NetworkClient ou None
        self.network   = network
        self.my_color  = my_color   # couleur du joueur local en mode réseau

        # Largeur du plateau seul (sans panneau)
        # Le plateau garde sa taille ; le panneau absorbe la largeur en plus (Android large)
        self._board_width = BOARD_SIZE + BORDER * 2
        self._panel_width = max(PANEL_WIDTH, width - self._board_width)

        self.board   = Board(self._board_width, height, rows, cols, square, win, images)
        self.selected        = None
        self.turn            = WHITE
        self.valid_moves     = []
        self.en_passant_col  = None
        self.en_passant_row  = None

        self.white_pieces_left = 16
        self.black_pieces_left = 16

        self.status      = "playing"
        self._move_count = 0
        self._ai_thinking = False

        # Historique des coups pour l'interface
        self._history = []

        # Pile d'annulation : chaque entrée est un snapshot complet avant le coup
        self._undo_stack = []

        # Rect du bouton Annuler (calculé dans _draw_side_panel, utilisé pour les clics)
        self._undo_btn_rect = None

        # Rect du bouton Abandonner
        self._resign_btn_rect = None

        # Promotion en attente : (row, col, piece_color) ou None
        self._promotion_pending = None
        self._promo_rects = None
        self._network_move_in_progress = False
        self._result_sent = False
        self._resigned_color = None

        # Aide : coup conseillé (from_row, from_col, to_row, to_col) ou None — affiché en surbrillance
        self.hint_move = None
        self.hint_text = ""     # message d'aide affiché (ex. « AIDE : jouez e2 - e4 »)

        # Fonts
        self._font_hud   = None
        self._font_big   = None
        self._font_small = None
        self._font_hist  = None

    # ─────────────────────────────────────────────────────────────────── #
    #  Fonts                                                               #
    # ─────────────────────────────────────────────────────────────────── #
    def _fhud(self):
        if not self._font_hud:
            for name in ("Palatino Linotype", "Georgia", None):
                try:
                    self._font_hud = pygame.font.SysFont(name, 18, bold=True)
                    break
                except Exception:
                    pass
        return self._font_hud

    def _fbig(self):
        if not self._font_big:
            for name in ("Palatino Linotype", "Georgia", None):
                try:
                    self._font_big = pygame.font.SysFont(name, 52, bold=True)
                    break
                except Exception:
                    pass
        return self._font_big

    def _fsmall(self):
        if not self._font_small:
            for name in ("Palatino Linotype", "Georgia", None):
                try:
                    self._font_small = pygame.font.SysFont(name, 22)
                    break
                except Exception:
                    pass
        return self._font_small

    def _fhist(self):
        if not self._font_hist:
            for name in ("Palatino Linotype", "Georgia", None):
                try:
                    self._font_hist = pygame.font.SysFont(name, 13)
                    break
                except Exception:
                    pass
        return self._font_hist

    # ═══════════════════════════════════════════════════════════════════ #
    #  Main loop                                                           #
    # ═══════════════════════════════════════════════════════════════════ #
    def update_window(self):
        king_pos = self.get_king_pos(self.board.board) if self.status == "check" else None
        # Passer le nom du joueur Blanc au board pour l'afficher dans la bordure basse
        self.board._name_white  = self.name_white
        self.board._white_active = (self.turn == WHITE)
        self.board.draw_board(self.selected, king_pos)
        self._draw_player_tags()

        self.board.draw_available_moves(self.valid_moves, self.square)
        self._draw_hint()
        self.board.draw_pieces()
        self._draw_hud()
        self._draw_side_panel()
        if self._ai_thinking:
            self._draw_ai_thinking()

        if self.status in ("checkmate", "stalemate", "kings_draw", "resign"):
            self._draw_end_screen()
        elif self._promotion_pending and (self.network is None
                or self._promotion_pending[2] == self.my_color):
            self._draw_promotion_menu()

        _present()

    def _draw_hint(self):
        """Surligne le coup conseillé (case de départ en bleu, case d'arrivée en vert, clignotant)."""
        if not self.hint_move:
            return
        if self.hint_text and not COMPACT:
            t = self._fhud().render(self.hint_text, True, COLOR_GOLD)
            self.win.blit(t, t.get_rect(center=(self._board_width // 2, BORDER // 2)))
        fr, fc, tr, tc = self.hint_move
        sq = self.square
        pulse = 0.5 + 0.5 * math.sin(pygame.time.get_ticks() / 220.0)
        for (r, c), col in (((fr, fc), (60, 170, 255)), ((tr, tc), (70, 230, 120))):
            x = self.board.offset_x + BORDER + c * sq
            y = self.board.offset_y + BORDER + r * sq
            s = pygame.Surface((sq, sq), pygame.SRCALPHA)
            s.fill((*col, int(70 + 80 * pulse)))
            pygame.draw.rect(s, (*col, 255), (0, 0, sq, sq), 4)
            self.win.blit(s, (x, y))
        # flèche légère entre les deux cases
        cx1 = self.board.offset_x + BORDER + fc * sq + sq // 2
        cy1 = self.board.offset_y + BORDER + fr * sq + sq // 2
        cx2 = self.board.offset_x + BORDER + tc * sq + sq // 2
        cy2 = self.board.offset_y + BORDER + tr * sq + sq // 2
        pygame.draw.line(self.win, (70, 230, 120), (cx1, cy1), (cx2, cy2), 5)
        pygame.draw.circle(self.win, (70, 230, 120), (cx2, cy2), 11)

    def handle_click(self, row, col):
        if self.status in ("checkmate", "stalemate", "kings_draw", "resign"):
            return
        # Bloquer les clics humains quand c'est le tour de l'IA
        if self.ai_color is not None and self.turn == self.ai_color:
            return
        # En mode réseau, bloquer si ce n'est pas notre tour
        if self.network is not None and self.turn != self.my_color:
            return
        # Bloquer si une promotion est en attente
        if self._promotion_pending:
            return
        self.select(row, col)
        self._update_status()

    def handle_panel_click(self, x, y):
        """Gère les clics dans le panneau latéral (bouton Annuler, Abandonner)."""
        if self._undo_btn_rect and self._undo_btn_rect.collidepoint(x, y):
            if (self.status not in ("checkmate", "stalemate", "kings_draw", "resign")
                    and not self._promotion_pending):
                # Pas d'annulation en mode réseau
                if self.network is None:
                    self.undo_last_move()
                    self._update_status()
        if self._resign_btn_rect and self._resign_btn_rect.collidepoint(x, y):
            if self.status in ("playing", "check") and not self._promotion_pending:
                if self.network is not None:
                    allowed = self.turn == self.my_color
                elif self.ai_color is not None:
                    allowed = self.turn != self.ai_color
                else:
                    allowed = True
                if allowed:
                    self._do_resign()

    def report_result_if_over(self):
        """
        Mode en ligne : annonce le mat / pat au serveur (une seule fois). Le serveur
        compare les rapports des deux joueurs. Les abandons sont gérés par le serveur.
        """
        if self.network is None or getattr(self, "_result_sent", False):
            return
        if self.status == "checkmate":
            # self.turn = camp qui est mat -> l'autre gagne
            result = "black" if self.turn == WHITE else "white"
        elif self.status in ("stalemate", "kings_draw"):
            result = "draw"
        else:
            return
        self._result_sent = True
        self.network.send_game_over(result)

    def _do_resign(self):
        """Le joueur actif abandonne la partie."""
        self._resigned_color = self.turn   # mémoriser qui abandonne
        self.status = "resign"
        if self.network is not None:
            self.network.send_resign()

    def apply_network_move(self, move_data: dict):
        """
        Applique un coup reçu de l'adversaire distant.
        Formats supportés :
          - coup normal  : {"from_row", "from_col", "to_row", "to_col"}
          - promotion    : {"type": "promotion", "row", "col", "piece_type"}
        """
        # Sous-message de promotion
        if move_data.get("type") == "promotion":
            row  = move_data["row"]
            col  = move_data["col"]
            ptype = move_data["piece_type"]
            piece = self.board.board[row][col]
            if piece != 0 and piece is not None and piece.type == "Pawn":
                self._promotion_pending = (row, col, piece.color)
                self._network_move_in_progress = True
                self.apply_promotion(ptype)
                self._network_move_in_progress = False
            return

        fr, fc = move_data["from_row"], move_data["from_col"]
        tr, tc = move_data["to_row"],   move_data["to_col"]

        piece = self.board.get_piece(fr, fc)
        if piece == 0 or piece is None:
            return
        self.selected    = piece
        self.valid_moves = self._legal_moves(piece)
        # Marquer le coup réseau pour que _post_move ne le renvoie pas au serveur
        self._network_move_in_progress = True
        self._try_move(tr, tc)
        self._network_move_in_progress = False
        self._update_status()

    def do_ai_move(self):
        """Appelle le moteur IA et applique son coup. Retourne True si un coup a été joué."""
        if self.status in ("checkmate", "stalemate", "kings_draw"):
            return False
        if self.ai_color is None or self.turn != self.ai_color:
            return False
        if get_best_move is None:
            return False
        result = get_best_move(self, self.ai_color, depth=self.ai_depth)
        if result is None:
            return False
        piece, row, col = result
        # Sauvegarder l'état avant le coup IA
        self._save_snapshot()
        # Utiliser la logique normale de sélection + mouvement
        self.selected    = piece
        self.valid_moves = self._legal_moves(piece)
        moved = self._try_move(row, col)
        if moved:
            self._update_status()
        return moved

    def _save_snapshot(self):
        """
        Sauvegarde un snapshot complet de l'état du jeu avant un coup,
        afin de pouvoir l'annuler intégralement.
        """
        import copy

        # Copier le plateau case par case (objets Piece légers)
        board_copy = []
        for r in range(self.rows):
            row_copy = []
            for c in range(self.cols):
                p = self.board.board[r][c]
                if p == 0:
                    row_copy.append(0)
                else:
                    pc = copy.copy(p)   # copie superficielle suffisante
                    row_copy.append(pc)
            board_copy.append(row_copy)

        self._undo_stack.append({
            "board":              board_copy,
            "turn":               self.turn,
            "white_pieces_left":  self.white_pieces_left,
            "black_pieces_left":  self.black_pieces_left,
            "en_passant_col":     self.en_passant_col,
            "en_passant_row":     self.en_passant_row,
            "move_count":         self._move_count,
            "status":             self.status,
            "history":            list(self._history),
        })

    def undo_last_move(self):
        """
        Annule le dernier coup joué en restaurant le snapshot précédent.
        En mode IA, annule deux coups (le coup humain ET la réponse IA)
        pour que ce soit de nouveau le tour du joueur humain.
        """
        if not self._undo_stack:
            return False

        # En mode IA : annuler 2 coups si possible (réponse IA + coup humain)
        steps = 2 if (self.ai_color is not None and len(self._undo_stack) >= 2) else 1
        # Mais si l'IA n'a pas encore joué (tout début), annuler 1 seul
        if self.ai_color is not None and len(self._undo_stack) == 1:
            steps = 1

        for _ in range(steps):
            if not self._undo_stack:
                break
            snap = self._undo_stack.pop()
            self._restore_snapshot(snap)

        self.selected    = None
        self.valid_moves = []
        return True

    def _restore_snapshot(self, snap):
        """Applique un snapshot sur l'état courant du jeu."""
        # Reconstruire le plateau à partir de la copie
        for r in range(self.rows):
            for c in range(self.cols):
                p = snap["board"][r][c]
                if p != 0:
                    p.row = r
                    p.col = c
                    p.x   = c * self.square
                    p.y   = r * self.square
                self.board.board[r][c] = p

        self.turn               = snap["turn"]
        self.white_pieces_left  = snap["white_pieces_left"]
        self.black_pieces_left  = snap["black_pieces_left"]
        self.en_passant_col     = snap["en_passant_col"]
        self.en_passant_row     = snap["en_passant_row"]
        self._move_count        = snap["move_count"]
        self.status             = snap["status"]
        self._history           = snap["history"]
        self._promotion_pending = None

    def reset(self):
        self.board = Board(self._board_width, self.height, self.rows, self.cols,
                                         self.square, self.win, self.images)
        self.selected            = None
        self.turn                = WHITE
        self.valid_moves         = []
        self.en_passant_col      = None
        self.en_passant_row      = None
        self.white_pieces_left   = 16
        self.black_pieces_left   = 16
        self.status              = "playing"
        self._move_count         = 0
        self._ai_thinking        = False
        self._history            = []
        self._undo_stack         = []
        self._undo_btn_rect      = None
        self._resign_btn_rect    = None
        self._promotion_pending  = None
        self._resigned_color     = None

    def _is_en_passant(self, piece, row, col):
        """Vérifie si un mouvement diagonal du pion est une prise en passant."""
        return (piece.type == "Pawn"
                and col != piece.col
                and self.board.board[row][col] == 0
                and self.en_passant_col is not None
                and col == self.en_passant_col)

    # ═══════════════════════════════════════════════════════════════════ #
    #  Sélection & mouvement                                               #
    # ═══════════════════════════════════════════════════════════════════ #
    def select(self, row, col):
        if self.selected:
            # Sauvegarder avant d'essayer le coup
            self._save_snapshot()
            moved = self._try_move(row, col)
            if not moved:
                # Annuler le snapshot prématuré si le coup est invalide
                if self._undo_stack:
                    self._undo_stack.pop()
                self.selected    = None
                self.valid_moves = []
                piece = self.board.get_piece(row, col)
                if piece != 0 and piece.color == self.turn:
                    legal  = self._legal_moves(piece)
                    self.selected    = piece
                    self.valid_moves = legal
            return

        piece = self.board.get_piece(row, col)
        if piece != 0 and piece.color == self.turn:
            legal  = self._legal_moves(piece)
            # Autoriser la sélection même si bloqué, pour feedback visuel
            self.selected    = piece
            self.valid_moves = legal

    def _try_move(self, row, col):
        if (row, col) not in self.valid_moves:
            return False
        piece = self.selected

        # ---- Roque ----
        if piece.type == "King" and abs(col - piece.col) == 2:
            from_row_castle, from_col_castle = piece.row, piece.col
            self._do_castling(piece, row, col)
            self._post_move(piece, from_row_castle, from_col_castle, None)
            return True

        # ---- En passant ----
        ep_col = None
        if self._is_en_passant(piece, row, col):
            ep_col = self.en_passant_col

        self._clear_en_passant_flags()

        # ---- Double poussée de pion (en passant futur) ----
        new_ep_col = None
        if piece.type == "Pawn" and abs(row - piece.row) == 2:
            new_ep_col = piece.col

        # ---- Exécuter le mouvement ----
        from_pos  = (piece.row, piece.col)
        captured  = self.board.move(piece, row, col, self.images, ep_col)

        if captured and captured != 0:
            if captured.color == WHITE:
                self.white_pieces_left -= 1
            else:
                self.black_pieces_left -= 1

        if new_ep_col is not None:
            ep_pawn = self.board.board[row][new_ep_col]
            if ep_pawn != 0 and ep_pawn.type == "Pawn":
                ep_pawn.en_passant_vulnerable = True
            self.en_passant_col = new_ep_col
        else:
            self.en_passant_col = None
            self.en_passant_row = None

        self._post_move(piece, from_pos[0], from_pos[1], captured)

        # ---- Promotion du pion ----
        moved_piece = self.board.board[row][col]
        if moved_piece != 0 and moved_piece.type == "Pawn":
            promotion_row = 0 if moved_piece.color == WHITE else 7
            if row == promotion_row:
                self._promotion_pending = (row, col, moved_piece.color)
                # L'IA promeut toujours en Dame (c'est ce qu'elle a calculé)
                if self.ai_color is not None and moved_piece.color == self.ai_color:
                    self.apply_promotion("Queen")

        return True

    def apply_promotion(self, piece_type_str):
        """
        Remplace le pion promu par la pièce choisie.
        piece_type_str : "Queen", "Rook", "Bishop", "Knight"
        """
        if not self._promotion_pending:
            return
        from Pieces import Queen, Bishop, Knight
        row, col, color = self._promotion_pending
        ikey_prefix = "w" if color == WHITE else "b"
        type_to_ikey = {
            "Queen":  f"{ikey_prefix}_queen",
            "Rook":   f"{ikey_prefix}_rook",
            "Bishop": f"{ikey_prefix}_bishop",
            "Knight": f"{ikey_prefix}_knight",
        }
        type_to_cls = {"Queen": Queen, "Rook": Rook, "Bishop": Bishop, "Knight": Knight}
        ikey = type_to_ikey[piece_type_str]
        cls  = type_to_cls[piece_type_str]
        self.board.board[row][col] = cls(
            self.square, self.images[ikey], color, piece_type_str, row, col
        )
        self._promotion_pending = None

        # Envoyer le choix de promotion à l'adversaire en mode réseau
        is_network_move = getattr(self, '_network_move_in_progress', False)
        if self.network is not None and not is_network_move:
            self.network.send_move({
                "type":      "promotion",
                "row":       row,
                "col":       col,
                "piece_type": piece_type_str,
            })

        self._update_status()

    def _draw_promotion_menu(self):
        """
        Affiche un panneau central permettant de choisir la pièce de promotion.
        Stocke les rects des 4 boutons dans self._promo_rects.
        """
        if not self._promotion_pending:
            return
        _, _, color = self._promotion_pending

        # Fond semi-transparent
        overlay = pygame.Surface((self._board_width, self.height), pygame.SRCALPHA)
        overlay.fill((4, 2, 0, 200))
        self.win.blit(overlay, (0, 0))

        choices = [
            ("Queen",  "♕" if color == WHITE else "♛", "Dame"),
            ("Rook",   "♖" if color == WHITE else "♜", "Tour"),
            ("Bishop", "♗" if color == WHITE else "♝", "Fou"),
            ("Knight", "♘" if color == WHITE else "♞", "Cavalier"),
        ]

        panel_w, panel_h = 460, 200
        px = (self._board_width - panel_w) // 2
        py = (self.height - panel_h) // 2

        # Panneau principal
        panel = pygame.Surface((panel_w, panel_h), pygame.SRCALPHA)
        pygame.draw.rect(panel, (18, 9, 3, 245), (0, 0, panel_w, panel_h), border_radius=18)
        pygame.draw.rect(panel, (160, 100, 30, 220), (0, 0, panel_w, panel_h), width=3, border_radius=18)
        pygame.draw.rect(panel, (80, 50, 10, 140), (6, 6, panel_w-12, panel_h-12), width=1, border_radius=14)
        self.win.blit(panel, (px, py))

        cx = self._board_width // 2
        font_title = self._fsmall()
        font_big   = self._fbig()
        font_small = self._fhist()

        title = font_title.render("Choisissez la pièce de promotion", True, (200, 160, 50))
        self.win.blit(title, title.get_rect(center=(cx, py + 28)))
        pygame.draw.line(self.win, (120, 80, 20), (px + 30, py + 48), (px + panel_w - 30, py + 48), 1)

        # 4 boutons côte à côte
        btn_w, btn_h = 88, 100
        gap = (panel_w - 4 * btn_w) // 5
        mouse_pos = _mouse_pos()
        self._promo_rects = {}

        for i, (ptype, symbol, label) in enumerate(choices):
            bx = px + gap + i * (btn_w + gap)
            by = py + 62
            rect = pygame.Rect(bx, by, btn_w, btn_h)
            hovered = rect.collidepoint(mouse_pos)

            bg_col = (55, 32, 8) if hovered else (28, 15, 4)
            bd_col = (220, 170, 50) if hovered else (100, 65, 18)
            pygame.draw.rect(self.win, bg_col, rect, border_radius=10)
            pygame.draw.rect(self.win, bd_col, rect, 2, border_radius=10)

            # Symbole unicode grande taille
            sym_surf = font_big.render(symbol, True, (230, 195, 80) if hovered else (170, 130, 50))
            self.win.blit(sym_surf, sym_surf.get_rect(center=(bx + btn_w // 2, by + 48)))

            # Label texte
            lbl_surf = font_small.render(label, True, (200, 160, 60) if hovered else (130, 95, 35))
            self.win.blit(lbl_surf, lbl_surf.get_rect(center=(bx + btn_w // 2, by + btn_h - 12)))

            self._promo_rects[ptype] = rect

    def handle_promotion_click(self, x, y):
        """Appelé depuis main.py quand _promotion_pending est actif."""
        if not self._promotion_pending:
            return
        if not hasattr(self, '_promo_rects') or self._promo_rects is None:
            return
        # En ligne : seul le propriétaire du pion choisit sa promotion
        if self.network is not None and self._promotion_pending[2] != self.my_color:
            return
        for ptype, rect in self._promo_rects.items():
            if rect.collidepoint(x, y):
                self.apply_promotion(ptype)
                return

    def _post_move(self, piece, from_row, from_col, captured):
        """Tâches communes après tout mouvement."""
        # Historique
        self._history.append({
            "color":    self.turn,
            "type":     piece.type,
            "from":     (from_row, from_col),
            "to":       (piece.row, piece.col),
            "captured": captured.type if (captured and captured != 0) else None,
        })
        self._move_count += 1

        # Envoyer le coup au serveur AVANT change_turn (self.turn est encore notre couleur ici)
        is_network_move = getattr(self, '_network_move_in_progress', False)
        if self.network is not None and not is_network_move and self.turn == self.my_color:
            self.network.send_move({
                "from_row": from_row, "from_col": from_col,
                "to_row":   piece.row, "to_col":   piece.col,
            })

        self.change_turn()

        self.selected    = None
        self.valid_moves = []

    def _do_castling(self, king, row, col):
        if col > king.col:
            rook_col, rook_dest = 7, col - 1
        else:
            rook_col, rook_dest = 0, col + 1
        rook = self.board.board[row][rook_col]
        self.board.board[king.row][king.col] = 0
        king.piece_move(row, col)
        self.board.board[row][col] = king
        king.has_moved = True
        self.board.apply_castling(king, rook, col, rook_dest)
        self._clear_en_passant_flags()
        self.en_passant_col = None

    # ═══════════════════════════════════════════════════════════════════ #
    #  Génération des coups légaux                                         #
    # ═══════════════════════════════════════════════════════════════════ #
    def _legal_moves(self, piece):
        raw = list(piece.get_available_moves(piece.row, piece.col, self.board.board))
        if piece.type == "King":
            raw += self._castling_moves(piece)
        return [m for m in raw if self._simulate_is_legal(piece, m[0], m[1])]

    def _castling_moves(self, king):
        moves = []
        if king.has_moved:
            return moves
        row     = king.row
        attacks = self._all_enemy_attacks(self.board.board, king.color)
        # Côté roi
        rook_ks = self.board.board[row][7]
        if (isinstance(rook_ks, Rook) and rook_ks.color == king.color and not rook_ks.has_moved
                and all(self.board.board[row][c] == 0 for c in (5, 6))
                and not any((row, c) in attacks for c in (4, 5, 6))):
            moves.append((row, 6))
        # Côté dame
        rook_qs = self.board.board[row][0]
        if (isinstance(rook_qs, Rook) and rook_qs.color == king.color and not rook_qs.has_moved
                and all(self.board.board[row][c] == 0 for c in (1, 2, 3))
                and not any((row, c) in attacks for c in (2, 3, 4))):
            moves.append((row, 2))
        return moves

    def _simulate_is_legal(self, piece, row, col):
        orig_row, orig_col = piece.row, piece.col
        captured = self.board.board[row][col]
        ep_removed, ep_pos = None, None

        if (piece.type == "Pawn" and col != orig_col and captured == 0
                and self.en_passant_col is not None and col == self.en_passant_col):
            ep_pos     = (orig_row, self.en_passant_col)
            ep_removed = self.board.board[orig_row][self.en_passant_col]
            self.board.board[orig_row][self.en_passant_col] = 0

        self.board.board[orig_row][orig_col] = 0
        self.board.board[row][col] = piece
        piece.row, piece.col = row, col

        king_pos = self.get_king_pos(self.board.board)
        in_check = king_pos in self._all_enemy_attacks(self.board.board, self.turn)

        piece.row, piece.col = orig_row, orig_col
        self.board.board[orig_row][orig_col] = piece
        self.board.board[row][col] = captured
        if ep_pos:
            self.board.board[ep_pos[0]][ep_pos[1]] = ep_removed

        return not in_check

    # ═══════════════════════════════════════════════════════════════════ #
    #  Échec / Mat / Pat                                                   #
    # ═══════════════════════════════════════════════════════════════════ #
    def _only_kings_left(self):
        """
        Retourne True si le plateau ne contient plus que les deux rois.
        Dans ce cas, aucun des deux joueurs ne peut gagner → match nul.
        """
        rest = [p.type for row in self.board.board for p in row
                if p != 0 and p.type != "King"]
        # roi seul, ou roi + un seul fou/cavalier : mat impossible
        return not rest or (len(rest) == 1 and rest[0] in ("Bishop", "Knight"))

    def _update_status(self):
        # Ne pas écraser un abandon
        if self.status == "resign":
            return
        # Cas spécial : seulement les deux rois → match nul immédiat
        if self._only_kings_left():
            self.status = "kings_draw"
            return

        in_check  = self._is_in_check()
        has_legal = self._has_any_legal_move()
        if not has_legal:
            self.status = "checkmate" if in_check else "stalemate"
        elif in_check:
            self.status = "check"
        else:
            self.status = "playing"

    def _is_in_check(self):
        king_pos = self.get_king_pos(self.board.board)
        if not king_pos:
            return False
        return king_pos in self._all_enemy_attacks(self.board.board, self.turn)

    def _has_any_legal_move(self):
        for r in range(self.rows):
            for c in range(self.cols):
                piece = self.board.board[r][c]
                if piece != 0 and piece.color == self.turn:
                    if self._legal_moves(piece):
                        return True
        return False

    def _all_enemy_attacks(self, board, color):
        attacked = set()
        for r in range(len(board)):
            for c in range(len(board[r])):
                p = board[r][c]
                if p == 0 or p.color == color:
                    continue
                if p.type == "Pawn":
                    # Un pion n'attaque que ses deux diagonales (cases vides comprises)
                    dr = -1 if p.color == WHITE else 1
                    for dc in (-1, 1):
                        rr, cc = r + dr, c + dc
                        if 0 <= rr < len(board) and 0 <= cc < len(board[0]):
                            attacked.add((rr, cc))
                else:
                    attacked.update(p.get_available_moves(r, c, board))
        return attacked

    def get_king_pos(self, board):
        for r in range(len(board)):
            for c in range(len(board[r])):
                p = board[r][c]
                if p != 0 and p.type == "King" and p.color == self.turn:
                    return (r, c)
        return None

    def change_turn(self):
        self.turn = BLACK if self.turn == WHITE else WHITE

    def _clear_en_passant_flags(self):
        for r in range(self.rows):
            for c in range(self.cols):
                p = self.board.board[r][c]
                if p != 0 and p.type == "Pawn":
                    p.en_passant_vulnerable = False

    # ═══════════════════════════════════════════════════════════════════ #
    #  Indicateur de calcul IA                                             #
    # ═══════════════════════════════════════════════════════════════════ #
    def _draw_ai_thinking(self):
        """Affiche un léger halo bleuté pendant que l'IA calcule."""
        overlay = pygame.Surface((self.width, self.height), pygame.SRCALPHA)
        overlay.fill((20, 60, 120, 30))
        self.win.blit(overlay, (0, 0))
        font = self._fhud()
        txt  = font.render("⚙  IA en train de calculer son coup...", True, (160, 220, 255))
        if COMPACT:      # bordure fine : le message va dans le panneau, sous le titre
            cx = self._board_width + self._panel_width // 2
            small = self._fhist().render("IA en train de calculer…", True, (160, 220, 255))
            self.win.blit(small, small.get_rect(center=(cx, PANEL_PAD + 34)))
            return
        cx   = self.width // 2
        cy   = BORDER // 2
        self.win.blit(txt, txt.get_rect(center=(cx, cy)))


    #  HUD — tour en cours + pièces capturées                              #
    # ═══════════════════════════════════════════════════════════════════ #
    def _panel_banner_lines(self):
        """Lignes d'objectif à afficher dans le panneau (vide par défaut ; surchargé par l'aventure)."""
        return []

    def _draw_hud(self):
        # ---- (indicateur de tour déplacé dans le panneau latéral) ----
        # ---- (compteurs de pièces capturées déplacés dans le panneau latéral) ----
        pass

    # ═══════════════════════════════════════════════════════════════════ #
    #  Panneau d'historique des coups (côté gauche)                        #
    # ═══════════════════════════════════════════════════════════════════ #
    PIECE_SYMBOLS = {
        "King": "♔", "Queen": "♕", "Rook": "♖",
        "Bishop": "♗", "Knight": "♘", "Pawn": "♙",
    }
    COL_LETTERS = "abcdefgh"

    def _move_notation(self, entry):
        sym   = self.PIECE_SYMBOLS.get(entry["type"], "?")
        fr    = entry["from"]
        to    = entry["to"]
        cap   = "×" if entry["captured"] else "-"
        col_f = self.COL_LETTERS[fr[1]]
        row_f = str(8 - fr[0])
        col_t = self.COL_LETTERS[to[1]]
        row_t = str(8 - to[0])
        return f"{sym} {col_f}{row_f}{cap}{col_t}{row_t}"

    def _draw_history_panel(self):
        """
        Petit panneau transparent en haut à gauche avec les 10 derniers coups.
        """
        if not self._history:
            return

        font     = self._fhist()
        line_h   = 16
        max_show = 12
        recent   = self._history[-max_show:]

        panel_w  = 150
        panel_h  = len(recent) * line_h + 20
        px       = 4
        py       = BORDER

        panel = pygame.Surface((panel_w, panel_h), pygame.SRCALPHA)
        pygame.draw.rect(panel, (10, 5, 2, 170), (0, 0, panel_w, panel_h),
                         border_radius=6)
        pygame.draw.rect(panel, (100, 65, 20, 120), (0, 0, panel_w, panel_h),
                         width=1, border_radius=6)
        self.win.blit(panel, (px, py))

        for i, entry in enumerate(recent):
            notation = self._move_notation(entry)
            color    = (220, 200, 150) if entry["color"] == WHITE else (160, 130, 80)
            prefix   = "●" if entry["color"] == WHITE else "○"
            txt      = font.render(f"{prefix} {notation}", True, color)
            self.win.blit(txt, (px + 6, py + 10 + i * line_h))

    # ═══════════════════════════════════════════════════════════════════ #
    #  Panneau latéral droit — stats & historique                          #
    # ═══════════════════════════════════════════════════════════════════ #
    def _draw_side_panel(self):
        """
        Panneau à droite du plateau contenant :
          - Titre décoratif
          - Numéro de tour en cours
          - Pièces capturées (Blancs / Noirs)
          - Historique des 20 derniers coups
        """
        bw   = self._board_width          # largeur du plateau seul
        px   = bw                         # x de départ du panneau
        pw   = self._panel_width
        ph   = self.height

        # ── Fond du panneau ─────────────────────────────────────────────
        panel_bg = pygame.Surface((pw, ph), pygame.SRCALPHA)
        panel_bg.fill((14, 7, 2, 255))
        self.win.blit(panel_bg, (px, 0))

        # Liseré gauche doré
        pygame.draw.line(self.win, (100, 65, 20), (px, 0), (px, ph), 2)

        font_title = self._fhud()
        font_val   = self._fsmall()
        font_hist  = self._fhist()
        font_small = self._fhist()

        cx = px + pw // 2   # centre horizontal du panneau
        y  = PANEL_PAD      # curseur vertical

        # ── Titre ───────────────────────────────────────────────────────
        title_str = ((getattr(self.network, "label", "") or "PARTIE EN LIGNE")
                     if self.network else "PARTIE")
        title = font_title.render(title_str, True, (160, 110, 30))
        self.win.blit(title, title.get_rect(center=(cx, y)))
        y += title.get_height() + 6
        pygame.draw.line(self.win, (80, 50, 15), (px + 16, y), (px + pw - 16, y), 1)
        y += 10

        # ── Objectif (mode aventure, bordure fine) ───────────────────────
        for line in self._panel_banner_lines():
            surf = font_val.render(line, True, COLOR_GOLD)
            self.win.blit(surf, surf.get_rect(center=(cx, y + surf.get_height() // 2)))
            y += surf.get_height() + 4
        if self._panel_banner_lines():
            y += 6

        # ── Badge connexion réseau ────────────────────────────────────────
        if self.network is not None:
            connected = self.network.connected
            dot_c  = (60, 210, 100) if connected else (200, 60, 60)
            status = "Connecté" if connected else "Déconnecté"
            net_tile = pygame.Surface((pw - 20, 26), pygame.SRCALPHA)
            pygame.draw.rect(net_tile, (18, 10, 3, 200), (0, 0, pw - 20, 26), border_radius=6)
            self.win.blit(net_tile, (px + 10, y))
            pygame.draw.circle(self.win, dot_c, (px + 22, y + 13), 5)
            lbl_net = font_hist.render(status, True, dot_c)
            self.win.blit(lbl_net, (px + 32, y + (26 - lbl_net.get_height()) // 2))
            # Afficher quelle couleur on joue
            side_str = "Vous jouez : Blancs" if self.my_color == WHITE else "Vous jouez : Noirs"
            lbl_side = font_hist.render(side_str, True, (150, 115, 45))
            self.win.blit(lbl_side, (px + pw - 16 - lbl_side.get_width(), y + (26 - lbl_side.get_height()) // 2))
            y += 34

        # ── Niveau IA ────────────────────────────────────────────────────
        if self.ai_color is not None:
            stars = {1: "★☆☆", 2: "★★☆", 3: "★★★"}.get(self.ai_depth, "?")
            diff_colors = {1: (80, 180, 80), 2: (220, 165, 50), 3: (200, 60, 60)}
            diff_col = diff_colors.get(self.ai_depth, COLOR_GOLD)

            diff_tile = pygame.Surface((pw - 20, 30), pygame.SRCALPHA)
            pygame.draw.rect(diff_tile, (18, 10, 3, 210), (0, 0, pw - 20, 30), border_radius=6)
            pygame.draw.rect(diff_tile, (*diff_col, 120), (0, 0, pw - 20, 30), width=1, border_radius=6)
            self.win.blit(diff_tile, (px + 10, y))

            lbl_diff  = font_small.render("Niveau IA :", True, (140, 100, 35))
            lbl_stars = font_small.render(f"{self.ai_depth_label}  {stars}", True, diff_col)
            self.win.blit(lbl_diff,  (px + 16, y + (30 - lbl_diff.get_height()) // 2))
            self.win.blit(lbl_stars, (px + pw - 16 - lbl_stars.get_width(), y + (30 - lbl_stars.get_height()) // 2))
            y += 38

        # ── Tour en cours ────────────────────────────────────────────────
        # Fond de la tuile tour
        tile_h = 46
        tile = pygame.Surface((pw - 20, tile_h), pygame.SRCALPHA)
        pygame.draw.rect(tile, (25, 14, 4, 220), (0, 0, pw - 20, tile_h), border_radius=8)
        pygame.draw.rect(tile, (100, 65, 20, 160), (0, 0, pw - 20, tile_h), width=1, border_radius=8)
        self.win.blit(tile, (px + 10, y))

        lbl_tour = font_small.render("TOUR", True, (130, 90, 30))
        val_tour = font_val.render(str(self._move_count + 1), True, COLOR_GOLD)
        self.win.blit(lbl_tour, (px + 18, y + 6))
        self.win.blit(val_tour, (px + pw - 18 - val_tour.get_width(), y + (tile_h - val_tour.get_height()) // 2))
        y += tile_h + 12

        # ── Joueur actif ─────────────────────────────────────────────────
        active_name  = self.name_white if self.turn == WHITE else self.name_black
        active_color = (240, 240, 240) if self.turn == WHITE else (40, 40, 40)
        active_bg    = (200, 200, 200) if self.turn == WHITE else (40, 25, 8)

        dot_tile = pygame.Surface((pw - 20, 30), pygame.SRCALPHA)
        pygame.draw.rect(dot_tile, (*active_bg[:3], 60), (0, 0, pw - 20, 30), border_radius=6)
        self.win.blit(dot_tile, (px + 10, y))

        dot_col = (240, 240, 240) if self.turn == WHITE else (20, 20, 20)
        pygame.draw.circle(self.win, dot_col, (px + 22, y + 15), 7)
        pygame.draw.circle(self.win, (100, 80, 40), (px + 22, y + 15), 7, 1)

        active_lbl = font_small.render(f"Au tour de  {active_name}", True, COLOR_GOLD)
        self.win.blit(active_lbl, (px + 34, y + (30 - active_lbl.get_height()) // 2))
        y += 38

        # ── Séparateur ───────────────────────────────────────────────────
        pygame.draw.line(self.win, (60, 38, 12), (px + 16, y), (px + pw - 16, y), 1)
        y += 10

        # ── Pièces capturées ─────────────────────────────────────────────
        cap_title = font_title.render("CAPTURES", True, (130, 88, 25))
        self.win.blit(cap_title, cap_title.get_rect(center=(cx, y)))
        y += cap_title.get_height() + 8

        cap_white = 16 - self.white_pieces_left
        cap_black = 16 - self.black_pieces_left

        for label, count, dot_c in [
            (self.name_white, cap_white, (230, 230, 230)),
            (self.name_black, cap_black, (20, 20, 20)),
        ]:
            row_tile = pygame.Surface((pw - 20, 34), pygame.SRCALPHA)
            pygame.draw.rect(row_tile, (20, 11, 3, 180), (0, 0, pw - 20, 34), border_radius=6)
            self.win.blit(row_tile, (px + 10, y))

            pygame.draw.circle(self.win, dot_c, (px + 22, y + 17), 6)
            pygame.draw.circle(self.win, (90, 65, 25), (px + 22, y + 17), 6, 1)

            name_s = font_small.render(label, True, (190, 150, 65))
            self.win.blit(name_s, (px + 34, y + (34 - name_s.get_height()) // 2))

            # Barre de progression + compteur
            bar_x  = px + 10
            bar_y  = y + 26
            bar_w  = pw - 20
            bar_fill = int((count / 15) * bar_w) if count > 0 else 0
            # Fond barre
            pygame.draw.rect(self.win, (35, 20, 6), (bar_x, bar_y, bar_w, 6), border_radius=3)
            if bar_fill > 0:
                pygame.draw.rect(self.win, COLOR_GOLD, (bar_x, bar_y, bar_fill, 6), border_radius=3)

            count_s = font_val.render(str(count), True, COLOR_GOLD)
            self.win.blit(count_s, (px + pw - 18 - count_s.get_width(), y + (28 - count_s.get_height()) // 2))

            y += 42

        # ── Séparateur ───────────────────────────────────────────────────
        y += 4
        pygame.draw.line(self.win, (60, 38, 12), (px + 16, y), (px + pw - 16, y), 1)
        y += 10

        # ── Historique des coups ─────────────────────────────────────────
        hist_title = font_title.render("HISTORIQUE", True, (130, 88, 25))
        self.win.blit(hist_title, hist_title.get_rect(center=(cx, y)))
        y += hist_title.get_height() + 6

        if self._history:
            line_h   = 15
            max_show = min(20, (ph - y - PANEL_PAD) // line_h)
            recent   = self._history[-max_show:]

            for i, entry in enumerate(recent):
                notation = self._move_notation(entry)
                is_white = entry["color"] == WHITE
                prefix   = "●" if is_white else "○"
                col_txt  = (210, 185, 120) if is_white else (140, 110, 55)
                num_txt  = font_hist.render(f"{prefix}", True, col_txt)
                not_txt  = font_hist.render(notation, True, col_txt)
                self.win.blit(num_txt, (px + 14, y + i * line_h))
                self.win.blit(not_txt, (px + 28, y + i * line_h))
        else:
            empty = font_hist.render("Aucun coup joué", True, (70, 50, 20))
            self.win.blit(empty, empty.get_rect(center=(cx, y + 10)))

        # ── Bouton Abandonner ─────────────────────────────────────────────
        btn_w, btn_h = pw - 24, (46 if IS_ANDROID else 36)
        btn_x = px + 12
        resign_btn_y = ph - PANEL_PAD - btn_h * 2 - 14
        can_resign = (
            (self.status in ("playing", "check") and self.network is None)
            or (self.network is not None and self.turn == self.my_color and self.status in ("playing", "check"))
        )

        self._resign_btn_rect = pygame.Rect(btn_x, resign_btn_y, btn_w, btn_h)
        mouse_pos = _mouse_pos()
        hovered_resign = self._resign_btn_rect.collidepoint(mouse_pos) and can_resign

        if can_resign:
            rbg = (55, 12, 8)  if hovered_resign else (35, 8, 6)
            rbd = (210, 80, 60) if hovered_resign else (120, 45, 30)
            rtx = (240, 110, 90) if hovered_resign else (180, 70, 50)
        else:
            rbg = (22, 12, 4)
            rbd = (50, 32, 10)
            rtx = (60, 42, 18)

        pygame.draw.rect(self.win, rbg, self._resign_btn_rect, border_radius=8)
        pygame.draw.rect(self.win, rbd, self._resign_btn_rect, 1, border_radius=8)
        resign_lbl = font_hist.render("🏳  Abandonner", True, rtx)
        self.win.blit(resign_lbl, resign_lbl.get_rect(center=self._resign_btn_rect.center))

        # ── Bouton Annuler ────────────────────────────────────────────────
        btn_y = ph - PANEL_PAD - btn_h - 6
        can_undo = bool(self._undo_stack) and self.status not in ("checkmate", "stalemate", "kings_draw", "resign")

        self._undo_btn_rect = pygame.Rect(btn_x, btn_y, btn_w, btn_h)

        # Couleur selon disponibilité + survol
        hovered   = self._undo_btn_rect.collidepoint(mouse_pos) and can_undo

        if can_undo:
            bg_col  = (55, 32, 8)  if hovered else (35, 20, 6)
            bd_col  = (220, 165, 50) if hovered else (110, 72, 18)
            tx_col  = COLOR_GOLD    if hovered else (170, 125, 40)
        else:
            bg_col  = (22, 12, 4)
            bd_col  = (50, 32, 10)
            tx_col  = (60, 42, 18)

        pygame.draw.rect(self.win, bg_col, self._undo_btn_rect, border_radius=8)
        pygame.draw.rect(self.win, bd_col, self._undo_btn_rect, 1, border_radius=8)

        btn_lbl = font_hist.render("↩  Annuler le coup", True, tx_col)
        self.win.blit(btn_lbl, btn_lbl.get_rect(center=self._undo_btn_rect.center))

    # ═══════════════════════════════════════════════════════════════════ #
    #  Écran de fin de partie                                              #
    # ═══════════════════════════════════════════════════════════════════ #
    def _draw_end_screen(self):
        # Vignette sombre (plateau seulement)
        overlay = pygame.Surface((self._board_width, self.height), pygame.SRCALPHA)
        overlay.fill((4, 2, 0, 190))
        self.win.blit(overlay, (0, 0))

        # ---- Panneau principal ----
        panel_w, panel_h = 500, 280
        px = (self._board_width  - panel_w) // 2
        py = (self.height - panel_h) // 2

        panel = pygame.Surface((panel_w, panel_h), pygame.SRCALPHA)
        pygame.draw.rect(panel, (18, 9, 3, 240), (0, 0, panel_w, panel_h),
                         border_radius=20)
        # Liseré double doré
        pygame.draw.rect(panel, (160, 100, 30, 220), (0, 0, panel_w, panel_h),
                         width=3, border_radius=20)
        pygame.draw.rect(panel, (80, 50, 10, 140), (6, 6, panel_w-12, panel_h-12),
                         width=1, border_radius=16)
        self.win.blit(panel, (px, py))

        cx = self._board_width  // 2
        cy = self.height // 2

        if self.status == "resign":
            resigned_name = (self.name_white
                             if getattr(self, '_resigned_color', None) == WHITE
                             else self.name_black)
            winner_name   = (self.name_black
                             if getattr(self, '_resigned_color', None) == WHITE
                             else self.name_white)
            winner_icon   = ("♚" if getattr(self, '_resigned_color', None) == WHITE
                             else "♔")
            main_msg  = f"{winner_name} gagne !"
            reason    = getattr(self, "_end_reason", None)
            if reason == "timeout":
                sub_msg = f"{resigned_name} a dépassé le temps imparti"
            elif reason in ("disconnect", "leave"):
                sub_msg = f"{resigned_name} a quitté la partie"
            else:
                sub_msg = f"{resigned_name} a abandonné après {self._move_count} coups"
        elif self.status == "checkmate":
            winner      = self.name_black if self.turn == WHITE else self.name_white
            winner_icon = "♚" if self.turn == WHITE else "♔"
            main_msg    = f"{winner} gagne !"
            sub_msg     = f"Échec et mat en {self._move_count} coups"
        elif self.status == "kings_draw":
            winner_icon = "♔♚"
            main_msg    = "Match nul"
            sub_msg     = "Il ne reste plus que les deux rois"
        else:
            winner_icon = "½"
            main_msg    = "Partie nulle"
            sub_msg     = "Pat — aucun coup légal"

        # Icône
        fi   = self._fbig()
        icon = fi.render(winner_icon, True, COLOR_GOLD)
        self.win.blit(icon, icon.get_rect(center=(cx, py + 65)))

        # Séparateur doré
        pygame.draw.line(self.win, (140, 90, 20),
                         (px + 40, py + 105), (px + panel_w - 40, py + 105), 1)

        # Message principal
        fm   = self._fbig()
        tx   = fm.render(main_msg, True, COLOR_GOLD)
        self.win.blit(tx, tx.get_rect(center=(cx, py + 145)))

        # Sous-titre
        fs  = self._fsmall()
        sub = fs.render(sub_msg, True, (180, 150, 80))
        self.win.blit(sub, sub.get_rect(center=(cx, py + 190)))

        # Score pièces
        score_txt = (f"Blancs : {16 - self.white_pieces_left} capturées   "
                     f"  Noirs : {16 - self.black_pieces_left} capturées")
        score = self._fhist().render(score_txt, True, (150, 120, 60))
        self.win.blit(score, score.get_rect(center=(cx, py + 225)))

        # Instruction
        if self.network is not None:
            again = "revenir au salon"
        else:
            again = "rejouer"
        restart = fs.render((f"Touchez l'écran pour {again}" if IS_ANDROID
                             else f"Appuyer sur  ESPACE  pour {again}"), True, (120, 90, 40))
        self.win.blit(restart, restart.get_rect(center=(cx, py + 258)))

    def _draw_player_tags(self):
        """
        Affiche uniquement le nom du joueur Noir en haut du plateau.
        Le joueur Blanc et l'indicateur de tour sont dans le panneau latéral.
        """
        if COMPACT:      # bordure fine : les noms sont déjà dans le panneau latéral
            return
        font = self._fhud()
        pad  = 6

        is_active = self.turn == BLACK
        dot_col   = (240, 200, 60) if is_active else (60, 40, 15)
        txt_col   = COLOR_GOLD     if is_active else (160, 120, 50)

        lbl    = font.render(self.name_black, True, txt_col)
        lw, lh = lbl.get_size()
        tag_w  = lw + pad * 2 + 16
        tag_h  = lh + pad
        tag_x  = BORDER
        tag_y  = 4

        tag = pygame.Surface((tag_w, tag_h), pygame.SRCALPHA)
        pygame.draw.rect(tag, (12, 6, 2, 180), (0, 0, tag_w, tag_h),
                         border_radius=tag_h // 2)
        if is_active:
            pygame.draw.rect(tag, (160, 110, 20, 200), (0, 0, tag_w, tag_h),
                             width=1, border_radius=tag_h // 2)
        self.win.blit(tag, (tag_x, tag_y))

        dot_r = 5
        pygame.draw.circle(self.win, dot_col,
                           (tag_x + pad + dot_r, tag_y + tag_h // 2), dot_r)
        self.win.blit(lbl, (tag_x + pad + dot_r * 2 + 4,
                            tag_y + (tag_h - lh) // 2))
