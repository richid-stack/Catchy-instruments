"use strict";
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("catchyDesktop", {
  importZips: () => ipcRenderer.invoke("desktop:import-zips"),
  openSounds: () => ipcRenderer.invoke("desktop:open-sounds"),
  chooseSounds: () => ipcRenderer.invoke("desktop:choose-sounds"),
  info: () => ipcRenderer.invoke("desktop:info"),
});
