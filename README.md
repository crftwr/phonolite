# Phonolite

A tracker-style DAW for the two screens of the Retroid Pocket Duo, built with [PuiKit](https://github.com/crftwr/puikit).
On a computer (macOS), two windows stand in for the two screens: a 16:9 display on top and a 4:3 editor below.

**[Product page and demo](https://crftwr.github.io/phonolite/)** ([日本語](https://crftwr.github.io/phonolite/index.ja.html)) · **[Download the APK](https://github.com/crftwr/phonolite/releases/latest)** (Android 10 or later) · **[Join the Google Play test](https://crftwr.github.io/phonolite/test.html)**

## Getting started (macOS)

```sh
cd phonolite
make venv        # create .venv on the latest python3, install PuiKit and phonolite, build the engine
make run         # start with the demo song (SONG=file.json loads a song, ARGS="--period 64" passes options)
```

| Target | What it does |
|---|---|
| `make venv` / `make clean-venv` | Create / remove .venv (prefers a free-threaded Python if there is one; `FREE_THREADED=0` picks the regular build) |
| `make install-puikit` | Reinstall PuiKit (editable if `PUIKIT_DIR` is set, otherwise from PyPI) |
| `make engine` | Build the engine (`engine/libphono.dylib`), only when its source is newer |
| `make run` / `make run-null` | Run / run on a silent real-time clock |
| `make test` | Engine timing tests, and UI tests on the memory backend |
| `make wav` | Render the demo song offline to `demo.wav` |
| `make clean` | Remove build output and caches (keeps .venv) |

To use a local PuiKit checkout as an editable install, put `PUIKIT_DIR = ../puikit` in `Makefile.local` (gitignored) before running `make venv`. XeFM works the same way.

App options: `--fps 120` (frame pump rate), `--period 128 --periods 2` (audio buffer),
`--font-size 15`, `--null-audio`

## Getting started (Android)

```sh
bash android_app/install_toolchain.sh   # once: JDK, SDK, NDK, emulator, build Python (shared with XeFM)
bash android_app/make_avd.sh            # once: the two-screen emulator "phonolite-duo"
make android                            # build the APK
make android-emulator                   # boot the emulator
make android-run                        # install and start; SONG=01_night_drive.json opens a sample song
```

The song is saved whenever the app goes out of sight, and opened again on the next start. See [android_app/README.md](android_app/README.md).

## Sample songs

There are twenty-five songs in `songs/`. Each one loops back to the start when it ends.

| File | Song | Tempo | Length | Style |
|---|---|---|---|---|
| `01_night_drive.json` | Night Drive | 100 | 3:12 | Synthwave. A sung hook over pumping chords, arpeggios |
| `02_pixel_quest.json` | Pixel Quest | 150 | 2:08 | Chiptune. Pulse-wave melody that borrows chords from outside its key |
| `03_warehouse.json` | Warehouse | 130 | 2:42 | Techno. A 303-style acid line opened up with CUT, a voice in pieces |
| `04_amen_rush.json` | Amen Rush | 172 | 1:51 | Drum and bass. Ghost snares, a Reese bass and a chopped voice |
| `05_tidepool.json` | Tidepool | 84 | 3:37 | Downtempo. A rhythm swung with DLY, warm keys and a soft voice |
| `06_neon_avenue.json` | Neon Avenue | 118 | 2:42 | House. FM bass, piano stabs in three voices, a sung lead |
| `07_riot_grid.json` | Riot Grid | 140 | 2:24 | Breakbeat and rave. Acid line, siren, a tom in fives |
| `08_crimson_wind.json` | Crimson Wind | 166 | 1:49 | FM rock. Galloping bass, power chords, a lead in harmony |
| `09_sky_citadel.json` | Sky Citadel | 124 | 2:27 | Orchestral. Brass theme, strings, harpsichord, timpani |
| `10_bamboo_shade.json` | Bamboo Shade | 106 | 2:24 | Funk on a Japanese scale. Slap bass, koto, shakuhachi |
| `11_palm_shadow.json` | Palm Shadow | 114 | 2:48 | Synth funk. A clipped lead, and a voice for the chorus |
| `12_convertible_sky.json` | Convertible Sky | 134 | 2:16 | Driving synth pop. Sequenced bass, synth brass, a sax-like lead |
| `13_night_stakeout.json` | Night Stakeout | 98 | 2:17 | Slow suspense. A filtered sequence, a hummed tune, gated snare |
| `14_azure_circuit.json` | Azure Circuit | 156 | 1:50 | Fast, bright funk rock. Popping bass, a brassy lead in thirds |
| `15_palm_coast_run.json` | Palm Coast Run | 146 | 2:24 | Latin fusion for a long drive. FM keys, brass, congas, nylon guitar |
| `16_midnight_current.json` | Midnight Current | 128 | 2:22 | Dance rock. Octave bass, cut guitar, a sung lead with voices |
| `17_lantern_river.json` | Lantern River | 120 | 2:08 | A folk song scale over a club beat. Taiko, shamisen, flute, voices |
| `18_deep_tank.json` | Deep Tank | 125 | 2:33 | Minimal techno built a layer at a time, with a slow choir |
| `19_television_gold.json` | Television Gold | 132 | 2:25 | Disco from an old song show. Strings, cut guitar, syndrums |
| `20_first_train_home.json` | First Train Home | 96 | 2:30 | A quiet piano song that ends on the dance floor |
| `21_rubber_parade.json` | Rubber Parade | 134 | 2:23 | Acid techno on one note. Congas, a honk, the filter always moving |
| `22_vending_machine.json` | Vending Machine | 126 | 2:17 | Electro. Broken beat, coins, a robot's vowels made with CUT |
| `23_steam_festival.json` | Steam Festival | 138 | 2:12 | Festival drums and techno. Taiko and gong between dry and drenched |
| `24_paper_robot.json` | Paper Robot | 118 | 2:34 | Big breakbeat. The whole kit goes under water and comes up again |
| `25_last_train_siren.json` | Last Train Siren | 146 | 2:11 | Hard techno. Rumbling bass, bleeps in threes, a reverb tunnel |

All of them are original tunes. In 21 to 25 the rhythm leads, and the sections differ in how far the filter, the reverb and the echo of each track are turned up (CUT, RVB and ECH).

```sh
make run SONG=songs/01_night_drive.json
# or, without make
.venv/bin/python -m phonolite songs/01_night_drive.json
```

A song file opens on the SONG screen, so pressing Space (START on the Duo) plays it from the top. Move the cursor to another row to play from there.
⌘S saves over the same file. To get the original songs back, regenerate them with `.venv/bin/python songs/make_songs.py`, the script they all come from.

## Controls

Everything can be done by touching the bottom screen. The gamepad and the keyboard have shortcuts, and each button on the screen shows its own.

### The bottom screen

A song is built in levels, and the bar at the top shows the way through them:

```
MENU | SONG 02 › CHAIN 05 › PHRASE 08 › INST 05 | LIVE › | ▶ PLAY
```

| Level | What it is |
|---|---|
| SONG | One column a track; the rows play from top to bottom. Each cell is a chain |
| CHAIN | Phrases, played one after the other |
| PHRASE | 16 steps, one bar: notes, velocities, instruments, effects |
| INST | An instrument, the sound a step is played with |

- **Going in:** touch a value to select it, touch it again to go inside. Touching a name in the bar goes there directly: the numbers in it say where the cursor leads. An empty cell touched again opens the pad that fills it.
- **Going back:** touch a name further left, or press B.
- **The bar at the bottom** has what is done most on the screen: open or add, NEW, CLEAR, − and + (held, they repeat), UNDO. **MORE** has the rest: copy, cut, paste, clone, big steps, tracks, mute, solo, tempo, octave, REC, FOLLOW and so on.
- **PICK / DRAW** turns SONG, CHAIN and PHRASE into a touch pad for what the cursor is on, and **LIST** back.
- **MENU** has SONGS, SAVE, HELP (the levels and all shortcuts), the visualizer, the names, LATENCY, EXPORT WAV and the privacy policy.
- **Names:** MENU names the song, the track and the instrument the cursor is on; NAME on INST and RENAME on SONGS do the same there. Letters are typed on the screen, by touch or with the D-pad and A, or on a real keyboard. Naming a song renames its file; a sample has to be opened first.
- **EXPORT WAV** writes the song as it plays from its first row, once through, with the echo and reverb ringing out: 48 kHz, 16 bits, stereo. Mutes and faders count; the performance effects do not. On Android you choose where it goes; on a computer it goes to `~/Music/Phonolite`. You can go on playing and editing meanwhile.
- SONG and SONGS scroll with the finger.

| PICK / DRAW on | The pad |
|---|---|
| PHRASE: note | A piano roll of the 16 steps: draw notes, touch one to rub it out; the lowest row is OFF |
| PHRASE: velocity | Bars to draw across the steps that have a note |
| PHRASE: instrument | Pick a step above, its instrument below |
| PHRASE: FX1, FX2 | Pick an effect (or ERASE) above, draw its values below |
| CHAIN: phrase, transpose | Pick a step and its phrase; bars for the transposes |
| SONG | Pick a track and its chain, for the cursor's row |

INST is always a pad: large sliders, and the instrument sounds when the finger lifts (unless a song plays). One touch, however long the stroke, is one step to undo.

### Playing live

**LIVE** in the top bar changes to four screens for performing, and **EDIT** goes back.

| Screen | What it does |
|---|---|
| KEYS | Two octaves of keys. Choose the track above; its instrument comes with it. Lower on a key is louder, and a note lasts as long as the finger is down. While the song plays, the keys the track plays light up green, and numbers mark the notes of the other tracks. The line above the keys is the track's bar |
| DRUMS | Pads to tap, one for each drum the song uses (a new song gets a kick, a snare and hats). Lower on a pad is louder. Along its bottom each pad shows what it plays in the bar |
| FX | Five effects on an XY pad: REPEAT, FILTER, CRUSH, GATE and ECHO. They sound while the finger is down; with HOLD they stay, and several can be on together. On the right, choose which tracks go through them; each shows its level and its bar. Behind the pad is the sound as it comes out |
| MIX | Volume, mute and solo for each track |

- REPEAT, GATE and ECHO keep to the tempo. REPEAT starts on a step.
- **Making a rhythm:** on DRUMS, touch REC. The song's row starts going round, and what you tap is kept, each round adding to the last. UNDO takes the last hit back, CLEAR empties the drum touched last, and with REC off the song goes on. While REC is on a CLICK keeps the beat, as long as a track is free to play it.
- ROLL repeats a pad for as long as it is held, in time: 1/8, 1/16 or 1/32.
- STEPS (or L2) shows the hits as a 16-step grid, to correct by hand: touch a cell high for a loud hit, low for a soft one; slide to paint; touch a hit to take it out.
- With REC on, KEYS and DRUMS write what is played into the song at the place that is heard, moved to the nearest step.
- A chain or phrase that another track also uses (the empty one, in many songs) is copied before it is written to, so the other track stays as it is.
- LOOP ROW keeps the song on its row until it is switched off. TAP sets the tempo from three taps or more.
- Faders, mutes and effects are not saved with the song.
- The newest finger counts, so two thumbs can play in turn, but not at once.

### Shortcuts

| Duo (gamepad) | Mac keyboard | Action |
|---|---|---|
| D-pad | Arrows | Move the cursor |
| R1 + D-pad | ⌥ + arrows | Change the value (up/down ±1, left/right ±12/±16) |
| L1 + left/right | ⇧ + left/right | The screen before / after in the top bar |
| L1 + up/down | ⇧ + up/down | Switch tracks; on INST, switch instruments |
| L1 / R1 alone | — | Switch tracks |
| L2 alone | , | LIST ⇄ PICK / DRAW |
| R2 alone | . | EDIT ⇄ LIVE |
| — | 1 to 8 | SONG, CHAIN, PHRASE, INST, KEYS, DRUMS, FX, MIX |
| A | Enter | Enter a value or audition it; on a filled cell, go one level down |
| B | Esc | Back: INST → PHRASE → CHAIN → SONG, or out of a menu, SONGS or LATENCY |
| R1 + B | Backspace | Clear |
| Y | Z | OFF in a phrase; in SONG/CHAIN, create a new item with a free number |
| X | X | Mute the track |
| START | Space | Play/stop (PHRASE and INST loop the current phrase) |
| SELECT | Tab | MENU (in MENU and MORE: D-pad, A, and B to close) |
| — | a w s e d f t g y h u j k | Piano keys |
| L1 + SELECT | ⇧ + Tab, or ⌘B | Sound visualizer behind the top screen: TUNNEL, COLONY, INK, MANDALA, PLATES, off (`ARGS="--visual tunnel"` starts with one) |

**Which button is A:** the Duo's own settings can swap A with B and X with Y, whatever is printed on them. So the first press of one of the four asks for three buttons: the bottom one, the one marked A, and the one that should mean OK. In these tables A stands for OK, B for back, X for the left and Y for the top button; the screen shows what is printed on yours. MENU > BUTTONS asks again.

On CHAIN and PHRASE, switching tracks goes to the same place in the song on the next track that has something there.

Held, L2 and R2 give the buttons a second set of functions; the bottom bar shows them meanwhile.

| L2 held: editing | Mac keyboard | Action |
|---|---|---|
| A / B / Y | ⌘C / ⌘X / ⌘V | Copy / cut / paste: a SONG cell, a whole step of a chain or phrase, or an instrument (no cut) |
| X | ⌘D | Clone the chain, phrase or instrument to a free number and use the copy here |
| left / right | ⌘ + left / right, or ⌘Z / ⇧⌘Z | Undo / redo |
| up / down | ⌘ + up / down | Jump 4 rows (16 in SONG) |
| SELECT | ⌘S | Save (`song.phonolite.json` if no file was opened) |
| START | ⌘O | SONGS screen: choose a song |

| R2 held: playing | Mac keyboard | Action |
|---|---|---|
| A / B | R / V | REC / FOLLOW |
| X / Y | ⇧X / ⌘U | Solo the track (again: all tracks) / unmute all |
| up / down | ] / [ | Tempo ±1 |
| left / right | - / = | Octave of the piano keys |
| START | ⇧Space | Play the song from the SONG cursor's row, on any screen |

| On | The buttons |
|---|---|
| SONGS | A opens the song, Y starts a new one, X saves the open song as a numbered copy and goes on in it, B goes back |
| A name | D-pad and A: a letter; X: delete; Y: space; L1 / R1: the caret; L2: Shift (twice: it stays on); START: OK; B: cancel |
| KEYS | D-pad: track and octave; R1 + D-pad: instrument; A: the last note again |
| DRUMS | A, B, X, Y, left, right (a s d f g h on a keyboard): the pads; up/down: ROLL |
| DRUMS, STEPS | D-pad: drum and step; A: hit on/off; B: clear; R1 + D-pad: velocity; Y: play the drum |
| FX | D-pad left/right: effect; A: on/off; B: all off; Y: HOLD; R1 + D-pad: move the point |
| MIX | D-pad: track and volume; A or X: mute; Y: solo; B: volume back to 80 |

Edits to the open song are saved before another is opened. SONGS lists the folder of the song that was opened, or `songs/`.

On the INST screen, REVERB is how much of the instrument goes to the room all tracks share, and DETUNE adds a second oscillator a little off the first (pulse, saw and FM), which thickens leads and pads. VIBRATO comes in once a note is held. Songs from before they existed have all three at 0.

Besides PULSE, SAW, FM and the drums there are two richer sounds. SUPER is seven saws side by side: DETUNE spreads them, WIDTH is how loud the outer six are, FENV opens the filter at each note. VOX is a voice: its CUTOFF is the vowel, from dark to bright (U, O, A, E, I), so CUT makes it say something else; MOVE lets each note open up ("wa"), BREATH adds air.

The top screen's TRACKS window shows what each track plays as it is heard: its note and the effects at work. RET, KIL and DLY show for their step, ARP, CHD and SLD for as long as the note, CUT, RVB and ECH until the next of their kind (they do act on all notes until then).

A step has room for two of nine effects: ARP (arpeggio), CHD (chord: two more notes, that many semitones up, e.g. 37 for a minor triad), RET (retrigger), CUT (cutoff; on a VOX, the vowel), DLY (delay), KIL (kill), SLD (slide), RVB (how much of the track goes to the reverb, in place of the instrument's REVERB) and ECH (how much goes to the song's echo, a dotted eighth).

CUT, RVB and ECH are levels: they stay where they are put, for the track's next phrases too, until the next one or until play starts again. To ride one through a part, write it on several steps; to end it, write the old level (ECH 00).

## Architecture: built for sync and responsiveness

```
 UI thread (Python / PuiKit)                  Audio thread (C / miniaudio)
 ───────────────────────────                  ────────────────────────────
 edits ─── 64-bit atomic stores ─────────▶   song tables (song / chain / phrase / inst)
 play, audition ─── lock-free SPSC queue ─▶  drained at the start of each callback
                                              (at_frame runs a command on that exact sample)
                                             sequencer (inside the callback, sample-accurate)
                                             eight synth types → faders → live effects → DAC
 AVSync ◀── step events (stamped with their start frame)
        ◀── clock (seqlock; frame ↔ time mapping smoothed by a DLL)
        ◀── audition records (input time, frame sounded)
        ◀── scope and levels
```

**Audio/video sync**
- The audio clock is the master. Audio timing does not drift even if Python stalls on GC or the GIL.
- The UI does not guess the play position. The engine reports "this step started on frame N".
- On every video frame, the UI works out which audio frame will be coming out of the speaker when the picture reaches the screen (now + display latency + offset), and shows only the steps up to that point. The scope shows the waveform at that same frame.
- Display latency is an estimate, and so is output latency except on Android, where AAudio reports it. Any remaining difference is adjusted on the LATENCY screen, by matching a flash to a click.

**Input responsiveness**
- Input is timestamped from the engine's clock (`phono_now_ns`) at the very start of the handler, and the note is sent before anything is drawn.
- **ASAP**: plays on the next audio callback. Latency is short, but jitters by up to one period.
- **FIXED**: books the note on the frame that will be heard N ms after the input. Slightly slower, but the latency is the same every time.
- Recording quantizes by when the key was pressed, not when the event was processed.

**Measured on a cloud machine** (null device, 128×2 frames, 48 kHz)

| | Input → sound | Range |
|---|---|---|
| ASAP | 7.0 ms on average | 1.4–12.9 ms |
| FIXED 25 ms | 25.0 ms | 24.9–25.1 ms (zero error from the booked frame) |

Steps land less than one frame (within 20 µs) from their ideal time, and booked notes land exactly on their frame.
On a Mac, the LATENCY screen shows the figures for the actual device.

## What PuiKit needs for the Duo port

1. **A display-synced frame API**: with no animation running, `request_animation_ticks` drops to 10 Hz, and even at full speed it is limited to NSTimer's 60 Hz. For now the app runs its own pump on `call_later`. Frames should be driven at 120 Hz by CVDisplayLink/CADisplayLink (Mac) and Choreographer (Android), and carry their **expected presentation time**, which would make the display latency estimate unnecessary.
2. **Event timestamps**: from NSEvent.timestamp and KeyEvent.getEventTime. The app currently uses the time the handler was entered, so any delay before that is missing from the measurements.
3. **Key-up events and analog axes**: L2/R2 travel and stick values are not available, so a button's note cannot last as long as it is held, and pressure cannot move a fader. The touch pads stand in for now.
4. **Gamepads in the macOS backend**: through GameController.framework, to try controls close to the real device on a Mac.
5. **Android**: measure the cost of the JSON bridge on the device when drawing two screens at 120 Hz (the emulator draws the top screen at 52-55 of its 60 Hz), and move the Kotlin renderer, now in both XeFM and `android_app/`, into PuiKit.
6. **Android audio**: output latency is measured with AAudio's `getTimestamp`. Still to do: check it on the device, and pin the audio thread to a performance core.

## Files

- `engine/phono_engine.{c,h}`: the engine (synth, sequencer, queues, clock)
- `engine/miniaudio.h`: bundled (public domain or MIT-0)
- `phonolite/engine.py`: the ctypes bridge
- `phonolite/model.py`: song data (saved as JSON) and the demo song
- `phonolite/library.py`: the song files the SONGS screen lists
- `phonolite/sync.py`: sync and latency calculations
- `phonolite/ui.py`: the widgets for the two screens
- `phonolite/export.py`: the song as a WAV file, rendered by an engine of its own on another thread
- `phonolite/shell.py`: the bars around the bottom screen, MORE, MENU and HELP; the shortcuts shown
- `phonolite/buttons.py`: which face button is OK, and what is printed on them
- `phonolite/pads.py`: the touch pads of the edit screens
- `phonolite/live.py`: KEYS, DRUMS, FX and MIX, and what is set on them
- `phonolite/now.py`: what each track plays, as heard
- `phonolite/app.py`: input mapping, frame pump, startup
- `android_app/`: the Android app (Kotlin shell, build scripts)
- `docs/`: the product page (GitHub Pages)
- `songs/make_songs.py`: generates the sample songs
- `tests/`: engine and UI tests

## License

[MIT](LICENSE)
