const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("electronBus", {
  publish: (channel, payload) => ipcRenderer.send("bus:publish", { channel, payload }),
  getSnapshot: () => ipcRenderer.invoke("bus:getSnapshot"),
  onEvent: (callback) => {
    const listener = (_event, msg) => callback(msg);
    ipcRenderer.on("bus:event", listener);
    return () => ipcRenderer.removeListener("bus:event", listener);
  },
  onSnapshot: (callback) => {
    const listener = (_event, state) => callback(state);
    ipcRenderer.on("bus:snapshot", listener);
    return () => ipcRenderer.removeListener("bus:snapshot", listener);
  },
  setAlwaysOnTop: (enabled) => ipcRenderer.send("window:setAlwaysOnTop", enabled),
  setOpacity: (opacity) => ipcRenderer.send("window:setOpacity", opacity),
});
