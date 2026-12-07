# AI-Instrument-Architect

Builds playable sampled and synthesized instruments (standalone and VST3) from real instrument recordings, tuned for Afrobeat, R&B, trap, drill and amapiano.

## Dataset tiers

- `datasets/clean/` holds CC0, CC-BY and public-domain sources. Samples from here may ship inside instruments.
- `datasets/research-private/` holds everything else: non-commercial packs, unverified licenses, and anything added by hand. It is used for analysis and training only. Release builds must never bundle samples from this tier.

`datasets/manifest.psv` lists every source with its license. `datasets/PULLED.psv` records the exact commit pulled.

## Setup

Run `scripts/fetch_datasets.sh`. It is safe to re-run and skips datasets already present.

## Adding your own downloads

Put each pack in its own folder under `datasets/research-private/<pack-name>/`, with a `SOURCE.txt` giving the URL it came from and its license if known. After a license is verified, move the pack to `datasets/clean/` and update the manifest.

## Building and playing an instrument

```
python3 -I analysis/inventory.py                      # analyze the packs (once; results are in analysis/inventory)
python3 -I instrument-builder/build.py --spec generated-instruments/afrobeat/piano/spec.json \
        --out generated-instruments/afrobeat/piano    # map the packs into zones, write instrument.json
python3 -I audio-engine/render.py --instrument generated-instruments/afrobeat/piano/instrument.json \
        --patch wurlitzer --midi generated-instruments/afrobeat/piano/demo/afrobeat-comp-108bpm.mid --out demo.wav
python3 -I audio-engine/audition.py --instrument generated-instruments/afrobeat/bass/instrument.json \
        --midi generated-instruments/afrobeat/bass/demo/afrobeat-bass-108bpm.mid --seconds 9 --out bass-audition.wav
python3 -I -m unittest discover -s tests
```

`audition.py` plays one MIDI part through every patch of an instrument in turn and prints where each patch starts.

**Loops into instruments.** Producer packs often have only loops. `sample-mapping/harvest_loops.py` cuts single notes
out of dry loop stems: it finds each attack, keeps a note only when two pitch detectors agree and its energy sits on
one set of harmonics (chords and noise are dropped), tunes it to equal temperament, fades it out where the next note
starts, and writes `<family>_<Note>_v<layer>_rr<n>.wav`. Louder notes become higher velocity layers and repeats become
round robins. The pitched automapper (`mode: "pitched"`, with `fill_velocity: true` for sparse note sets) then maps them
like any recorded instrument. See `generated-instruments/afrobeat/guitar-loops/` for a worked example; the harvested
notes themselves stay in `datasets/research-private` and out of git.

**Effects.** A patch can carry an `fx` list that the engine runs on its output, in order: `eq` (high-pass, low-pass,
peak, shelves, notch), `saturation` (tape-style soft clipping, with `bias` for even harmonics), `compressor` (stereo-linked,
soft knee), `chorus`, `tremolo` (a level wobble; `pan` 1 turns it into a suitcase-Rhodes auto-pan), `tape` (wow, flutter and drift
as pitch deviations in cents, the same in both ears so the mono sum stays clean), ping-pong `delay`, `reverb` (a synthetic room,
deterministic from a seed) and `width`. The loudness
trim of a patch with effects goes into `output_db`, after the chain, so saturation and compression always work at the level
they were designed for. `fx.py` validates the list (a typo is an error, not a silently dry sound) and says how long the
tails ring, and `Engine.render(..., fx=False)` plays a patch dry. See the guitar patches in
`generated-instruments/afrobeat/guitar-loops/spec.json` for chains tuned for a warm, soft, wide and dreamy tone. The Afrobeats
patches (`afro_licks`, `burna_melody`, `afro_mutes`) are brighter and tighter: about 880 notes cut from real Afrobeats guitar
stems (leads, licks, riffs, palm mutes), with a light chorus, a short room and a dotted echo.

**Checking a mix against a real one.** Our ears cannot be in the loop for every build, so the demos are measured against finished
tracks from the user's own packs: per-instrument loudness balance against real drum loops, and a smoothed 1/3-octave spectrum against a
real Afrobeats master (a gentle match EQ, in the scratch mixing tools). That is how the shaker, hats and top end of the Afrobeats demo
were found to be too loud.

**Drum patterns from real loops.** `analysis/drum_patterns.py` reads the hit positions out of drum loops and stems and prints them
as a sixteenth-note grid (loudness digit per step, bars as rows). The five Surge Afrobeats drum stem sets in the user's packs (and the
Afroplug loops) all put the snare/clap on the last sixteenth of beat 1 and around beat 4, not on beats 2 and 4: that is what separates
modern Afrobeats from R&B or pop. `instrument-builder/afrobeats_grooves.py` keeps those grooves (rhythm only, no audio) and
`demo_afrobeats.py` plays them on the Afrobeat kit; `demo/grooves/` has each one as an eight-bar MIDI loop. Trap and drill work the
same way (`trap_grooves.py`, `demo_trapdrill.py`): the SampleHub stems give a half-time snare on beat 3, a sparse syncopated kick and hat rolls
that need triplet steps (`drum_patterns.py --spb 12`). `grooves.py` turns any such groove into MIDI. A groove is a loop of several bars, so a demo
takes whole phrases from it: the trap demo once used only the first four bars of an eight-bar loop whose snare moves, and the backbeat
went missing, so the snare on beat 3 now comes from the steady loop in every bar and a test checks it.

**Trap and drill guitars.** `generated-instruments/trap/guitar` and `drill/guitar` (Clean, Dark Lo-fi, Palm Mute, Dream Wash) are cut from the played
guitar parts in the Trapstar Guitar Beats V2 stems with `harvest_loops.py` (118 clear notes over 25 pitches, plus 8 muted pitches). They are
research-private builds. The echo is a dotted eighth at the genre's tempo (140 bpm trap, 136 bpm drill). The same stems' strings, brass and
flute had too few clear pitches (2, 0 and 4) to play across a keyboard, so they were not used.

**Mastering.** `audio-engine/master.py` takes a finished WAV to a loudness target without clipping:
`python3 -I audio-engine/master.py --in mix.wav --out mix-master.wav --preset warm --lufs -14 --ceiling -1`.
The audio is brought to a fixed working level, a preset chain runs (`clean`, `warm`, `open` or `heavy`: EQ, glue
compressor, saturation, mid/side width with the bass kept in the middle), and the gain to the target goes into a
look-ahead true-peak limiter. `sampler/loudness.py` measures integrated loudness (ITU-R BS.1770 K-weighting with
gating), sample peak and true peak, and the report says what was measured before and after and how hard the limiter
worked; a target that is too loud for the material is flagged instead of being crushed in silence. The limiter, the
compressor and the width control are also effect types, so a patch can use them in its own `fx` list.

**Slides.** With `"mono": true` and `"glide_s"` in a patch's voice, notes that overlap are one voice: the next note
does not retrigger, the pitch slides to it over `glide_s` seconds. That is how a drill or trap 808 slides, and it is
what the Drill 808 patches do (`generated-instruments/drill/808`). `demo_drums.py --style drill` writes a drill groove
and an 808 line with overlapping notes.

**Amapiano.** `generated-instruments/amapiano/` holds a log drum, basses, keys, drums, a guitar and winds. The log drum and the "Played"
basses are cut from Afrobyte stems with the harvester (family `logdrum`, then `bass`), so they are real recordings, tuned
and balanced across the keyboard (`balance.passes` repeats the balancing where the effects make the levels respond
unevenly). The harvested bass notes ring for different lengths, so the "Sub" patches use `sample-mapping/synth_sub.py`:
a round sine with a little harmonic warmth, one recording per key from A0 to C4 in three velocity layers, written to `datasets/clean/synth-amapiano`
(CC0, regenerate with the script) so it holds as long as the key is held. The keys reuse the clean piano and electric
piano packs with amapiano effect chains. The drum kit mixes packs: a kit slot can set its own `pack` and `tier`, and the
builder asks for `--allow-private` when any slot is private and credits each pack with its own tier.
`amapiano/guitar` (Bright Clean, Warm Soul, Pluck Mute) and `amapiano/winds` (Flute, Airy Flute, Sax, Smooth Sax) are cut from the played guitar,
flute and sax lines in the ORIAH Dlala iPiano kits with `harvest_loops.py` (23, 8 and 12 clear pitches), so they are research-private builds. The same
loops' synths, log drums, basses and pads gave too few clear pitches, or mixed timbres, to use. Echoes are a dotted eighth at 112 bpm.
`instrument-builder/demo_amapiano.py` writes an eight-bar groove at 112 bpm, one MIDI file per instrument, with guitar, flute and sax in the second half.

**R&B.** `generated-instruments/rnb/` has drums, an 808, bass, keys, guitar and studio keys. The drum kits mix Pure Water and Jaded Vinyl one-shots
(a mixed kit, a clean Pure Water kit and a dusty Vinyl kit sharing one key map). The 808 patches stretch one sample over
many keys, so the builder can split that zone into one zone per key (`balance.split`) and balance every key's level on its
own; without it a single zone cannot be corrected and the low and high notes come out several dB apart. The bass and keys
use the clean packs with darker, rounder effect chains than amapiano and Afrobeat. `generated-instruments/rnb/guitar`
(Silk Clean, Mellow Soul, Muted Soul) and `rnb/studio` (a played Rhodes, vibraphone and a soft synth lead) are cut from the
played parts in the Tane Voyage stems with `sample-mapping/harvest_loops.py`, so they are research-private
(`instrument.private.json`, built with `--allow-private`). `instrument-builder/demo_rnb.py` writes an eight-bar groove at
68 bpm, including a fingerpicked guitar part and a vibes line.

**Strings (VSCO 2 CE, CC0).** `generated-instruments/shared/strings` is the base set: violin, viola, cello and bass sections (vibrato
sustain, staccato, pizzicato, tremolo) and a harp. Each genre has its own voicing in `<genre>/strings` (warmer and slower for R&B and
Afrobeat, an airy pad for amapiano, dark tremolo and staccato for trap and drill), each with its own pads cloned from the same
sources. The real section samples are 9 to 15 seconds long with a slow swell and level wander, so the automapper has two options for
them: `loop: "long"` cuts a 1.2 to 2.5 second loop with a long equal-power crossfade inside the steady part (`find_long_loop`,
`loop_lengths_s` sets the lengths), and `swell_skip_db` starts each sample where it reaches its steady level, so a key press has an
attack instead of a two-second fade-in. Helper layers (basses, violas, the single-section pizzicato and staccato) are `hidden: true`:
they feed the stacks (String Ensemble, Pizzicato, Staccato, Tremolo) and stay out of the sound list. A patch can set its own
`target_rms_db`; sustained strings and pads sit at -32 instead of the usual -24, because a held chord is far louder than a pluck
at the same note level. Every genre's all-in-one has a Strings part (channel 7, or 9 for amapiano).

**Rhodes (jRhodes3d, private tier).** `<genre>/rhodes` for R&B, Afrobeat and amapiano is a real 1977 Rhodes Mark I Stage 73 (Jeff
Learman's jRhodes3d: 75 zones, five velocity layers, full-length samples), set up for soothing, dreamy playing in six patches:
Dream Rhodes (rounded highs, tape sway, slow chorus, dotted echo, long room), Stage 73 (as sampled), Suitcase (auto-pan on the
eighth notes), Tape Keys (worn and lo-fi), Bell Rhodes (glassy, long echo) and Rhodes Cloud (a slow-swelling pad). Echoes are a dotted
eighth at each genre's demo tempo. The upstream licence now reads CC BY-NC for the samples (the copy in the clone says plain CC BY, the
SFZ header says CC-SA-BY), so the manifest keeps the pack in `research-private`: these build only with `--allow-private`, and a
commercial release needs a licence from the author, who offers one on request. The R&B and Afrobeat all-in-ones use the dream patch
for the chord bed (R&B channel 3 "Rhodes", Afrobeat channel 3 "Keys"); the Greg Sullivan CP80 "Silk Rhodes" stays in R&B Keys.

**Mallets and Bells and Soft Winds (all five genres).** `<genre>/mallets` has six dreamy patches: Dream Vibes (the vibraphone cut from the Tane
Voyage stems, with a motor tremolo and tape sway), Steel Pan (jSteelDrum, CC0: a real steel drum, C4 to B5, five velocity layers), Warm Marimba,
Soft Xylophone, Music Box (the glockenspiel with tape wobble and a long echo) and Pan Cloud (the steel pan as a swelling bell pad). The
marimba, xylophone and glockenspiel are VSCO 2 CE (CC0), so only the vibes make the set private-tier. Those VSCO files are named an octave
below what they sound and the pitch detector cannot read the glockenspiel, so the automapper has an `octave_shift` option (and `vel` is
optional in `name_regex`): marimba and xylophone play at their sounding pitch, and the glockenspiel is played as written, an octave
up from the key like a real one. The spaced-microphone marimba, xylophone and flutes are narrowed with `width` so they keep their body
when summed to mono. `<genre>/softwinds` (VSCO 2 CE, CC0, so distributable with credits) has Breathy Flute, Pure Flute, Warm Clarinet,
Dream Flute and Flute Cloud, using the same long loops and swell skip as the strings. Echoes in both are a dotted eighth at each genre's
tempo, and trap and drill get darker, shorter tops. Both are in every all-in-one as patches to play. The recordings get much louder going up (the flute's low notes sit 20 dB below its high
ones, the cloud 30 dB), so the Soft Winds specs use the builder's per-key `balance` (spread cut to 4 dB or less, checked in the build
report and by a test); a flute line written for a verse is audible where it was unbalanced before.

**Soft Keys (all five genres).** `<genre>/softkeys` is the VSCO 2 CE Upright Nr 1 (CC0, so distributable with credits): three dynamics
(pp, mf, f) with two round robins, mapped with the new `vel_names` option because the file names carry dynamic marks, not numbers.
Four patches: Felt Upright (muted, close), Upright, Dream Piano (tape sway, slow chorus, a dotted-eighth echo, a long hall) and Lo-fi
Upright (a worn, narrow, dark top). The spaced microphones are narrowed with `width` so the piano keeps its body in mono. The VSCO organ
is not built: its files are numbered without a note chart and the pitch detector is unreliable on them.
Soft sounds in the packs that are not built yet: the organ, oboe and bassoon; the erhu; the kalimba, mallet and bell loops in Afrobeats and
Afrobyte packs (one or two loops each, so they would need more material); one-shot choirs and bells in the Amaterasu and Paul Fix kits; and
pads from the wavetable pack.

**Genre voicing of the soft sounds.** The Rhodes, mallets, soft winds and soft keys use the same recordings in every genre, so the genre
has to come from what is done to them. Until this was added the five genres differed only in echo time and small reverb tweaks (the same
patch measured within 5% in brightness, about a second apart in tail). `instrument-builder/genre_voicing.py` now derives every
genre's chains from the R&B reference chain of the same patch by a profile for tone, space, echo, motion and release: Afrobeat is sunny,
bright and dry (a short room, steady tape, fast light chorus); amapiano is airy and jazzy (a bright top, clear lows, a wide medium room,
chorus shimmer); trap is dark, cold and spacious (a long dark reverb, a deep echo, an eerie tape detune, a slow shallow vibraphone motor);
drill is dark, dry and cold (a dull top, a short dark room, little echo); R&B stays dreamy. The echo is still a dotted eighth at the
genre's tempo, the pans still follow it, and the width settings that keep the spaced microphones mono-safe are untouched. Each genre
also has patches only it has: Afrobeat Highlife Marimba, Sunny Pan and Bounce Upright; amapiano Pump Keys (a pulse on every beat,
an approximation of a sidechain), Air Pad and Jazz Rhodes; trap Ice Bells, Cold Keys and Ghost Flute; drill Grave Bells, Dark Piano and Cold Flute.
`python3 -I instrument-builder/genre_voicing.py` rewrites the specs (`--check` tells whether they are stale), then the instruments are
rebuilt and the all-ins recombined. Measured on the same notes: the dream piano's brightness runs from about 1490 Hz (Afrobeat) to 920 Hz
(drill) and its tail from 7 s (R&B) to 3.7 s (drill); the vibraphone's tone differs less (its partials sit low whatever the EQ), so its
genre character comes from the motor, the room and the echo.

**Full songs and stems.** `instrument-builder/song_rnb.py` writes "Velvet Hours" (working title), the first full R&B song:
68 bpm, F minor, 40 bars (2:21, 2:38 with the last chord ringing out) as intro 4, verse A 8, hook 8, verse B 4, breakdown 4, hook 8
and outro 4. The hook has its own chords and a motif that is answered with a change, the breakdown drops the drums for a snare-roll
build, the flute doubles the lead an octave up in the last hook, and the parts leave one by one in the outro. Ten parts play on ten
channels (drums, 808, bass, Rhodes, lead, guitar, vibes, strings, Dream Flute, Dream Piano). It writes one MIDI file per part, `band.mid`
and `song.json` (tempo, key, section map, chords, the patch each part plays) into `generated-instruments/rnb/songs/velvet-hours/`; the R&B
all-in-one's Flute and Piano parts take their level from it. `render.py --parts --stems-dir <dir>` also writes each part as a 24-bit
WAV, all the same length and at the mix's scale, so they add up to the mix sample for sample. The audio is not in git: it uses private-tier
samples (the Tane Voyage harvests and jRhodes3d), so it stays with the owner. `python3 -I audio-engine/master.py --preset warm --lufs -14
--ceiling -1` masters the mix (the first one measured -14.0 LUFS, -1.0 dB true peak, loudness range 8.7 LU, 0.3 dB lost in mono).

`instrument-builder/song_afrobeat.py` writes "Golden Hour Accra" (working title), the first full Afrobeat song: 104 bpm, C major, 56 bars
(2:09, 2:22 with the tail) as intro 4, verse A 8, pre 4, hook 8, verse B 8, hook 8, breakdown 4, hook 8 and outro 4. The drums are
the real Afrobeats grooves read from the Surge stems (DELULU as the spine, PAULA in verse B, EMPTY hats, YGANA congas, DAME's second
snare), the bass plays on that groove's kick, the guitar plays its palm-muted 3+3+2 riff, and the Highlife Marimba plays a figure that sits
between the guitar's notes. The verses are I-V-vi-IV, the hook vi-IV-I-V, with a ii-iii-IV-V climb into each hook. The parts come in
one by one (strings in the pre, the Horn Section in the second hook, the flute and a full-strength hook in the last one) and the
drums drop out for the breakdown. Twelve parts on twelve channels; the Afrobeat all-in-one gained Marimba, Flute, Bounce Upright and
Horns parts for it. Output goes to `generated-instruments/afrobeat/songs/golden-hour-accra/` (per-part MIDI, `band.mid`, `song.json`).
The first render, mastered with the same settings, measured -14.0 LUFS, -1.0 dB true peak, loudness range 9.3 LU and 0.2 dB lost in
mono; the audio uses private-tier samples and stays with the owner.

`instrument-builder/song_afrobeat_sunrise.py` writes "Highlife Sunrise" (working title), a second Afrobeat song written to be different
and cleaner after the owner found the first one had "too many things off": 104 bpm in E minor, 52 bars (2:00, 2:13 with the tail) as
intro 4, verse A 8, hook 8, verse B 8, hook 8, breakdown 4, hook 8 and outro 4. It has nine parts instead of twelve, each with one job.
The verses move one chord every two bars (Em7 Am7 C D), the hook is one repeated rhythm over C D Em7 G C D Bm7 Em7, and the Sunny Pan
carries it (the flute and the Burna Boy guitar double it an octave apart from the second hook). The bass is read off the kick of the groove
under it (DAME in the verses, YGANA in the hooks), so every bass note lands on a kick. The strings only play in the hooks, the
breakdown and the second half of verse B, and the horns only in the last hook. `--check` runs `find_clashes()`, which lists any two
parts sounding a minor second or minor ninth together; the committed song has none. The Afrobeat all-in-one gained a Pan part on
channel 13. Output goes to `generated-instruments/afrobeat/songs/highlife-sunrise/`. The first render, mastered with the same
settings, measured -14.1 LUFS, -1.0 dB true peak and 0.3 dB gained in mono, with the lead 5 to 6 dB under the drums in the verses and
the first hook; the audio stays with the owner.

**Drum kits with velocity layers.** A kit slot can set `layers`: the softest hits of the matching files go to the lowest
velocity layer and the loudest to the highest, each layer with its own round robins and the same level, so velocity changes
the sound as well as the loudness. `generated-instruments/afrobeat/drums` uses it on a kick, snares, toms, agogo bells, congas,
bongos, tumba and claves from the clean Virtuosity Drums pack, with the percussion on its own keys (54 to 71).
`demo_afrobeat.py drums` writes a 108 bpm groove for it.

**All-in-one instruments.** `instrument-builder/combine.py` joins a genre's finished instruments into one
(`generated-instruments/<genre>/all-in-one/`). Every patch is kept, with ids like `drums.kit` and names like "Bass: Soft Finger",
so a player can still pick any sound. The instrument also has `parts`: a patch for each MIDI channel with its own level, so one
multi-channel MIDI file (`demo/band.mid`, drums on channel 10) plays the whole band (`render.py --parts`, or
`Engine.render_parts`). Part levels start from a balance measured on a short demo part per instrument and stay editable. Afrobeat,
amapiano, R&B, trap and drill have one so far; an all-in-one is private (`instrument.private.json`) as soon as one of its packs is.

An instrument is a set of patches. Each patch is one sample pack program mapped into zones (key range,
velocity range, root pitch, loop). Zones start from the pack's own SFZ mapping. The analysis then
sets root pitch from the detected pitch when it is within 50 cents of the declared one (this puts
naturally tuned recordings in equal temperament), trims leading silence, loops sustained samples
that end while still audible, and records each velocity layer's level. The builder matches patch
loudness by rendering test notes. Loudness follows a per-patch velocity curve whatever level the
layers were recorded at.

Spec options worth knowing (see `generated-instruments/afrobeat/bass/spec.json`):
`pitch_convention` ("sounding" moves a pack written an octave off, such as bass guitar, so each key plays
the pitch it is named after), `cc` (controller values to play an SFZ with, e.g. to pick acoustic or electric),
`include`/`exclude` (regex on sample paths), `key_range`, `level_scope` ("key" keeps velocity layers
smooth key by key), `balance` (evens out recording-level differences between keys, verified by rendering)
and the voice option `mono` (a new note cuts the last, for bass lines). One-shot samples and choke groups
(open and closed hi-hat) come from the SFZ.

Known limits of the reference engine: no key-release or pedal-noise samples yet, no effects, and loops
are checked by measurement (seam continuity) but not by ear.

A manifest that uses `research-private` samples is only built with `--allow-private`, is written as
`instrument.private.json`, and is kept out of git.

## Playing without a DAW

The browser player (`player/`) plays the instrument sets and the songs in Chrome or Edge. Build packs with `player/build_pack.py`, zip them
with `player/package.py`, unzip into one folder and open `index.html` (or run `player/serve.py`). Details in `player/README.md`.

## Layout

- `analysis/`: inventory of every sample (pitch, envelope, velocity layers, round robins, SFZ links)
- `sample-mapping/`: turns an analyzed pack into zones (loop finding, tuning, velocity layers)
- `instrument-builder/`: builds instrument manifests from specs; demo MIDI generators
- `audio-engine/`: reference sampler engine (MIDI to audio); the VST3 comes later
- `exporters/`: SFZ export, to play the instruments in FL Studio or any DAW with a free SFZ player (sfizz, Sforzando)
- `desktop/`: the browser player as a Windows program (installer and portable .exe, built on GitHub; app icon in `desktop/build/`)
- `player/`: the browser player (play instruments with a MIDI keyboard, play the songs with a mixer), its pack builder and packager; see player/README.md
- `generated-instruments/`: specs, built manifests and demo MIDI per genre
- `tests/`: unit tests and render tests
- `licenses/`: copies of the original license texts
