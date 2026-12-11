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

1. **Vocals from the packs as an instrument: started.** Each genre's all-in-one has a **Vocals** group: one real sung vocal on each
   key, named by its lyric, key and tempo ("Take you back · Em · 70 BPM"), sorted by key so the ones that fit a song sit together.
   A vocal plays to its end when the key goes down, and a new hook or phrase cuts the one before. They are not re-pitched: the key
   only picks the vocal. The player shows the names on the keys and gives vocals their own controls (envelope, tone, chorus and
   tremolo, delay and reverb).
   `python3 -I instrument-builder/make_vocals.py --genre <genre>` writes the spec from the vocal files in the packs (`--list` only
   prints the names), and `instrument-builder/build.py` builds it like any other instrument. What is in it now:
   - **R&B:** hooks, wet hooks, phrases, wet phrases, adlibs, one-shots, chops and stacks (the Jaded and Pure Water packs).
   - **Afrobeat:** the Afroplug vocal loops, the Bamba vocal instruments (dry and wet) and the Amaterasu choir one-shots.
   - **Amapiano:** the Afroplug loops and the Oriah Dlala chops and chants.
   - **Trap:** the Stargate pack's vocal one-shots (public-domain pack).
   - **Drill:** the Verified Bounce vocal one-shots.

   **Licence:** apart from Trap, these are sung vocals from commercial packs in the private tier. They are for private use and
   builds only; the pack licences must be cleared before any of it is sold or released. The safe routes for a product are 2 and 3.

   **Vocal chops: R&B, started.** Modern R&B does not put a singer on top of the beat; it cuts the voice into syllables and uses
   them as texture in the gaps. The R&B all-in-one has a **Vocal chops** group for that: `instrument-builder/make_chops.py` cuts the
   six dry 75 BPM, A# minor takes of the Jaded pack (the hook "Don't go" and five phrases and adlibs) at the dips between syllables
   and at the changes of note, keeps the best 8 pitched pieces and a breath of each, and makes every chop five ways: **dry**, **low**
   (an octave down, darkened), **high** (an octave up), **wet** (a dotted-eighth echo and a long dark room) and **reverse** swells
   2 beats long that end on the beat. That is 46 chops on keys 36 to 81, and chop *n* is on the same key in every patch. The audio is
   written to `datasets/research-private/derived-vocal-chops` (never in git); the spec and `manifest.json` (key, note, length, where
   the first attack lands) are in `generated-instruments/rnb/chops/`.
   Songs built on the chops ("Don't Go", then "Night Drive") were both rejected by the owner and removed: the owner wanted the beat
   carried by a real-sounding guitar, like the reference beat they sent, not by vocal chops. The chops stay in the R&B all-in-one as
   an instrument. The current R&B song is the guitar-led "Low Light" (`instrument-builder/song_rnb_guitar.py`,
   `generated-instruments/rnb/songs/low-light`): 95 bpm, D minor, 64 bars, a one-cell hook over the chords, a played clean guitar taken
   from the Afrobeat all-in-one, drums, 808 and bass from the R&B one. The owner found its guitar and beat poor too (2026-12-11); the
   next try builds the beat from real guitar loops in the owner's packs and mixes it with plugins rendered headless in a DAW host.

   Not done yet: chops for the other genres, sung notes that can be played as a melody (pitched, so a chop can follow any chord),
   and textures made by resampling.
2. **Sung or spoken parts recorded by the owner**, placed in the songs as their own stem.
3. **A trained voice model** from the owner's own recordings: a separate project with its own data, consent and quality work.
