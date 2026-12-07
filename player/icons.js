/* Catchy Player: the icons. One set, drawn on a 24 by 24 grid with a 1.7 stroke and round ends, so they all weigh the same.
 * Shapes marked "ft" carry a faint fill under the line (the duotone look); "s" is solid. Colour comes from the text colour of
 * the place they sit in. Put <i data-icon="play"></i> in the page, or call CatchyIcons.el("play") to get an <svg>.
 */
(function (root) {
  "use strict";
  const ICONS = {
    // ---- the app
    grid: '<rect class="ft" x="3.5" y="3.5" width="7" height="7" rx="2"/><rect x="13.5" y="3.5" width="7" height="7" rx="2"/><rect x="3.5" y="13.5" width="7" height="7" rx="2"/><rect x="13.5" y="13.5" width="7" height="7" rx="2"/>',
    keys: '<rect class="ft" x="3" y="5" width="18" height="14" rx="2.6"/><path d="M9 12.5V19M15 12.5V19"/><rect class="s" x="7.4" y="5" width="3.2" height="7.5" rx="1"/><rect class="s" x="13.4" y="5" width="3.2" height="7.5" rx="1"/>',
    wave: '<path d="M4 10v4M8 6v12M12 3.5v17M16 7.5v9M20 10v4" stroke-width="2.2"/>',
    play: '<path class="s" d="M8.2 5.9v12.2c0 .9 1 1.4 1.7.9l9-6.1a1.1 1.1 0 0 0 0-1.8l-9-6.1c-.7-.5-1.7 0-1.7.9z"/>',
    pause: '<rect class="s" x="6.6" y="5" width="3.8" height="14" rx="1.4"/><rect class="s" x="13.6" y="5" width="3.8" height="14" rx="1.4"/>',
    stop: '<rect class="s" x="6" y="6" width="12" height="12" rx="2.8"/>',
    loop: '<path d="M17 3.2l3 3-3 3M4 11.2v-1a4 4 0 0 1 4-4h12M7 20.8l-3-3 3-3M20 12.8v1a4 4 0 0 1-4 4H4"/>',
    volume: '<path class="ft" d="M3.8 9.6v4.8h3.6l4.6 4V5.6l-4.6 4H3.8z"/><path d="M15.6 9.1a4.2 4.2 0 0 1 0 5.8M18.2 6.6a7.8 7.8 0 0 1 0 10.8"/>',
    midi: '<circle class="ft" cx="12" cy="12" r="9"/><circle class="s" cx="6.9" cy="12" r="1.1"/><circle class="s" cx="8.4" cy="8.4" r="1.1"/><circle class="s" cx="12" cy="6.9" r="1.1"/><circle class="s" cx="15.6" cy="8.4" r="1.1"/><circle class="s" cx="17.1" cy="12" r="1.1"/><path d="M9.4 16.8h5.2"/>',
    archive: '<path class="ft" d="M4 8.5h16v9.5a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V8.5z"/><path d="M5.2 4.5h13.6l1.2 4H4l1.2-4zM12 11v6.2M9.4 14.6l2.6 2.6 2.6-2.6"/>',
    folder: '<path class="ft" d="M3.5 7.2a2 2 0 0 1 2-2h3.9l2 2.3h7.1a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5.5a2 2 0 0 1-2-2V7.2z"/>',
    info: '<circle class="ft" cx="12" cy="12" r="9"/><path d="M12 11v5.4"/><path d="M12 7.7h.01" stroke-width="2.4"/>',
    search: '<circle class="ft" cx="10.6" cy="10.6" r="6.6"/><path d="M15.5 15.5L20.2 20.2"/>',
    close: '<path d="M6 6l12 12M18 6L6 18"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    noteoff: '<path d="M9.2 17.8V6.2l9-2v11.6"/><circle class="ft" cx="6.6" cy="17.8" r="2.6"/><circle class="ft" cx="15.6" cy="15.8" r="2.6"/><path d="M3.4 3.4l17.2 17.2" stroke-width="2"/>',
    pedal: '<path class="ft" d="M3.4 18.4v-3.1c0-.7.5-1.3 1.2-1.4l14.2-3.6c1-.3 1.8.5 1.8 1.4v6.7z"/><path d="M2.6 20.8h18.8"/><circle class="s" cx="6.6" cy="16.4" r="1.1"/><path d="M11 13.4l.5 2.2M14.6 12.5l.5 2.2"/>',
    check: '<path d="M5 12.6l4.4 4.4L19 7.4"/>',

    // ---- instrument families
    piano: '<path class="ft" d="M2.8 13.4h13.8c.8-1.7 2.2-3.2 4.1-4.4.5-.3.3-1.1-.3-1.1H8.6c-3.4 0-5.8 1.9-5.8 5.5z"/><rect class="ft" x="2.8" y="13.4" width="10.4" height="3.2" rx=".9"/><path d="M6.3 13.4v1.9M9.7 13.4v1.9M4.4 16.6v4M17.4 13.8v6.8"/>',
    rhodes: '<rect class="ft" x="2.8" y="7.6" width="18.4" height="12.4" rx="2.6"/><path d="M2.8 12.6h18.4M7.4 12.6V20M12 12.6V20M16.6 12.6V20"/><circle class="s" cx="6.6" cy="10.1" r="1"/><circle class="s" cx="10.2" cy="10.1" r="1"/><path d="M14.6 10.1h3.4"/>',
    organ: '<rect class="ft" x="3.6" y="8.6" width="3.2" height="11.4" rx="1.3"/><rect class="ft" x="8.1" y="4.2" width="3.2" height="15.8" rx="1.3"/><rect class="ft" x="12.7" y="7" width="3.2" height="13" rx="1.3"/><rect class="ft" x="17.2" y="5.4" width="3.2" height="14.6" rx="1.3"/><path d="M4.4 16.4h1.6M8.9 16.4h1.6M13.5 16.4h1.6M18 16.4h1.6"/><path d="M3 21.4h18"/>',
    drum: '<ellipse class="ft" cx="12" cy="10.2" rx="7.8" ry="3"/><path d="M4.2 10.2v6.2c0 1.7 3.5 3 7.8 3s7.8-1.3 7.8-3v-6.2M8 12.8v6M16 12.8v6M12 13.2v6.4"/><path d="M7 6.6L3.2 2.8M17 6.6l3.8-3.8"/>',
    conga: '<ellipse class="ft" cx="12" cy="5.4" rx="6.4" ry="2.3"/><path class="ft" d="M5.6 5.4c-.5 3.9.3 9.2 2.1 12.9.5 1 2.4 2.1 4.3 2.1s3.8-1.1 4.3-2.1c1.8-3.7 2.6-9 2.1-12.9"/><path d="M6.1 10.2c1.7 1.1 3.7 1.6 5.9 1.6s4.2-.5 5.9-1.6"/>',
    guitar: '<g transform="rotate(38 12 12)"><path class="ft" d="M12 10.6c-2.4 0-3.3 1.3-3.3 2.6 0 1.3.9 1.8.9 2.5 0 .7-2.2 1.2-2.2 3.2 0 1.7 1.9 3 4.6 3s4.6-1.3 4.6-3c0-2-2.2-2.5-2.2-3.2 0-.7.9-1.2.9-2.5 0-1.3-.9-2.6-3.3-2.6z"/><path d="M12 10.6V3.4"/><rect class="ft" x="10.9" y="1.4" width="2.2" height="3.4" rx=".8"/><circle cx="12" cy="15.3" r="1.4"/><path d="M10.4 19.2h3.2"/></g>',
    bass: '<g transform="rotate(38 12 12)"><path class="ft" d="M12 12.4c-1.9 0-2.9.9-2.9 2.1 0 .8.5 1.3.5 2 0 1-1.4 1.4-1.4 2.9 0 1.4 1.6 2.4 3.8 2.4s3.8-1 3.8-2.4c0-1.5-1.4-1.9-1.4-2.9 0-.7.5-1.2.5-2 0-1.2-1-2.1-2.9-2.1z"/><path d="M12 12.4V1.8"/><rect class="ft" x="10.9" y="0.6" width="2.2" height="2.6" rx=".8"/><path d="M10.5 15.8h3M10.5 18h3"/></g>',
    horn: '<path class="ft" d="M3.2 8.4l7 2.7v1.8l-7 2.7V8.4z"/><path d="M10.2 12h10.3M13.2 12V8.4M15.8 12V8.4M18.4 12V8.4"/><path d="M13.2 7.6h.01M15.8 7.6h.01M18.4 7.6h.01" stroke-width="2.2"/><path d="M10.6 13.8h6.2a2.4 2.4 0 0 1 0 4.8H10"/>',
    violin: '<g transform="rotate(24 12 12)"><path class="ft" d="M12 8c-1.9 0-2.7 1.1-2.7 2.2 0 1 .8 1.4.8 2.1 0 .8-2.1 1.4-2.1 3.3C8 18 9.7 20.2 12 20.2s4-2.2 4-4.6c0-1.9-2.1-2.5-2.1-3.3 0-.7.8-1.1.8-2.1C14.7 9.1 13.9 8 12 8z"/><path d="M12 8V1.8"/><path d="M10.3 13.4c.4 1 .4 2.1 0 3.1M13.7 13.4c-.4 1-.4 2.1 0 3.1M10.9 17.6h2.2"/></g>',
    flute: '<g transform="rotate(-32 12 12)"><rect class="ft" x="1.8" y="9.8" width="20.4" height="4.4" rx="2.2"/><path d="M5.6 12h.01M9.4 12h.01M12.4 12h.01M15.4 12h.01M18.4 12h.01" stroke-width="2.2"/></g>',
    mallets: '<rect class="ft" x="3" y="10.6" width="3.5" height="9.4" rx="1.3"/><rect class="ft" x="7.8" y="12.4" width="3.5" height="7.6" rx="1.3"/><rect class="ft" x="12.6" y="14.2" width="3.5" height="5.8" rx="1.3"/><rect class="ft" x="17.4" y="15.6" width="3.5" height="4.4" rx="1.3"/><path d="M12.4 7.4L18.6 3.4"/><circle class="s" cx="19.7" cy="2.9" r="1.8"/>',
    bell: '<path class="ft" d="M6 17.2v-6a6 6 0 0 1 12 0v6l1.8 1.8H4.2L6 17.2z"/><path d="M12 3.4v1.8M9.9 21.2a2.3 2.3 0 0 0 4.2 0"/>',
    synth: '<rect class="ft" x="2.8" y="5.8" width="18.4" height="12.4" rx="2.6"/><path d="M5.8 10.6c.9-2.1 1.8-2.1 2.7 0s1.8 2.1 2.7 0 1.8-2.1 2.7 0 1.8 2.1 2.7 0"/><path d="M6.2 15h.01M9.2 15h.01M12.2 15h.01" stroke-width="2.4"/><path d="M15.4 15h2.6"/>',
    pad: '<path class="ft" d="M7.2 18.6a4.2 4.2 0 0 1-.6-8.4 5.7 5.7 0 0 1 11-1.3 4.8 4.8 0 0 1-.3 9.7H7.2z"/>',
    sub: '<circle class="ft" cx="12" cy="12" r="9"/><path d="M4.4 12c1.1-5.2 2.3-5.2 3.4 0s2.1 4.2 3 0 1.4-3.1 2.2 0 1.1 2 1.7 0 .7-1.1 1.2 0"/>',
    logdrum: '<rect class="ft" x="2.8" y="7.2" width="18.4" height="9.6" rx="4.8"/><path d="M6.6 12h9.2" stroke-width="2.4"/><path d="M17.2 7.4a4.8 4.8 0 0 1 0 9.2"/>',
    mic: '<rect class="ft" x="8.8" y="2.8" width="6.4" height="11.4" rx="3.2"/><path d="M5.4 11.6a6.6 6.6 0 0 0 13.2 0M12 18.2v3M8.6 21.2h6.8"/>',
    note: '<path d="M9.2 17.8V5.8l10-2v12"/><circle class="ft" cx="6.6" cy="17.8" r="2.6"/><circle class="ft" cx="16.6" cy="15.8" r="2.6"/>',
  };

  // words in a group or patch name, to the icon of its family; the first rule that matches wins
  const FAMILY = [
    [/rhodes|e[ _-]?piano|wurl|pianet|clav|electric[ _-]?grand/i, "rhodes"], [/organ/i, "organ"], [/piano|keys|felt/i, "piano"],
    [/bass/i, "bass"], [/guitar|ganjo|banjo/i, "guitar"], [/log[ _-]?drum/i, "logdrum"], [/conga|djembe|perc|talking|shek|agogo/i, "conga"], [/drum|kit|snare|kick|hat/i, "drum"],
    [/horn|brass|trumpet|trombone|sax/i, "horn"], [/string|violin|viola|cello|harp|pizz/i, "violin"], [/mallet|marimba|vibe|xylo|glock/i, "mallets"], [/bell|chime/i, "bell"],
    [/wind|flute|clarinet/i, "flute"], [/vocal|voice|choir/i, "mic"], [/808|sub/i, "sub"], [/pad|air|cloud|atmos/i, "pad"], [/synth|lead|arp|pluck/i, "synth"],
  ];
  const familyOf = (text, fallback) => { for (const [re, name] of FAMILY) if (re.test(text || "")) return name; return fallback === undefined ? "note" : fallback; };

  function el(name, size) {
    const body = ICONS[name] || ICONS.note;
    const NS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("class", "ic ic-" + name); svg.setAttribute("aria-hidden", "true"); svg.setAttribute("focusable", "false");
    if (size) { svg.setAttribute("width", size); svg.setAttribute("height", size); }
    svg.innerHTML = body;
    return svg;
  }
  // swap every <i data-icon="name"> below `scope` for the drawing
  function mount(scope) {
    for (const n of (scope || document).querySelectorAll("[data-icon]")) {
      const svg = el(n.dataset.icon, n.dataset.size);
      if (n.className) svg.setAttribute("class", svg.getAttribute("class") + " " + n.className);
      n.replaceWith(svg);
    }
  }

  root.CatchyIcons = { ICONS, familyOf, el, mount };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => mount()); else mount();
})(window);
