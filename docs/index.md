---
layout: default
tagline: A pocket music studio for dual-screen handhelds
description: "Phonolite is a free, open source music tracker for the Retroid Pocket Duo: write songs by touch or with the buttons, and perform them live, on two screens."
lead: Write a song, shape its sounds and play it live on the Retroid Pocket Duo. The top screen shows the music as you hear it; the bottom one is yours to touch.
download: Download the APK
requires: Free and open source. Android 10 or later
releases: All releases
hero_alt: Phonolite on a Retroid Pocket Duo, a song playing on the top screen and its editor on the bottom one
---

## From an empty song to a performance

<iframe class="film" src="https://www.youtube-nocookie.com/embed/I4d5_1m6PTA" title="Phonolite demo: making a song from scratch" loading="lazy" allow="encrypted-media; picture-in-picture; fullscreen" allowfullscreen referrerpolicy="strict-origin-when-cross-origin"></iframe>

Everything you hear in the film was put in by the touches and button presses you see.

## Write

Phonolite is a tracker: phrases of 16 steps line up into chains, and chains into a song of eight tracks. Type the steps, or draw them.

<div class="shots">
<figure><img src="{{ '/images/song.png' | relative_url }}" alt="The SONG screen: eight columns of chain numbers" loading="lazy" width="1280" height="960"><figcaption><b>Song.</b> One column a track. Touch a number twice to go inside, down to the single step.</figcaption></figure>
<figure><img src="{{ '/images/draw.png' | relative_url }}" alt="Notes drawn on a piano roll" loading="lazy" width="1280" height="960"><figcaption><b>Draw.</b> Notes on a piano roll; velocities and effects as bars, in one stroke.</figcaption></figure>
<figure><img src="{{ '/images/inst.png' | relative_url }}" alt="An instrument's sliders" loading="lazy" width="1280" height="960"><figcaption><b>Sound.</b> Eight kinds of synth: pulse, saw, FM, super saw, a singing voice, kick, snare and hat, with a filter and reverb.</figcaption></figure>
</div>

## Play

<div class="shots">
<figure><img src="{{ '/images/keys.png' | relative_url }}" alt="Two octaves of piano keys" loading="lazy" width="1280" height="960"><figcaption><b>Keys.</b> Two octaves. With REC on, what you play goes into the song, on the beat.</figcaption></figure>
<figure><img src="{{ '/images/drums.png' | relative_url }}" alt="Drum pads" loading="lazy" width="1280" height="960"><figcaption><b>Drums.</b> Tap a rhythm while the row goes round, each round adding to the last.</figcaption></figure>
<figure><img src="{{ '/images/fx.png' | relative_url }}" alt="The XY pad for live effects" loading="lazy" width="1280" height="960"><figcaption><b>Effects.</b> Repeat, filter, crush, gate and echo on an XY pad, for the tracks you choose.</figcaption></figure>
</div>

## Watch

<div class="shots">
<figure><img src="{{ '/images/top.jpg' | relative_url }}" alt="The top screen: song, scope, tracks and levels over a moving picture" loading="lazy" width="1920" height="1080"><figcaption>The top screen shows the song, the notes of each track and the waveform, in time with the sound. Behind them runs one of five pictures that move with the music.</figcaption></figure>
</div>

## Also in it

- **25 songs** to play, take apart and change, from synthwave and chiptune to house, drum and bass and techno.
- **Touch or buttons.** Everything can be done by touch, and the buttons have shortcuts, shown on the screen.
- **WAV export.** Save the whole song as an audio file, and take it anywhere.
- **Undo**, copy and paste, clone, and saving by itself when you leave the app.
- **Steady timing.** The sequencer runs inside the audio engine, so the beat does not wait for the screen.

## Install

1. On the device, open this page and choose [Download the APK]({{ site.repo }}/releases/download/v{{ site.version }}/Phonolite-{{ site.version }}-android.apk).
2. Open the downloaded file. If Android says installing from this source is not allowed, choose **Settings**, turn on **Allow from this source**, and go back.
3. Start Phonolite and press START to play. **MENU > SONGS** has the other songs, and **MENU > HELP** the controls.

Phonolite is made for the Retroid Pocket Duo's two screens. On a device with one screen it puts both on it, and the text gets small. An update is installed over the old version in the same way, and your songs stay.

Phonolite is also in a closed test on Google Play. [Join the test]({{ '/test.html' | relative_url }}) to install it from the Play Store and help it get published there.

It also runs on a Mac, from source, with a window for each screen:

```sh
git clone https://github.com/crftwr/phonolite.git
cd phonolite
make venv
make run
```

The [README]({{ site.repo }}#readme) has all the controls. Problems and ideas are welcome in [Issues]({{ site.repo }}/issues).
