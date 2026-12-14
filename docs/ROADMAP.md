# Roadmap: from working instruments to Kontakt-level products

Status as of 1 December 2026. This is the honest list of what is done, what is not, and which tools the later engineering uses.
Licence notes marked "verify" were not confirmed; check them before shipping anything.

## 1. Where we are, and why it is not ready

What exists: about 150 playable sounds (patches) across Afrobeat, R&B, trap, drill and amapiano, built from roughly 9,000 samples
(about 14,500 key and velocity mappings), an offline Python engine that renders them, an all-in-one per genre, demo MIDI, mastering
and loudness tools, and 170+ tests.

What is not done, in order of how much it holds the quality back:

1. **Sample material.** Many instruments are notes cut out of loops, not studio multisamples. That means 1 to 3 velocity layers,
   few round robins, short guitar notes with no true sustain, no release or key-noise samples, and single samples stretched over
   several keys (trap and drill keys, some 808s). Kontakt libraries record every note several times at several dynamics.
2. **No ears in the loop.** I can measure pitch, level balance and tone balance against real references, but I cannot hear.
   Every instrument needs listening by a producer, side by side with a Kontakt library in the same genre.
3. **Engine.** The engine renders offline in Python. A plugin needs a real-time C++ engine: polyphony, voice stealing, disk streaming,
   sample-accurate envelopes, and effects that run live.
4. **Performance features.** Strum, legato and glide, key switches, arpeggiator and chord memory, velocity curves, round-robin
   reset, release triggers. Kontakt scripting is a large part of why its instruments feel alive.
5. **UI.** None yet (section 4).
6. **Plugin formats and shipping.** No VST3, AU, CLAP or native standalone build yet; a Windows desktop app (browser engine) has an installer but is unsigned; no copy protection.
7. **Sample rights.** The `research-private` builds cannot be sold or shared. Before release every sample is either cleared for
   redistribution or replaced.

## 2. Tools for the later engineering

### Plugin framework and formats
- **JUCE** (C++): VST3, AU, AAX, standalone and CLAP (via extension) from one codebase. Commercial tiers have revenue limits and there
  is an open-source (AGPL) option; verify the current tiers and prices at juce.com before committing. Pamplejuce's template points at JUCE 9.
- **VST3 SDK**: now MIT licensed (VST 3.8, October 2025).
- **CLAP SDK** (MIT): the newer open plugin format; supported by Bitwig, REAPER and others.
- **iPlug2**: permissively licensed alternative to JUCE, with a WebView UI option.
- **AAX SDK** (Pro Tools): needs an Avid developer account.
- **Faust** and **Cmajor**: DSP languages that compile to C++ plugins, good for effects and synth voices.

### Sampler engine
- Build our own on JUCE (voices, streaming, our manifest format). This keeps full control and is the Kontakt-like route.
- **sfizz** (SFZ player, open source) and **Decent Sampler** (free, own XML format) as quick proofs: an SFZ exporter lets you hear
  every instrument in FL Studio or any DAW before the C++ engine exists. **SFZ exporter written** (`exporters/sfz_export.py`, v0: samples,
  velocity layers, loops, round robins, envelopes, filters, mono and choke groups, stacks; no effects chain). Checked against the engine, not yet in a real player.
- **Sforzando** (free SFZ player) for comparing.

### Sound quality and effects
- **Airwindows** (MIT), **chowdsp** DSP (tape, filters, saturation), and **RTNeural** or **Neural Amp Modeler** captures for real
  analogue and amp character.
- **Convolution reverb** with real impulse responses (OpenAIR library, plus recorded plates, springs and rooms).
- **Pedalboard** (Spotify, Python) to batch-process effects in the build pipeline.
- **Rubber Band** (GPL or commercial; verify) and **Signalsmith Stretch** (MIT) for time-stretching loops and sustain extension.
- **iZotope RX** (commercial) for denoising and cleaning cut samples; **Demucs** for separating stems when a pack only has full mixes.
- **librosa**, **CREPE**, **pYIN** and **Praat** for pitch and formant work, **SoX** and **ffmpeg** for conversion.

### UI and design
- **Figma** for layout, colour and component design; **Inkscape** or Illustrator for vector artwork.
- **Blender** to render 3D knobs, panels and lighting into filmstrips or sprites.
- **JUCE Components** with a custom LookAndFeel: native, light, the standard route.
- **JUCE WebView UI** (HTML, CSS, JavaScript, WebView2 on Windows): fastest to design and iterate, and the same skills as web design.
- **Visage** (MIT, GPU-accelerated C++ UI library from the Vital author): Direct3D 11, Metal and Vulkan, for a fully custom, fast UI.
- **Foleys GUI Magic** and **Melatonin Inspector**: JUCE tools for building and inspecting UI faster.

### Build, test and ship
- **CMake**, **Catch2**, and a **Pamplejuce**-style template: builds and tests on Windows, macOS and Linux in **GitHub Actions**.
- **pluginval** (plugin validation), **clap-validator**, Apple's **auval**.
- **REAPER** (cheap, scriptable) and **FL Studio** as test hosts; test on the DAWs producers use for these genres.
- **Plugin Doctor**, **SPAN** and **Youlean Loudness Meter** for measuring against reference products.
- **Code signing:** Apple Developer ID and notarization on macOS; Azure Trusted Signing (or an EV certificate) on Windows.
- **Installers:** Inno Setup (Windows), pkgbuild or Packages (macOS). **Licensing and updates** (evaluate): iLok, Keygen, Cryptlex, Sparkle.
- **Sample storage:** FLAC or our own lossless streaming format to keep downloads and RAM small.

## 3. Closing the quality gap, in order

1. **Listening review** of every instrument by the user, one genre at a time, with notes per patch (too dull, too short, too loud).
2. **Better source material:** more velocity layers and round robins from the packs, sustain extension for guitar and keys, release samples,
   and replacing stretched single samples (trap and drill keys) with multi-pitch material where the packs allow.
3. **SFZ export** so the instruments can be played in a real DAW now. Written (v0, without the effects chain); waiting for a trial in sfizz or Sforzando.
4. **Macro controls and tagging** in the manifest (Tone, Space, Warmth, Attack, Release, Width, Drive) so a UI can be generated from data.
5. **Real-time C++ engine** on JUCE reading the same manifests, with streaming and live effects, then a standalone app.
6. **UI design and build** (section 4), then VST3 first, then AU and CLAP.
7. **Rights clean-up, installer, signing, licensing, beta test.**

Quick route in between: **Catchy Player for the desktop** (`desktop/`), the browser player in a Windows program with an installer and a
portable .exe, built on GitHub's Windows machine (`.github/workflows/build-desktop.yml`). It is not a plug-in. The native JUCE app and
VST3 (steps 5 and 6) come after it and make both from one C++ project.

## 4. UI

The UI comes after the sound is settled and the real-time engine exists, but design starts earlier because it does not block anything.
The manifest already holds what a UI needs (patch names, notes, key ranges, parts and levels); the refine phase adds macro
mappings, tags and artwork so one data-driven UI serves every instrument.

Planned screens: instrument and preset browser with genre tags; main page with keyboard (key range and velocity zones shown),
four to six macro knobs; mixer page for the all-in-one parts; effects page; settings page.

An interactive mock-up exists as a Design artifact (Play, Browser, Mixer and Effects screens, built from the real patch names, key ranges,
velocity layers and effect settings). Each instrument has a photo slot behind the controls that switches with the selected patch; the
photos come from the user. Still to design: a Generate screen (section 5) and the library level above instruments (named libraries).

## 5. Live generation and MIDI export (later)

Live generation comes in three levels, and all three are planned, in this order because each one builds on the one before.

1. **Rule and data driven generators inside the plugin.** A chord progression in the chosen key and genre, a bass line that
   follows it, and drum patterns from the groove data we already use for the demos. Fast, deterministic with a seed, no network,
   safe in a plugin. The first version is a Python reference in this repo that writes MIDI per part, tested against the same
   checks as the demos (notes in range, bass on the kick, fills at section ends); it is then ported to C++ for the plugin.
2. **A phrase library per genre.** The parts of the library songs (see `LIBRARIES.md`) cut into tagged phrases (key, tempo, mood,
   part), searchable and transposable, shipped with the plugin. Works offline.
3. **Live calls to an AI model.** A "Generate" button that sends the request (genre, key, tempo, mood, which parts) and plays the
   MIDI that comes back. Never on the audio thread. It needs a network connection and an account that pays for the calls, so
   whose key or subscription it uses is a decision for the owner. Levels 1 and 2 are the offline fallback.

MIDI export to FL Studio: its manual says a MIDI file can be dropped on the Channel Rack or the Piano roll, and an "Import MIDI data"
dialog offers "Create one channel per track" (a channel per MIDI channel, up to 16), so the multi-channel `band.mid` files we already
write import as a full band today. A plugin can offer the same from its own window as a draggable MIDI clip (JUCE supports dragging
files out of a plugin window); whether FL Studio accepts that drop from inside a plugin window still needs testing in FL, and a
"Save MIDI" button is the fallback. A plugin cannot write notes into the Piano roll directly.

## 6. Vocals

**Started:** every genre's all-in-one has a Vocals group built from the vocal files in the packs (see `docs/LIBRARIES.md`, Vocals):
one sung vocal on each key with its lyric, key and tempo as the name, played to its end, with its own controls in the player.
Those packs are private tier, so it is for private use until the licences are cleared.

**Chops, R&B: started.** The voice as modern R&B uses it, cut into syllables (dry, low, high, wet, reverse swells) and used as texture
under the beat. The songs built on them were rejected; the guitar-led R&B song "Low Light" replaced them and is being redone from
real guitar loops (see `docs/LIBRARIES.md`). A DAW host (Ardour, LMMS, DawDreamer with VST3 plugins) was checked on 2026-12-11: it
renders headless on a GitHub machine, so it can do the mixing stage.

Next: chops for the other genres, pitched sung notes you can play as a melody, then the routes that are safe to sell: the owner's
own recorded vocals as a song stem, and a trained voice model from the owner's recordings (a separate project with its own data,
consent and quality work).

## 7. Standalone player

**Browser player v0.1 is done** (`player/`): Play with a MIDI keyboard, Songs with a mixer, a JavaScript port of the engine checked
against the Python one. It runs on any computer with Chrome or Edge and is the quick way to hear everything. The native app below
is still the goal, for lower latency, streaming of full-size samples, the effects the browser port lacks, and the VST3.

The same JUCE code builds a standalone app and a VST3, so the standalone is not a separate project. It opens the computer's
audio output, takes notes from any connected MIDI keyboard or controller, and has a song player that plays the library songs:
either the MIDI through the instruments live (so the player can mute a part and play it themselves) or the stems and the full
mix. Plans for it, in order:

1. The sampler engine in C++ (the Python engine is offline and is the reference to test against, sample for sample).
2. A standalone with the Play, Browser and Mixer screens and a MIDI keyboard input.
3. The song player and the Generate screen.
4. The VST3 from the same code.

Windows and Mac builds come from GitHub Actions (the Pamplejuce template in section 2 does this), so a build can be downloaded
without setting up a C++ toolchain. Sound can only be judged on the owner's machine; this sandbox can compile and run the
non-audio tests but has no audio device.


## 8. Playing videos (social content)

**Two are done: "Slow Summer" and, written after the owner asked for more catchy, nostalgic and soulful, "Sunday Light"** (a one-minute hook piece: a repeating
long-short hook, a lift in thirds, a bittersweet F minor, then home; `compose --piece sunday-light`). The hands were redrawn after the first video, because
fingers that leaned like rods looked broken: a finger now comes straight down from its knuckle, with joint creases, and the hand does the moving. The first one is
**"Slow Summer"** (`instrument-builder/playing_video.py`, `player/stage/`). A short original piece played on Felt Grand,
shown the way "falling keys" clips are shown: coloured bars fall onto a large keyboard and two hands play it, inside the Catchy Player's
own interface (the real page in a headless browser: header, artwork, scope, knobs and the keys of the app all move with the music).
1080 x 1920, 30 fps, 38 s, mastered to -14 LUFS. It is made frame by frame (not recorded in real time), so it is the same every time,
and the same engine that plays in the app renders the audio. It looks live; it is not a live stream.

Pieces to reuse for more clips: `compose` (any note list with hand, pedal and chord labels), `audio` (any instrument patch from the all-ins),
`stage.js` (bars, keyboard, hands, chord label, title card) and `capture.js` (frames to MP4). The owner wants photoreal hands later (a 3D scan from photos of their own right hand, mirrored for the left, or real filmed hands once they have a keyboard) and a
"learn piano" series (finger numbers, slow tempo, loops, chord names). Any piece can be played from a MIDI file (`compose --midi file.mid --title ... --subtitle ...`: hands told apart by pitch and by which hand was nearby,
the file's own sustain pedal, chord names worked out from what is sounding). The workflow `fetch-public-midi.yml` fetches MIDI files of public-domain pieces (Mutopia Project editions only) on a runner and puts them on the branch `midi-fetch`
(the sandbox cannot download Actions artifacts). Third piece done this way: Satie, Gymnopedie No. 1 (first 72 s; `--end 72 --auto-pedal`; hands from the file's two channels,
wide chords shared between hands, keys let go under the pedal). Known pieces: public-domain ones from proper scores, others only from a MIDI file the
owner supplies (a picture of a score would mean typing the notes out, which is not done for a modern copyrighted piece). Next steps for a real content pipeline:
more pieces and instruments (guitar and drums need their own stage), a GitHub Actions workflow once the private sound packs can be reached
from a runner (the runner has ffmpeg and Chromium; the sounds are the part that needs the private-token route), and captions per clip.
The sounds come from private packs, so the clips are for the owner's own use until the sample licences are cleared.
