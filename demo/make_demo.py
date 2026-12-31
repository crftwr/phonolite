"""The demo film: a song made from nothing, then performed.

    .venv/bin/python demo/make_demo.py                    # demo/phonolite_demo_ja.mp4
    .venv/bin/python demo/make_demo.py --lang en
    .venv/bin/python demo/make_demo.py --sound-only       # only the sound and the song, to try the music
    .venv/bin/python demo/make_demo.py --stills 20 95.5   # only these pictures

Everything in the song is put there by touches and button presses; nothing is
written to it behind the app's back.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

from phonolite.app import Tracker  # noqa: E402
from phonolite.engine import FX_ORDER, LIVE_FX  # noqa: E402
from phonolite.library import Library  # noqa: E402
from phonolite.model import demo_song  # noqa: E402
from phonolite.ui import ROWS_Y, phrase_columns, song_columns  # noqa: E402
from studio import Film  # noqa: E402

WORDS = {
    "title": {"ja": ("PHONOLITE", "2画面携帯ゲーム機のための\nポケット音楽スタジオ", "Retroid Pocket Duo 向けに開発中", "デモ：ゼロから1曲を作る"),
              "en": ("PHONOLITE", "A pocket music studio\nfor dual-screen handhelds", "Built for the Retroid Pocket Duo",
                     "Demo: making a song from scratch")},
    "top": {"ja": ("上画面", "曲の全体と\n鳴っている音を見る"), "en": ("Top screen", "The whole song, and\nwhat you hear")},
    "touch": {"ja": ("タッチ画面", "打ち込む、描く、\n演奏する"), "en": ("Touch screen", "Edit, draw\nand play")},
    "pad": {"ja": ("ボタン", "よく使う操作の\nショートカット"), "en": ("Buttons", "Shortcuts for\nquick editing")},
    "new": {"ja": ("新しい曲", "空のソングから。\n上画面の背景は音に反応する映像です"), "en": ("A new song", "It starts empty. The picture\non the top screen follows the sound")},
    "drums": {"ja": ("ドラムを叩く", "RECを押すとループが回り始め、\n叩いた音が拍に揃って重なります"),
              "en": ("Tap the drums", "With REC on the row goes round,\nand each hit lands on the beat")},
    "roll": {"ja": ("ロールで16分", "パッドを押している間、\nテンポに合わせて連打します"),
             "en": ("Roll the hats", "A pad held repeats\nin time with the song")},
    "steps": {"ja": ("ステップで仕上げ", "同じリズムを16マスで表示。\n触れたところに音が入ります"),
              "en": ("Fix it by hand", "The same rhythm as 16 steps:\ntouch one to put a hit")},
    "bass": {"ja": ("ベースを描く", "ピアノロールを指でなぞって\n1小節のフレーズに"),
             "en": ("Draw a bass line", "One bar, touched into\nthe piano roll")},
    "cut": {"ja": ("フィルターを描く", "音の明るさ（CUT）の動きを\n1本の線で"),
            "en": ("Draw the filter", "CUT, in one stroke\nacross the bar")},
    "chain": {"ja": ("1小節を4小節に", "同じフレーズを移調して並べ、\nAm – F – C – G の進行に"),
              "en": ("One bar becomes four", "The same phrase, transposed:\nAm – F – C – G")},
    "chords": {"ja": ("コードを重ねる", "1つの音にCHDを付けると和音に。\n複製して数値だけ変えます"),
               "en": ("Add the chords", "CHD turns one note into three.\nClone it, change the numbers")},
    "sound": {"ja": ("音色を作る", "鳴らしたまま、\nスライダーで柔らかいパッドに"),
              "en": ("Shape the sound", "A soft pad, by sliders,\nwhile it plays")},
    "arp": {"ja": ("ベルのアルペジオ", "進行はベースと同じ移調で"),
            "en": ("A bell arpeggio", "Transposed as the bass is")},
    "lead": {"ja": ("メロディを弾く", "鍵盤で演奏すると、\nそのままソングに書き込まれます"),
             "en": ("Play the melody", "What the keys play\ngoes straight into the song")},
    "echo": {"ja": ("エコーをかける", "ECHでメロディに奥行きを"),
             "en": ("Give it an echo", "ECH, for some depth")},
    "mix": {"ja": ("ミックス", "8トラックの音量を整えます"), "en": ("Mix", "Eight faders")},
    "arrange": {"ja": ("曲に組み立てる", "4小節のパターンをコピー。\n入れる場所と休む場所を決めます"),
                "en": ("Arrange it", "Four bars, copied into ten rows:\nwho plays where, and who rests")},
    "live": {"ja": ("完成。頭から再生", "イントロから少しずつ音が増えていきます"),
             "en": ("Done. From the top", "It starts with little, and grows")},
    "fx": {"ja": ("ライブエフェクト", "XYパッドでフィルターとリピート"),
           "en": ("Live effects", "Filter and repeat, on an XY pad")},
    "drop": {"ja": ("いま作った曲です", "最初にあったのは初期音色だけ。\n音符も展開も、ここまでの操作で入れました"),
             "en": ("Made just now", "It began with the starting sounds only:\nevery note was put in as you saw")},
    "end": {"ja": ("PHONOLITE", "無料・オープンソース", "github.com/crftwr/phonolite"),
            "en": ("PHONOLITE", "Free and open source", "github.com/crftwr/phonolite")},
}
NUMBERED = ("new", "drums", "bass", "chords", "arp", "lead", "mix", "arrange", "live")
PART_OF = {"roll": "drums", "steps": "drums", "cut": "bass", "chain": "bass", "sound": "chords", "echo": "lead",
           "fx": "live", "drop": "live"}

KICK, SNARE, HAT, OPEN = range(4)               # the pads of a new song
C4 = 60
#: The melody, a bar a line: (step, note, how many steps it is held).
MELODY = (
    ((0, 76, 3), (3, 74, 3), (6, 72, 2), (8, 69, 5), (14, 72, 2)),
    ((0, 72, 3), (3, 69, 3), (6, 72, 2), (8, 77, 4), (12, 76, 3)),
    ((0, 79, 3), (3, 76, 3), (6, 74, 2), (8, 76, 5), (14, 74, 2)),
    ((0, 74, 3), (3, 71, 3), (6, 74, 2), (8, 71, 4), (12, 67, 3)),
)
#: Which tracks play in each row of the song.
ROWS = ("....C.A.", "K.H.C.A.", "K.HBC.A.", "KSHBCLA.", "KSHBCLA.", "....CLA.", "..H.C.A.", "KSHBCLA.", "KSHBCLA.",
        "K.H.C.A.")


def play(p, words):
    """What the hands do. p: studio.Player."""
    t = p.t

    def say(key):
        head = NUMBERED.index(PART_OF.get(key, key)) + 1
        p.say(f"{head} / {len(NUMBERED)}", *words[key])

    def tap(spot, **kw):
        return p.tap(spot, **kw)

    def hit(lane, deep=0.62):                   # deeper is louder
        return p.zone("hits", (lane % 2 + 0.5) / 2, (lane // 2 + deep) / 2)

    def roll(step, note):
        row = 12 - (note - (t.octave + 1) * 12)
        return p.zone("roll", (step + 0.5) / 16, (row + 0.5) / 14)

    def level(step, value, lo=0, hi=255):       # on the pads with bars
        return p.zone("bars", (step + 0.5) / 16, 0.05 + 0.9 * (hi - value) / (hi - lo))

    def brush(letter):
        return p.zone("brush", (FX_ORDER.index(letter) + 1.5) / (len(FX_ORDER) + 1), 0.5)

    def cell(row, track):
        return song_columns(t.pads.size[0])[track] + 1, ROWS_Y + row + 0.5

    def step_cell(step, col):
        return phrase_columns(t.pads.size[0])[0][col] + 1, ROWS_Y + step + 0.5

    def key(note):
        white = (0, 2, 4, 5, 7, 9, 11).index(note % 12) + 7 * (note // 12 - 1 - t.octave)
        return p.zone("keys", (white + 0.5) / 15, 0.8)

    def slider(label, value):
        """Where an instrument's slider has a value, 0..1 of its way."""
        from phonolite.model import inst_fields
        fields = [f[1] for f in inst_fields(t.song.insts[t.inst].type)]
        rows, i = -(-len(fields) // 2), fields.index(label)
        return p.zone("sliders", (i // rows + 0.04 + 0.92 * value) / 2, (i % rows + 0.5) / rows)

    def visual(name):
        """On to a picture of the visualizer."""
        while t.visual != name:
            yield from p.press("select", "l1", rest=0.06)

    def new_part(track, *more):
        """A track's first chain, from the SONG screen, with a phrase and what
        the buttons in `more` put on the next three steps. A track comes in
        when the row starts again: the chain must be whole by then, or it
        would run beside the others."""
        if p.heard_at(0, 0.0, bar=0) - p.clock.now < 3.6:
            yield from p.until(p.heard_at(0, 0.0, bar=0) + 0.05)
        yield from tap(cell(0, track))
        yield from tap(p.bar("NEW"))
        yield from tap(p.bar("OPEN CHAIN"))
        yield from tap(p.bar("NEW"))
        for button in more:
            yield from p.press("dpad_down", rest=0.07)
            yield from p.press(button, rest=0.1)
        while t.chain_step:
            yield from p.press("dpad_up", rest=0.06)

    def open_roll(octave):
        """Into the phrase, to its piano roll."""
        yield from tap(p.bar("OPEN PHRASE"))
        if (t.phrase_step, t.phrase_col) != (0, 0):
            yield from tap(step_cell(0, 0))
        yield from tap(p.bar("DRAW"))
        while t.octave != octave:
            yield from tap(p.zone("octave", 0.88 if t.octave < octave else 0.12, 0.5), move=0.12, rest=0.03)

    def transposes(*values):
        """The chain's phrases, moved up or down by semitones."""
        if t.chain_col == 0:
            yield from p.press("dpad_right", rest=0.15)
        yield from tap(p.bar("DRAW"))
        for i, v in enumerate(values, 1):
            yield from tap(level(i, v, -24, 24), move=0.22)
        yield 0.35
        yield from tap(p.bar("LIST"))

    # --- the device, with the song the app starts with, and what is what on it
    p.shot, p.shot_was, p.shot_at, p.title = "angle", "angle", 0.0, words["title"]
    p.labels = (("right", 130, (1835, 420), *words["top"]), ("left", 740, (822, 1560), *words["touch"]),
                ("right", 520, (1990, 1145), *words["pad"]))
    for button in ("cancel", "cancel", "dpad_down", "dpad_down"):       # up to SONG, to its third row
        yield from p.press(button, rest=0.0)
    yield from p.press("start", rest=4.3)
    p.show("front")
    yield 5.2
    p.show(None)
    yield 1.3
    # --- an empty song
    say("new")
    yield 0.4
    yield from tap(p.nav("menu"), move=0.5)
    yield 0.3
    yield from tap(p.sheet("SONGS"))
    yield 0.5
    yield from tap(p.bar("NEW SONG"))
    yield 0.5

    # --- drums
    p.look("work")
    say("drums")
    yield from tap(p.nav("live"), move=0.4)
    yield from tap(p.nav("DRUMS"))
    yield 0.4
    yield from tap(p.bar("● REC"))
    yield 0.1
    first = p.heard_at(0, 0.7)
    beat = 4 * t.step_frames() / 48000
    for i in range(4):
        yield from p.tap_at(hit(KICK), first + i * beat)
    for i in (1, 3):
        yield from p.tap_at(hit(SNARE), first + (4 + i) * beat)
    say("roll")
    yield from tap(p.zone("rolls", 2.5 / 4, 0.5), move=0.2, rest=0.0)
    start = p.heard_at(0, 0.3)
    yield from p.tap_at(hit(HAT, 0.2), start, hold=15.2 * beat / 4)
    yield from tap(p.zone("rolls", 0.5 / 4, 0.5), move=0.2, rest=0.0)
    start = p.heard_at(2, 0.3)
    for i in range(4):
        yield from p.tap_at(hit(OPEN, 0.45), start + i * beat)
    yield 0.2
    yield from tap(p.bar("● REC"))
    say("steps")
    yield from tap(p.bar("STEPS"))
    yield 0.2
    for lane, step, high in ((KICK, 10, 0.5), (KICK, 15, 0.5), (SNARE, 7, 0.85), (SNARE, 15, 0.85)):
        yield from tap(p.zone("cells", (step + 0.5) / 16, (lane + high) / 4))
    yield 0.8

    # --- bass
    say("bass")
    yield from visual("COLONY")
    yield from tap(p.nav("live"))
    yield from new_part(3, *["confirm"] * 3)
    yield from open_roll(1)
    for step, note in ((0, 33), (3, 33), (6, 33), (8, 33), (11, 33), (14, 28)):
        yield from tap(roll(step, note), move=0.17, rest=0.03)
    yield from tap(p.zone("octave", 0.88, 0.5))
    for step in (2, 10):
        yield from tap(roll(step, 45), move=0.2, rest=0.05)
    yield 0.6
    say("cut")
    for _ in range(3):
        yield from p.press("dpad_right", rest=0.13)
    yield from tap(brush("C"))
    yield from p.stroke([level(s, v) for s, v in ((0, 40), (3, 62), (6, 105), (9, 150), (12, 120), (15, 60))], 1.5)
    yield 1.4
    say("chain")
    yield from p.press("cancel", rest=0.3)
    yield from tap(p.bar("LIST"))
    yield from transposes(-4, 3, -2)
    yield 1.2

    # --- chords
    say("chords")
    yield from visual("INK")
    yield from tap(p.nav("SONG"))
    yield from new_part(4, *["confirm"] * 3)
    yield from open_roll(3)
    yield from tap(roll(0, 57))
    for _ in range(2):
        yield from p.press("dpad_right", rest=0.13)
    yield from tap(p.zone("grid", 4.5 / 8, 0.5 / 4))        # 04: the pulse lead's sound
    yield from p.press("dpad_right", rest=0.13)
    yield from tap(brush("H"))
    yield from tap(level(0, 0x37), move=0.3)
    yield 0.3
    yield from tap(p.bar("LIST"))
    # the other three bars: a clone each, its note and its chord changed (37 to 38, 59, 47)
    for step, (down, sixteens, ones) in enumerate(((0, 0, 1), (2, 2, 2), (2, 1, 0)), 1):
        yield from p.press("cancel", rest=0.16)
        while t.chain_step != step:
            yield from p.press("dpad_down")
        yield from p.press("west", "l2", rest=0.18)
        yield from p.press("confirm", rest=0.18)
        while t.phrase_col > 0:
            yield from p.press("dpad_left", rest=0.05)
        for _ in range(down):
            yield from p.press("dpad_down", "r1", rest=0.1)
        for _ in range(4):
            yield from p.press("dpad_right", rest=0.05)
        for _ in range(abs(sixteens)):
            yield from p.press("dpad_right" if sixteens > 0 else "dpad_left", "r1", rest=0.1)
        for _ in range(abs(ones)):
            yield from p.press("dpad_up" if ones > 0 else "dpad_down", "r1", rest=0.1)
        yield 0.15
    yield 0.4
    say("sound")
    yield from tap(p.nav("INST"))
    yield 0.2
    lead = 7                                    # the sound as it is, kept for the melody
    yield from tap(p.bar("CLONE"))
    assert t.inst == lead
    while t.inst != 4:
        yield from tap(p.bar("‹ INST"), move=0.12, rest=0.05)
    yield from tap(p.zone("type", 1.5 / 6, 0.5))
    for label, was, now in (("CUTOFF", 0.6, 0.36), ("SUSTAIN", 0.5, 0.85), ("ATTACK", 0.06, 0.3), ("RELEASE", 0.27, 0.5),
                            ("DETUNE", 0.3, 0.62), ("REVERB", 0.3, 0.6)):
        yield from p.stroke([slider(label, was), slider(label, now)], 0.42, move=0.25, rest=0.05)
    yield 1.2

    # --- bells
    say("arp")
    yield from visual("MANDALA")
    yield from tap(p.nav("SONG"))
    yield from new_part(6, *["confirm"] * 3)
    yield from open_roll(4)
    for i, (step, note) in enumerate(((0, 69), (2, 64), (3, 71), (6, 69), (8, 64), (10, 71), (11, 69), (14, 64))):
        yield from tap(roll(step, note), move=0.15, rest=0.03)
        if i == 0:                              # the first note names the instrument, the others take it
            for _ in range(2):
                yield from p.press("dpad_right", rest=0.1)
            yield from tap(p.zone("grid", 5.5 / 8, 0.5 / 4))
            for _ in range(2):
                yield from p.press("dpad_left", rest=0.1)
    yield from p.press("cancel", rest=0.25)
    yield from tap(p.bar("LIST"))
    yield from transposes(-4, 3, -2)
    yield 0.6

    # --- the melody: a phrase for each bar, then the keys
    say("lead")
    yield from visual("PLATES")
    yield from tap(p.nav("SONG"))
    yield from new_part(5, *["north"] * 3)
    yield from tap(p.nav("live"))
    yield from tap(p.nav("KEYS"))
    yield 0.1
    while t.last_inst != lead:
        yield from tap(p.zone("tune", 0.94 if t.last_inst < lead else 0.56, 0.5), move=0.15, rest=0.04)
    yield from tap(p.bar("● REC"))
    start = p.heard_at(0, 0.6, bar=0)
    each = beat / 4
    for bar, notes in enumerate(MELODY):
        for step, note, long in notes:
            yield from p.tap_at(key(note), start + (bar * 16 + step) * each, hold=long * each - 0.09, move=0.08)
    yield 0.25
    yield from tap(p.bar("● REC"))
    say("echo")
    yield from tap(p.nav("live"))
    while t.chain_step:
        yield from p.press("dpad_up", rest=0.08)
    yield from tap(p.nav("PHRASE"))
    yield from tap(step_cell(0, 3))
    yield from tap(p.bar("DRAW"))
    yield from tap(brush("E"))
    yield from tap(level(0, 0x58), move=0.3)
    yield 1.6
    yield from tap(p.bar("LIST"))

    # --- the mix
    say("mix")
    yield from visual("TUNNEL")
    yield from tap(p.nav("live"))
    yield from tap(p.nav("MIX"))
    for track, v in ((4, 0.68), (5, 0.96), (6, 0.52), (3, 0.76), (0, 0.88)):
        yield from p.stroke([p.zone("faders", (track + 0.5) / 8, 0.04 + 0.92 * (1 - a)) for a in (0.8, v)], 0.35, move=0.22,
                            rest=0.05)
    yield from tap(p.bar("LOOP ROW"))
    yield 0.6

    # --- the song
    say("arrange")
    yield from visual("COLONY")
    yield from tap(p.nav("live"))
    yield from tap(p.nav("SONG"))
    # a rest is a chain too, one with nothing in it: an empty cell would send its track back
    yield from new_part(7, *["confirm"] * 3)
    yield from p.press("cancel", rest=0.2)
    yield from tap(cell(0, 0), rest=0.2)
    quick = 0.055
    for track, letter in enumerate("KSHBCLA."):
        yield from p.press("confirm", "l2", rest=quick)
        for row in range(1, len(ROWS)):
            yield from p.press("dpad_down", rest=quick * 0.7)
            if ROWS[row][track] == letter != ".":
                yield from p.press("north", "l2", rest=quick)
            else:                               # last_chain is the rest
                yield from p.press("confirm", rest=quick)
        yield from p.press("dpad_up", "l2", rest=quick)
        if track < 7:
            yield from p.press("dpad_right", rest=quick)
    yield from p.press("confirm", "l2", rest=0.2)
    for track in (5, 3, 2, 1, 0):               # the first row starts with little
        while t.track > track:
            yield from p.press("dpad_left", rest=0.07)
        yield from p.press("north", "l2", rest=0.3)
    yield 1.6

    # --- the show
    yield from tap(p.nav("play"))
    p.look("play")
    say("live")
    yield from tap(p.bar("MORE"))
    yield from tap(p.sheet("LOOP ROW"))
    yield from tap(p.sheet("CLOSE"))
    yield from visual("TUNNEL")
    yield 0.3
    began = p.clock.now + 0.3
    yield from p.tap_at(p.nav("play"), began)
    row = 64 * each

    def at(n, before=0.0):                      # when a row of the song comes
        return p.until(began + n * row - before)

    def xy(x, y):
        return p.zone("xy", 0.03 + 0.94 * x, 0.04 + 0.92 * (1 - y))

    def effect(name):
        return p.zone("effects", (LIVE_FX.index(name) + 0.5) / len(LIVE_FX), 0.5)
    yield 2.5
    yield from tap(p.nav("live"))
    yield from tap(p.nav("FX"))
    say("fx")
    yield from tap(effect("FILTER"))
    yield from at(2, row / 2 + 0.25)
    yield from p.stroke([xy(0.52, 0.3), xy(0.8, 0.55), xy(0.86, 0.6)], row / 2 - 0.1, move=0.2)     # thin, then the bass comes
    yield from at(3, 5 * each)
    yield from tap(effect("REPEAT"), move=0.15, rest=0.0)
    yield from at(3, 4 * each + 0.02)
    yield from p.stroke([xy(0.58, 0.0), xy(0.75, 0.0)], 3 * each - 0.1, move=0.0, rest=0.0)
    yield from at(3)
    say("drop")
    yield from visual("COLONY")
    yield from at(4, 4 * each)
    yield from p.stroke([xy(0.42, 0.0), xy(0.58, 0.0)], 3 * each - 0.1, move=0.2, rest=0.0)
    yield from at(4, -0.3)
    yield from tap(p.nav("MIX"))
    yield from at(5)
    yield from visual("INK")
    yield from tap(p.nav("KEYS"))
    yield from tap(p.zone("tracks", 5.5 / 8, 0.5))
    yield from at(6, -0.2)
    yield from tap(p.nav("FX"))
    yield from tap(effect("FILTER"))
    yield from p.stroke([xy(0.52, 0.3), xy(0.7, 0.5), xy(0.9, 0.65)], row - 9 * each - 1.6, rest=0.0)
    yield from tap(effect("REPEAT"), move=0.15, rest=0.0)
    yield from at(7, 8 * each)
    yield from p.stroke([xy(0.25, 0.0), xy(0.42, 0.0), xy(0.58, 0.0), xy(0.75, 0.0), xy(0.92, 0.0)], 8 * each - 0.17,
                        move=0.1, rest=0.0)
    yield from at(7)
    yield from visual("MANDALA")
    yield from at(8)
    yield from visual("PLATES")
    yield from at(9, 4 * each)
    yield from p.stroke([xy(0.42, 0.0), xy(0.75, 0.0)], 3 * each - 0.1, move=0.2, rest=0.0)
    yield from at(9)
    yield from tap(effect("FILTER"))
    yield from p.stroke([xy(0.48, 0.3), xy(0.3, 0.3), xy(0.08, 0.2)], row - 1.6, rest=0.0)
    yield from at(10, 0.03)
    yield from tap(p.nav("play"), move=0.0)
    yield 0.5
    p.title = words["end"]
    p.show("angle")
    yield 5.0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lang", choices=("ja", "en"), default="ja")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--sound-only", action="store_true", help="a .wav and the song's .json instead of the film")
    ap.add_argument("--stills", type=float, nargs="+", help="only these pictures, in seconds")
    ap.add_argument("--jobs", type=int, default=4, help="processes that draw, each a part of the film")
    ap.add_argument("--part", type=float, nargs=2, help=argparse.SUPPRESS)
    args = ap.parse_args()
    out = args.out or HERE / f"phonolite_demo_{args.lang}.mp4"

    with tempfile.TemporaryDirectory() as folder:           # the app saves its songs here
        songs = Path(folder)
        for f in (HERE.parent / "songs").glob("*.json"):
            shutil.copy2(f, songs)
        film = Film(lambda engine: Tracker(engine, demo_song(engine), library=Library(songs)))
        film.app.t.visual = "TUNNEL"                        # as with --visual tunnel
        words = {k: v[args.lang] for k, v in WORDS.items()}

        def script(p):
            return play(p, words)
        if args.part:
            return film.draw_part(script, out, *args.part)
        if args.stills:
            return film.run(script, stills=args.stills, still_dir=out.parent)
        film.run(script)
        print(f"{film.length:.1f} s; captions at", *(f"{at:.1f} {title}" for at, title in film.player.said), sep="\n  ")
        if args.sound_only:
            film.write_sound(out.with_suffix(".wav"))
            film.app.t.song.save(out.with_suffix(".json"))
            return
        frames = int(film.length * 60)
        cuts = [frames * i // args.jobs / 60 for i in range(args.jobs + 1)]
        parts = [out.with_suffix(f".{i}.mp4") for i in range(args.jobs)]
        jobs = [subprocess.Popen([sys.executable, __file__, "--lang", args.lang, "--out", str(f), "--part", str(a), str(b)])
                for f, a, b in zip(parts, cuts, cuts[1:])]
        if any([j.wait() for j in jobs]):
            raise SystemExit("a part was not drawn")
        film.join(parts, out)
        print(out)


if __name__ == "__main__":
    main()
