# Libraries: named sets with finished songs and stems

A **library** is a named set that ships together: the instruments for one genre, finished demo songs with their stems and MIDI,
and a phrase set for the generator. The Browser screen of the UI lists libraries above instruments. Names below are suggestions
for the owner to pick from, change or throw out. Check any name against existing products before it is used for a release.

## Suggested names

| Genre | Plain names | Twi-inspired names (owner to check spelling and meaning) |
|---|---|---|
| R&B | Velvet Hours, Slow Static | Adwo (calm, peace) |
| Afrobeat | Golden Hour Accra, Highlife Sunrise | Anigye (joy) |
| Amapiano | Log Drum Sundays, Sunday Keys | Akwaaba (welcome) |
| Trap | Dark Silk, Night Shift | Sika (gold) |
| Drill | Cold Front, Grey Pavement | (none suggested) |

The plugin line stays **Catchy Instruments**. A library name sits under it, for example "Catchy Instruments: Velvet Hours".

## What a library contains

- **Instruments:** one per instrument type plus the all-in-one, as built in `generated-instruments/<genre>/`.
- **Songs:** at least three per library, each 1:00 to 1:45, with a full mix and stems.
- **Stems:** one 24-bit WAV per part (drums, 808 or bass, keys, guitar, strings and so on), all the same length and starting
  at zero so they line up in any DAW, plus a master of the full mix.
- **MIDI:** one file per part and a multi-channel `band.mid`, so the song drops into FL Studio's Channel Rack or Piano roll.
- **Song sheet:** tempo, key, chord chart, section map in bars, and which patch plays each part.
- **Phrases:** the song parts cut into tagged, transposable phrases for the generator (see the roadmap, section 5).

Songs that use private-tier samples are for the owner's own use until the licences are cleared. Only songs built from the clean
tier, with credits shown, can ship.

## What a proper song looks like

The first full song, `generated-instruments/rnb/songs/velvet-hours/` (built by `instrument-builder/song_rnb.py`), follows this plan at
68 bpm: intro 4, verse A 8, hook 8, verse B 4, breakdown 4, hook 2 8, outro 4 (2:21). The older demos are 8 to 16 bars (28 to 48 seconds).
The first Afrobeat song, `generated-instruments/afrobeat/songs/golden-hour-accra/` (`instrument-builder/song_afrobeat.py`), is 56 bars at 104 bpm
with real drum grooves. The second, `generated-instruments/afrobeat/songs/highlife-sunrise/` (`instrument-builder/song_afrobeat_sunrise.py`),
is 52 bars in E minor with nine parts and a clash check, written after the first one was called "too many things off". A library song
is a full arrangement:

| Section | Bars | What happens |
|---|---|---|
| Intro | 4 | Keys or guitar alone, a filtered drum loop fades in |
| Verse A | 8 | Drums and bass enter, chords sit back, a short answer phrase in the gaps |
| Hook | 8 | Everything in, the main melody, strings or pad open up |
| Verse B | 8 | Same bed with a variation: new drum pattern, a counter-line |
| Breakdown | 4 | Drums drop out, chords and one lead, a riser into the last hook |
| Hook 2 | 8 | The hook with an added layer and a drum fill into it |
| Outro | 4 | Parts leave one by one, the keys ring out |

At 96 to 108 bpm that is about 1:45. The craft that makes it sound like a record and not a loop:

- **Melody:** a two-bar motif that repeats with a small change each time (the same rhythm with a new last note, or answered a
  step higher), long notes on chord tones at the ends of phrases, and space between phrases.
- **Harmony:** progressions with voice leading, where each chord moves the fewest steps from the one before, and a turnaround
  into the hook.
- **Bass and drums locked:** the bass plays on the kick pattern and rests where the snare lands; fills mark every section end.
- **Dynamics:** velocity shapes inside phrases, section levels that rise into the hook, and drop-outs for contrast.
- **Mix:** each stem balanced to a target loudness, the full mix mastered to about −14 LUFS with a −1 dB true-peak ceiling, and
  checked in mono.

I can check the numbers (levels, balance, mono, length, notes inside each instrument's range) but I cannot hear the result. The
owner's ears decide whether a song is good, so each song goes out as a draft and the notes that come back drive the next version.
Reference songs the owner likes help me aim; they guide the feel and tempo, and nothing is copied from them.

## Vocals

Three routes, in order of effort:

1. **Vocal chops as an instrument:** playable one-shots and phrases cut from vocal packs, built with the same pipeline as every
   other instrument (the `91vocals-jaded-vinyl-rnb-soul` pack is in the private tier).
2. **Sung or spoken parts recorded by the owner**, placed in the songs as their own stem.
3. **A trained voice model** from the owner's own recordings: a separate project with its own data, consent and quality work.
