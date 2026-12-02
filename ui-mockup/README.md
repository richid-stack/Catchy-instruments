# Plugin UI mock-up

Five clickable screens for the Catchy Instruments plugin: Play, Browser, Mixer,
Effects and Generate. They are design files (`.dc.html`) for the Design
artifact, and `canvas.json` is the board layout. `support.js`, which each page
loads, comes from the artifact runtime and is not stored here.

This is a mock-up, not the plugin. The patch names, MIDI channels and effect
values are the real ones from the instruments in `generated-instruments/`.
These parts are drawn only and do nothing yet:

- the photo behind the Play screen (the `photos` map in `Main.dc.html` is
  empty until the instrument photos arrive)
- the Save MIDI file button and the Live switch on Generate
- dragging a clip out of the window

Published copy: https://claude.ai/artifact/AfF5YPkPxNGWjYGVZqx5KK (private until shared).
