"""Тесты дебютной книги: наличие ключевых позиций, корректность выбора хода,
детерминизм при фиксированном rng, интеграция с движком.

Запуск:
    python tests/opening_book_test.py
"""
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Консоль Windows по умолчанию в cp1251 — переключаем вывод в UTF-8, иначе
# юникодные символы (→, ≈, кириллица) роняют тест с UnicodeEncodeError.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(encoding='utf-8')

from chess_game import rules as R
from chess_game import opening_book
from chess_game.enums import SideType, DifficultyType, PieceType
from chess_game.field import Field
from chess_game.move import Move
from chess_game.engine import Engine
from chess_game.game import Game


PASS = 0
FAIL = 0


def check(name, cond, detail=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f'  [PASS] {name}')
    else:
        FAIL += 1
        print(f'  [FAIL] {name}  {detail}')


def _uci(move: Move) -> str:
    return opening_book.move_to_uci(move)


def _play(field, rights, ep, uci, side):
    '''Разыграть UCI-ход и вернуть обновлённые (rights, ep, next_side).'''
    legal = R.legal_moves(field, side, rights, ep)
    mv = None
    for cand in legal:
        if _uci(cand) == uci:
            mv = cand
            break
    assert mv is not None, f'ход {uci!r} нелегален в тестовой позиции'
    R.apply_move(field, mv)
    rights = R.update_castling_rights(rights, mv)
    ep = R.en_passant_target(mv) if mv.is_double_pawn else None
    return rights, ep, SideType.opposite(side)


print('=== Тесты дебютной книги ===\n')

# 1. Стартовая позиция есть в книге.
print('1. Стартовая позиция')
start = Field()
rights = R.CastlingRights()
moves = opening_book.probe(start, SideType.WHITE, rights, None)
check('стартовая позиция в книге', bool(moves), 'нет продолжений')
# e4 и d4 — оба должны присутствовать (основные первые ходы).
ucis = {_uci(m) for m, _ in moves}
check('есть e2e4', 'e2e4' in ucis, f'ходы={ucis}')
check('есть d2d4', 'd2d4' in ucis, f'ходы={ucis}')

# 2. in_book — быстрая проверка без генерации ходов.
print('2. in_book')
check('in_book(start) True', opening_book.in_book(start, SideType.WHITE, rights, None))
# Позиция после 1.e4 e5 2.Nf3 Nc6 3.Bc4 — в книге (итальянская).
field = Field()
rights = R.CastlingRights()
ep = None
side = SideType.WHITE
for uci in ('e2e4', 'e7e5', 'g1f3', 'b8c6', 'f1c4'):
    rights, ep, side = _play(field, rights, ep, uci, side)
check('итальянская позиция в книге', opening_book.in_book(field, side, rights, ep))

# 3. pick возвращает легальный ход из списка продолжений.
print('3. pick — легальный ход')
field = Field()
rights = R.CastlingRights()
rng = random.Random(42)
mv = opening_book.pick(field, SideType.WHITE, rights, None,
                       DifficultyType.GRANDMASTER, rng=rng)
legal = R.legal_moves(field, SideType.WHITE, rights, None)
check('pick вернул ход', mv is not None)
check('ход легален', mv in legal, f'ход={mv}')

# 4. Детерминизм: фиксированный rng → один и тот же ход.
print('4. Детерминизм')
rng1 = random.Random(123)
rng2 = random.Random(123)
mv1 = opening_book.pick(start, SideType.WHITE, rights, None,
                        DifficultyType.MEDIUM, rng=rng1)
mv2 = opening_book.pick(start, SideType.WHITE, rights, None,
                        DifficultyType.MEDIUM, rng=rng2)
check('один rng → один ход', mv1 == mv2, f'{mv1} vs {mv2}')

# 5. pick уважает уровень: на гроссмейстере ход среди лучших (e4/d4),
#    на лёгком — может быть любой из книги. Запускаем много раз и проверяем,
#    что на GRANDMASTER встречаются только ходы с максимальным весом.
print('5. Уровень сложности сужает выбор')
best = max(w for _, w in opening_book.probe(start, SideType.WHITE, rights, None))
gm_moves = set()
rng = random.Random(7)
for _ in range(50):
    m = opening_book.pick(start, SideType.WHITE, rights, None,
                          DifficultyType.GRANDMASTER, rng=rng)
    gm_moves.add(_uci(m))
# На гроссмейстере порог = best * 0.9; в стартовой позиции лучшие ходы
# (e4, d4) имеют вес 1.0/0.6 — только e4 (1.0) проходит порог 0.9.
check('GM выбирает только e2e4', gm_moves == {'e2e4'}, f'ходы={gm_moves}')

# 6. Глубина: позиция глубоко в линии (8-й полуход) всё ещё в книге, но
#    после 10-го полухода книга заканчивается.
print('6. Граница книги по глубине')
field = Field()
rights = R.CastlingRights()
ep = None
side = SideType.WHITE
line = ['e2e4', 'e7e5', 'g1f3', 'b8c6', 'f1c4', 'g8f6', 'd2d3', 'f6e4']
for uci in line:
    check(f'позиция до хода {uci} в книге',
          opening_book.in_book(field, side, rights, ep))
    rights, ep, side = _play(field, rights, ep, uci, side)
# После последнего хода линии книга заканчивается.
check('конец линии — вне книги', not opening_book.in_book(field, side, rights, ep))

# 7. Интеграция с движком: opening_book_enabled=True → ход из книги (depth=0).
print('7. Интеграция с Engine')
eng_book = Engine(max_depth=3, time_limit=2.0, noise_scale=0.0,
                  opening_book_enabled=True, rng=random.Random(0))
res = eng_book.search(Field.copy(start), SideType.WHITE, rights, None)
check('ход из книги легален', res.move in R.legal_moves(start, SideType.WHITE, rights, None))
check('depth=0 (без поиска)', res.depth == 0, f'depth={res.depth}')
check('pv содержит ход', res.pv and res.pv[0] == res.move)

# Без книги — обычный поиск, depth>0.
eng_nobook = Engine(max_depth=3, time_limit=2.0, noise_scale=0.0,
                    opening_book_enabled=False)
res2 = eng_nobook.search(Field.copy(start), SideType.WHITE, rights, None)
check('без книги depth>0', res2.depth > 0, f'depth={res2.depth}')

# 8. Вне книги движок с включённой книгой ведёт себя как обычный (поиск).
print('8. Вне книги — обычный поиск')
# Позиция не из книги: мат в 1 (Qf7#). FEN из tactical_test.py (король на h8).
g = Game.from_fen('7k/5Q2/6K1/8/8/8/8/8 w - - 0 1')
eng_mate = Engine(max_depth=2, time_limit=2.0, noise_scale=0.0,
                  opening_book_enabled=True, rng=random.Random(0))
res_mate = eng_mate.search(Field.copy(g.field), g.side_to_move,
                           g.castling_rights, g.en_passant_target)
san = g.to_san(res_mate.move) if res_mate.move else None
check('вне книги находит мат в 1', san is not None and san.endswith('#'), f'ход={san}')

print(f'\n=== Итог: PASS={PASS}, FAIL={FAIL} ===')
sys.exit(1 if FAIL else 0)
