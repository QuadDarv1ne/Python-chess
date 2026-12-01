"""Встроенная дебютная книга.

Компактный набор популярных дебютов на первые ~10 полуходов: Итальянская,
Испанская, Сицилийская, Французская, Каро-Канн, Ферзевый гамбит и др. Книга
опциональна и не требует внешних данных: ключ позиции берётся из
rules.position_key, ходы хранятся как UCI-строки (e2e4, g1f3, e1g1 — рокировка,
e7e8q — превращение) и сопоставляются с легальными ходами позиции.

Выбор хода — по весам: несколько продолжений одной позиции ранжированы, и
движок выбирает случайно среди «допустимых» с учётом уровня сложности (на
лёгких уровнях диапазон шире — игра разнообразнее и слабее, на сильных —
только лучшие линии). seed делает выбор детерминированным (нужен для тестов).
"""
import random

from chess_game import rules as R
from chess_game.enums import PieceType, SideType, DifficultyType
from chess_game.field import Field
from chess_game.move import Move
from chess_game.point import Point


# --- Кодирование хода в UCI и обратно ----------------------------------------

def _square_index(x: int, y: int) -> int:
    '''Индекс клетки в UCI-строке: a1=0, b1=1, ..., h8=63.'''
    return y * 8 + x


def move_to_uci(move: Move) -> str:
    '''UCI-строка хода: «e2e4», «e1g1» (рокировка), «e7e8q» (превращение).'''
    def sq(x, y):
        return chr(ord('a') + x) + str(8 - y)
    s = sq(move.from_x, move.from_y) + sq(move.to_x, move.to_y)
    if move.is_promotion:
        s += move.promotion.letter.lower()
    return s


def _uci_to_move(uci: str, legal: list) -> Move:
    '''Найти легальный ход по его UCI-строке. None, если такого нет.'''
    target = uci.lower()
    for mv in legal:
        if move_to_uci(mv) == target:
            return mv
    return None


# --- Дебютная книга ----------------------------------------------------------
#
# Книга хранится как «дерево продолжений»: каждый узел — позиция (по её ключу),
# список пар (UCI-ход, вес). Вес — относительная «популярность/сила» линии:
# 1 — основной, 0.5 — второстепенный, 0.25 — редкий. Ключ позиции берётся из
# R.position_key(field, side, rights, ep), поэтому книга полностью совместима
# с детекцией повторений движка.
#
# Дерево построено от стартовой позиции: для генерации ключей разыгрываются
# ходы от Field() со стандартной расстановкой. Это гарантирует, что ключи
# совпадают с теми, что движок видит в реальной партии.

_BOOK = None  # ленивая инициализация (см. _build_book)


def _play(field: Field, rights: R.CastlingRights, ep: Point,
          uci: str, side: SideType):
    '''Разыграть UCI-ход от позиции и вернуть (rights, ep, next_side).

    Ход считается легальным (взят из реальных партий), проверка in_check
    опускается для скорости построения книги.
    '''
    legal = R.pseudo_legal_moves(field, side, rights, ep)
    mv = _uci_to_move(uci, legal)
    if mv is None:
        raise ValueError(f'книга: ход {uci!r} нелегален в позиции')
    R.apply_move(field, mv)
    rights = R.update_castling_rights(rights, mv)
    ep = R.en_passant_target(mv) if mv.is_double_pawn else None
    return rights, ep, SideType.opposite(side)


def _key(field: Field, side: SideType, rights: R.CastlingRights, ep: Point) -> bytes:
    return R.position_key(field, side, rights, ep)


def _build_book() -> dict:
    '''Построить словарь {ключ_позиции: [(uci, вес), ...]} от стартовой позиции.

    Каждая строка — отдельная линия: ходы разыгрываются последовательно, а в
    каждой промежуточной позиции ключ добавляется с соответствующим продолжением.
    Если две линии проходят через одну позицию, их продолжения суммируются.
    '''
    book = {}

    def add(field, side, rights, ep, uci, weight):
        book.setdefault(_key(field, side, rights, ep), []).append((uci, weight))

    # Каждая линия — список (ход, вес_продолжения). Веса: 1.0 основная, 0.6
    # разумная альтернатива, 0.3 редкая. Линии выбраны так, чтобы покрыть
    # самые частые ответы на 1.e4 и 1.d4, плюс пара боковых.
    lines = [
        # --- 1.e4 e5: Итальянская, Испанская, Шотландская ---
        [('e2e4', 1.0), ('e7e5', 1.0),    # 1.e4 e5
         ('g1f3', 1.0), ('b8c6', 1.0),    # 2.Nf3 Nc6
         ('f1c4', 1.0), ('g8f6', 0.6),    # 3.Bc4 Nf6 (итальянская, две коня)
         ('d2d3', 0.6), ('f6e4', 0.3)],   # 4.d3 Nxe4 (ловушка)
        [('e2e4', 1.0), ('e7e5', 1.0),
         ('g1f3', 1.0), ('b8c6', 1.0),
         ('f1c4', 1.0), ('f8c5', 1.0),    # 3...Bc5 (итальянская, классика)
         ('d2d3', 0.6), ('g8f6', 0.6)],   # 4.d3 Nf6
        [('e2e4', 1.0), ('e7e5', 1.0),
         ('g1f3', 1.0), ('b8c6', 1.0),
         ('f1b5', 1.0),                   # 3.Bb5 — Испанская
         ('a7a6', 1.0),                   # 3...a6 (морфиевская защита)
         ('b5a4', 0.6), ('g8f6', 0.6),    # 4.Ba4 Nf6
         ('d2d3', 0.3), ('f6e4', 0.3)],   # 5.d3 Nxe4
        [('e2e4', 1.0), ('e7e5', 1.0),
         ('g1f3', 1.0), ('b8c6', 1.0),
         ('d2d4', 0.6), ('e5d4', 0.6),    # 3.d4 exd4 — Шотландская
         ('f3d4', 0.6), ('g8f6', 0.3)],   # 4.Nxd4 Nf6

        # --- 1.e4 c5: Сицилийская ---
        [('e2e4', 1.0), ('c7c5', 0.6),    # 1.e4 c5
         ('g1f3', 1.0), ('d7d6', 1.0),    # 2.Nf3 d6
         ('d2d4', 1.0), ('c5d4', 1.0),    # 3.d4 cxd4
         ('f3d4', 1.0), ('g8f6', 0.6),    # 4.Nxd4 Nf6
         ('f1c4', 0.3), ('e7e5', 0.3)],   # 5.Bc4 e5 (классика)
        [('e2e4', 1.0), ('c7c5', 0.6),
         ('g1f3', 1.0), ('d7d6', 1.0),
         ('d2d4', 1.0), ('c5d4', 1.0),
         ('f3d4', 1.0), ('g8f6', 0.6),
         ('c1g5', 0.6), ('a7a6', 0.3)],   # 5.Bg5 a6

        # --- 1.e4 e6: Французская ---
        [('e2e4', 1.0), ('e7e6', 0.3),    # 1.e4 e6
         ('d2d4', 1.0), ('d7d5', 1.0),    # 2.d4 d5
         ('b1d2', 0.6), ('c7c5', 0.3),    # 3.Nd2 c5
         ('e4d5', 0.3), ('e6d5', 0.3),    # 4.exd5 exd5
         ('g1f3', 0.3), ('b8c6', 0.3)],   # 5.Ngf3 Nc6

        # --- 1.e4 c6: Каро-Канн ---
        [('e2e4', 1.0), ('c7c6', 0.3),    # 1.e4 c6
         ('d2d4', 1.0), ('d7d5', 1.0),    # 2.d4 d5
         ('b1c3', 0.6), ('d5e4', 0.6),    # 3.Nc3 dxe4
         ('c3e4', 0.6), ('g8f6', 0.3)],   # 4.Nxe4 Nf6

        # --- 1.d4: Ферзевый гамбит ---
        [('d2d4', 0.6), ('d7d5', 0.6),    # 1.d4 d5
         ('c2c4', 1.0), ('e7e6', 1.0),    # 2.c4 e6 (принятый гамбит)
         ('b1c3', 0.6), ('g8f6', 0.6),    # 3.Nc3 Nf6
         ('c1g5', 0.3), ('f8e7', 0.3)],   # 4.Bg5 Be7
        [('d2d4', 0.6), ('d7d5', 0.6),
         ('c2c4', 1.0), ('c7c6', 0.3),    # 2...c6 (славянская)
         ('b1c3', 0.3), ('g8f6', 0.3)],   # 3.Nc3 Nf6

        # --- 1.d4 d5 2.c4 dxc4: Принятый ферзевый гамбит (для разнообразия) ---
        [('d2d4', 0.6), ('d7d5', 0.6),
         ('c2c4', 1.0), ('d5c4', 0.3),    # 2...dxc4 (принятый)
         ('g1f3', 0.3), ('b8c6', 0.3)],   # 3.Nf3 Nc6
    ]

    for line in lines:
        field = Field()
        rights = R.CastlingRights()
        ep = None
        side = SideType.WHITE
        for uci, w in line:
            add(field, side, rights, ep, uci, w)
            rights, ep, side = _play(field, rights, ep, uci, side)

    return book


def _book():
    '''Ленивая инициализация книги (один раз на процесс).'''
    global _BOOK
    if _BOOK is None:
        _BOOK = _build_book()
    return _BOOK


# --- Выбор хода -------------------------------------------------------------

# Доля «допустимых» ходов по весу относительно лучшего в зависимости от уровня.
# На лёгком уровне берём все продолжения (даже редкие) — игра разнообразнее и
# слабее; на гроссмейстере — только лучшие линии.
_FRACTION = {
    DifficultyType.EASY: 0.2,
    DifficultyType.MEDIUM: 0.4,
    DifficultyType.HARD: 0.7,
    DifficultyType.GRANDMASTER: 0.9,
}


def probe(field: Field, side: SideType, rights: R.CastlingRights, ep: Point) -> list:
    '''Вернуть список [(Move, вес)] для позиции из книги. Пусто, если позиции нет.

    Только легальные ходы: UCI из книги сопоставляются с текущими legal_moves.
    Веса берутся из книги (дублирующиеся линии суммируются через max, чтобы
    «популярнее» не задавило редкую альтернативу).
    '''
    book = _book()
    key = _key(field, side, rights, ep)
    entries = book.get(key)
    if not entries:
        return []
    legal = R.legal_moves(field, side, rights, ep)
    # Суммируем веса одинаковых ходов (несколько линий могут вести к одному
    # продолжению); используем max, чтобы редкий ход не растворился.
    weight_by_uci = {}
    for uci, w in entries:
        weight_by_uci[uci] = max(weight_by_uci.get(uci, 0.0), w)
    result = []
    for uci, w in weight_by_uci.items():
        mv = _uci_to_move(uci, legal)
        if mv is not None:
            result.append((mv, w))
    return result


def pick(field: Field, side: SideType, rights: R.CastlingRights, ep: Point,
         difficulty: DifficultyType = DifficultyType.MEDIUM,
         rng: random.Random = None) -> Move:
    '''Выбрать ход из книги для позиции или None, если позиция не в книге.

    Выбор — взвешенный случайный среди «допустимых» продолжений: отсекаем
    ходы с весом ниже (лучший × (1 − _FRACTION[difficulty])). На лёгком уровне
    порог ниже — берём почти всё; на гроссмейстере — только лучшие.
    '''
    candidates = probe(field, side, rights, ep)
    if not candidates:
        return None
    best_w = max(w for _, w in candidates)
    frac = _FRACTION.get(difficulty, 0.4)
    threshold = best_w * frac
    pool = [(mv, w) for mv, w in candidates if w >= threshold]
    if not pool:
        pool = candidates
    r = rng if rng is not None else random
    moves = [mv for mv, _ in pool]
    weights = [w for _, w in pool]
    return r.choices(moves, weights=weights, k=1)[0]


def in_book(field: Field, side: SideType, rights: R.CastlingRights, ep: Point) -> bool:
    '''Есть ли позиция в книге (быстрая проверка без генерации ходов).'''
    return _key(field, side, rights, ep) in _book()
