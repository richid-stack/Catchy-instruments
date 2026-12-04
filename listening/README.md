# Listening sets

`build_audition.py` renders one short phrase per patch of a genre's all-in-one instrument (Em7, Am7, C, D at 104 bpm, a phrase that
fits the kind of sound) into Ogg files, with an `audition.json` that holds the name, group, build note, length, peak and loudness of
each. `sheet.html` is the page that plays them: a verdict (Keep as is, Needs work, Cut it), issue tags (too dull, too bright, too
quiet, too loud, too short, thin, muddy, wrong feel) and a free note per sound. The page keeps the marks in its own database, so they
can be read back, and has a Copy button as a fallback.

```
python3 -I listening/build_audition.py --instrument generated-instruments/afrobeat/all-in-one/instrument.private.json \
    --datasets datasets --out <folder>          # about two minutes for 70 patches
```

The page is published as an artifact with `audition.json` and `audio/*.ogg` beside it. The Ogg files are made from private-tier
samples: keep them out of git and share the page link with nobody.
