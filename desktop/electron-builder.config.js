"use strict";
/* Builds two Windows files: "Catchy-Player-Setup-<version>.exe", a one-click installer (no administrator rights, desktop and Start menu
 * shortcut), and "Catchy-Player-Portable-<version>.exe", one file to double-click with nothing installed (slower to start).
 * The installer holds the app only. To make a personal installer that also holds the sounds, point CATCHY_BUNDLE_SOUNDS at a
 * folder with songs/ and instruments/ in it (never publish such an installer: the samples are not for sharing). */
const extraResources = [
  { from: "../player", to: "player", filter: ["index.html", "player.css", "app.js", "visuals.js", "icons.js", "fx.js", "art.js", "engine/engine.js", "engine/worklet-src.js", "engine/worklet.js", "fonts/*", "photos/*"] },
  { from: "build/icon.png", to: "icon.png" },
];
if (process.env.CATCHY_BUNDLE_SOUNDS) extraResources.push({ from: process.env.CATCHY_BUNDLE_SOUNDS, to: "sounds", filter: ["songs/**/*", "instruments/**/*"] });

module.exports = {
  appId: "com.catchyinstruments.player",
  productName: "Catchy Player",
  copyright: "Catchy Instruments",
  directories: { output: process.env.CATCHY_DIST || "dist", buildResources: "build" },
  files: ["main.js", "preload.js", "lib/**/*", "package.json"],
  extraResources,
  asar: true,
  compression: process.env.CATCHY_BUNDLE_SOUNDS ? "store" : "normal",     // the sounds are Ogg already: squeezing 700 MB again only costs minutes
  electronLanguages: ["en-US"],
  win: { target: [{ target: "nsis", arch: ["x64"] }, { target: "portable", arch: ["x64"] }], icon: "build/icon.ico" },
  portable: { artifactName: "Catchy-Player-Portable-${version}.${ext}" },     // one file to double-click, nothing installed
  nsis: {
    artifactName: "Catchy-Player-Setup-${version}.${ext}",
    oneClick: true, perMachine: false, allowToChangeInstallationDirectory: false, createDesktopShortcut: true, createStartMenuShortcut: true,
    shortcutName: "Catchy Player", runAfterFinish: true, deleteAppDataOnUninstall: false,
  },
};
