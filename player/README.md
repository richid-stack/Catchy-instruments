# Catchy Player (browser)

A standalone player that runs in Chrome or Edge, with no DAW and nothing to install. It does two things:

- **Play:** pick an instrument set and a sound, then play it with a connected MIDI keyboard (Web MIDI), the computer keyboard
  or the on-screen keys. Velocity (the dots meter, "Dynamics"), octave, transpose, sustain pedal (CC64) and all-notes-off are handled.
  **Sound controls:** every instrument shows a set of knobs for its kind (fx.js): drums, bass, keys, Rhodes, guitar, strings, winds,
  mallets and vocals each have their own, with some shared. Attack, release, decay and tune go into the sampler voices (they reach the
  notes you play after turning them), and tone, cutoff, drive, tremolo, vibrato, chorus, delay (time and repeats), reverb (size)
  and stereo width are a small effects rack after every sound (all off, and transparent, at the default). A knob's position is kept
  for each sound; double-click a knob or press Reset to put it back.
  **Vocals:** the Vocals sounds put one sung vocal on each key (the pack's lyric, key and tempo shown as its name on the keys and in the
  last-note box; keys that carry a vocal have a pink dot). A vocal plays to its end whatever the key does, and a new hook or phrase cuts
  the one before. They are not re-pitched. Built by `instrument-builder/make_vocals.py` (docs/LIBRARIES.md, Vocals).
- **Songs:** play the library songs as the finished master, or as stems. The parts are coloured lanes (a painted square, the part's
  name, its waveform filling as it plays, mute, solo, level, and a click on the waveform jumps there), with a section
  timeline, a loop for the section you click, and a chord chart that follows the song. "Play it" mutes one part and loads its
  sound on your keyboard, so you can play it over the band.

Three screens: **Browser** (the instruments as picture cards with the name underneath, Genre and Sound type chips, a search bar, cards or
list, and the sounds of the chosen card in a list on the right with a star each), **Play** and **Songs**. The look is a calm dark library
in the manner of the big sampler browsers, with our pink as the only colour: a painted picture (art.js draws one for every instrument, set,
song and part from its name, in the colours of its genre, so not everything is a photo) with the photo of the instrument in a corner of it,
a live waveform over the picture, a dots meter for dynamics, big pink-ring knobs, and bundled fonts (`fonts/`, SIL OFL 1.1). Icons (`icons.js`, a 24 px grid, one thin stroke) are for functions only
(search, star, view, volume, info, play ...); an instrument is shown by its picture, never by a symbol. The pictures are from Wikimedia Commons (CC0, public domain or CC BY),
chosen by `scripts/fetch_photos.py` on GitHub Actions; their credits are in `photos/credits.json`, `photos/CREDITS.md` and the app's Credits
window, which also lists the sample packs behind the sounds. Change the app icon in `../desktop/build/make_icon.py` (and the logo in `index.html`).

The native JUCE standalone and the VST3 are still the plan (docs/ROADMAP.md, section 7). This browser player is the quick route
to hearing the instruments and songs on any computer, and its engine is checked against the Python reference engine.

## Using it

Unzip the zips from `package.py` into one folder, then either

- open `index.html` in Chrome or Edge, click **Open pack folder...** and pick that folder (nothing is uploaded), or
- run `python3 serve.py` (Windows: `start-windows.bat`; Mac/Linux: `start-mac-linux.command`) and the page opens by itself.

`START-HERE.txt` in the package says the same in plain words.

## Making packs

```
# a song: the stems and the mastered mix as Ogg Vorbis, with the song sheet and MIDI
python3 -I player/build_pack.py song --song-dir generated-instruments/afrobeat/songs/highlife-sunrise \
    --stems-dir <folder of stem WAVs> --master <mastered WAV> --mix-lufs <LUFS of the unmastered mix> \
    --id highlife-sunrise --out <pack folder>

# an instrument set: chosen patches of a built instrument, samples trimmed and encoded, reverbs rendered as impulse responses
python3 -I player/build_pack.py instrument --instrument generated-instruments/rnb/all-in-one/instrument.private.json \
    --datasets datasets --patches rhodes.dream,mallets.vibes --id rnb-soft --name "R&B soft sounds" --genre "R&B" --out <pack folder>

# zips of at most 30 MiB each, ready to send
python3 -I player/package.py --pack <pack folder> --out <folder for the zips>

# the whole library: one instrument per genre with every sound of that genre (afrobeat, amapiano, rnb, trap, drill)
python3 -I player/build_library.py --datasets datasets --out <pack folder> [--genres rnb,trap]
python3 -I player/zip_sounds.py --pack <pack folder> --out <folder for the zips> --name rnb --only instruments/rnb    # zips under 90 MiB
```

A pack folder holds `songs/<id>/{song.json, master.ogg, stems/*.ogg, band.mid}` and
`instruments/<id>/{instrument.json, samples/*.ogg, ir/*.ogg}` (format `catchy-player-pack/1`).

**Keep packs made from `research-private` samples out of git.** Write them outside the repository (or into an ignored folder)
and hand them over as zips.

## How the engine works

`engine/worklet.js` is the Python engine's voice and effect code, ported to an AudioWorklet: zones and round robins, velocity
layers, loops, attack/release/decay, choke groups, mono cut, tone filters, and the effects (EQ, saturation, compressor, chorus,
delay, width, tremolo, tape). Reverbs run as a ConvolverNode on impulse responses that the Python engine renders when the
pack is built, so the two engines use the same reverb. Stack patches (bass finger + sub, horn sections) play the same notes
through several patches into one bus.

`tests/test_player.py` renders phrases through both engines, in headless Chromium, and compares them: plain voices agree
to 2e-4 of full scale, effects to a few thousandths, and a real Afrobeat pack agrees within 0.3 dB overall level and about
0.4 dB per octave band. It also drives the screens (keys, MIDI, patch switching, songs, mixer, "Play it", loop) in both
modes, and checks that `engine/worklet-src.js` (generated by `make_worklet_src.py`) matches `worklet.js`.

Run `python3 -I tests/test_player.py`.

## Known limits

- No limiter effect and no glide yet (a patch that uses them plays without, and its note says so).
- The compressor is causal, so it differs a little from the reference engine on fast peaks.
- Samples are trimmed to 8 s (looped zones to their loop end), so very long held notes end earlier than in the Python engine.
- Everything is decoded into memory: the biggest sets use a few hundred MB. Fine on a desktop, tight on a phone.
- Tested in Chromium only; there is no audio device or MIDI hardware here, so the real-time sound and a real keyboard
  have not been tried on a machine with speakers. Firefox has no Web MIDI; Safari has not been tried.
