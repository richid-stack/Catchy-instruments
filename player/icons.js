/* Catchy Player: the icons. Thin lines on a 24 by 24 grid (stroke 1.5, round ends), the grey of the text around them, white when
 * they are the thing you are on. They are for functions only (search, favourites, view, settings, volume ...): an instrument is shown
 * by its picture, never by a symbol. Put <i data-icon="search"></i> in the page, or call CatchyIcons.el("search") for an <svg>.
 * Shapes marked "s" are solid (play, stop, a favourite star); everything else is a line.
 */
(function (root) {
  "use strict";
  const ICONS = {
    search: '<circle cx="10.8" cy="10.8" r="6.2"/><path d="M15.4 15.4L20 20"/>',
    close: '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
    star: '<path d="M12 3.9l2.45 5.05 5.55.78-4.03 3.9.97 5.52L12 16.5l-4.94 2.65.97-5.52L4 9.73l5.55-.78z"/>',
    starfill: '<path class="s" d="M12 3.9l2.45 5.05 5.55.78-4.03 3.9.97 5.52L12 16.5l-4.94 2.65.97-5.52L4 9.73l5.55-.78z"/>',
    grid: '<rect x="4" y="4" width="6.6" height="6.6" rx="1.2"/><rect x="13.4" y="4" width="6.6" height="6.6" rx="1.2"/><rect x="4" y="13.4" width="6.6" height="6.6" rx="1.2"/><rect x="13.4" y="13.4" width="6.6" height="6.6" rx="1.2"/>',
    list: '<path d="M9.5 6.5H20M9.5 12H20M9.5 17.5H20"/><path d="M4.6 6.5h.01M4.6 12h.01M4.6 17.5h.01" stroke-width="2.2"/>',
    library: '<path d="M5 5.5v13M9.6 5.5v13M14.2 6l5 12.5"/>',
    gear: '<circle cx="12" cy="12" r="2.6"/><circle cx="12" cy="12" r="6.1"/><circle cx="12" cy="12" r="8.2" stroke-width="2.6" stroke-dasharray="3.1 3.1"/>',
    volume: '<path d="M4 9.7v4.6h3.5l4.7 3.9V5.8L7.5 9.7H4z"/><path d="M15.6 9.3a4.1 4.1 0 0 1 0 5.4M18.4 6.7a7.8 7.8 0 0 1 0 10.6"/>',
    info: '<circle cx="12" cy="12" r="8.6"/><path d="M12 11v5.2"/><path d="M12 7.9h.01" stroke-width="2.2"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    chevdown: '<path d="M6.2 9.6l5.8 5.8 5.8-5.8"/>',
    chevup: '<path d="M6.2 14.4L12 8.6l5.8 5.8"/>',
    chevright: '<path d="M9.6 6.2l5.8 5.8-5.8 5.8"/>',
    chevleft: '<path d="M14.4 6.2L8.6 12l5.8 5.8"/>',
    folder: '<path d="M3.6 7.2a2 2 0 0 1 2-2h3.8l2 2.3h7a2 2 0 0 1 2 2v7.9a2 2 0 0 1-2 2H5.6a2 2 0 0 1-2-2V7.2z"/>',
    tray: '<path d="M12 4.2v9.6M8.2 10.4l3.8 3.8 3.8-3.8M5 15v3.3c0 .5.4.9.9.9h12.2c.5 0 .9-.4.9-.9V15"/>',
    midi: '<circle cx="12" cy="12" r="8.6"/><path d="M8.6 17.2h6.8"/><path d="M6.9 12h.01M8.1 8.4h.01M12 6.9h.01M15.9 8.4h.01M17.1 12h.01" stroke-width="2.2"/>',
    play: '<path class="s" d="M8.4 6v12c0 .8.9 1.3 1.6.9l8.8-6c.6-.4.6-1.4 0-1.8L10 5.1c-.7-.4-1.6.1-1.6.9z"/>',
    pause: '<rect class="s" x="6.8" y="5.2" width="3.4" height="13.6" rx="1.2"/><rect class="s" x="13.8" y="5.2" width="3.4" height="13.6" rx="1.2"/>',
    stop: '<rect class="s" x="6.4" y="6.4" width="11.2" height="11.2" rx="2.4"/>',
    loop: '<path d="M16.8 3.6l2.8 2.8-2.8 2.8M4.4 11v-1.2a3.4 3.4 0 0 1 3.4-3.4h11.8M7.2 20.4l-2.8-2.8 2.8-2.8M19.6 13v1.2a3.4 3.4 0 0 1-3.4 3.4H4.4"/>',
    // the small keyboard in front of every sound in a list
    keys: '<rect x="4" y="6" width="16" height="12" rx="1.6"/><path d="M8 13v5M12 13v5M16 13v5"/><path class="s" d="M7 6h2v7H7zM11 6h2v7h-2zM15 6h2v7h-2z" transform="translate(0 0)"/>',
  };

  function el(name, size) {
    const NS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("class", "ic ic-" + name); svg.setAttribute("aria-hidden", "true"); svg.setAttribute("focusable", "false");
    if (size) { svg.setAttribute("width", size); svg.setAttribute("height", size); }
    svg.innerHTML = ICONS[name] || "";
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

  root.CatchyIcons = { ICONS, el, mount };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => mount()); else mount();
})(window);
