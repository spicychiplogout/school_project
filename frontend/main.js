const { app, BrowserWindow, ipcMain } = require("electron");
const { spawn } = require("child_process");
const path = require("path");

let mainWindow = null;
let pythonProc = null;
let latestSnapshot = {};

function sendToPython(message) {
  if (!pythonProc || !pythonProc.stdin.writable) {
    return;
  }
  pythonProc.stdin.write(`${JSON.stringify(message)}\n`);
}

function startPythonCore() {
  const repoRoot = path.resolve(__dirname, "..");
  const pythonBin = process.env.PYTHON_BIN || "python3";

  pythonProc = spawn(pythonBin, ["-u", "-m", "core.main"], {
    cwd: repoRoot,
    stdio: ["pipe", "pipe", "pipe"],
  });

  let stdoutBuffer = "";
  pythonProc.stdout.on("data", (chunk) => {
    stdoutBuffer += chunk.toString("utf8");
    let newlineIndex = stdoutBuffer.indexOf("\n");
    while (newlineIndex !== -1) {
      const line = stdoutBuffer.slice(0, newlineIndex).trim();
      stdoutBuffer = stdoutBuffer.slice(newlineIndex + 1);
      if (line) {
        handlePythonMessage(line);
      }
      newlineIndex = stdoutBuffer.indexOf("\n");
    }
  });

  pythonProc.stderr.on("data", (chunk) => {
    const text = chunk.toString("utf8").trim();
    if (text && mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("bus:core-error", text);
    }
  });

  pythonProc.on("exit", (code) => {
    pythonProc = null;
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("bus:core-exit", { code });
    }
  });
}

function handlePythonMessage(rawLine) {
  let msg;
  try {
    msg = JSON.parse(rawLine);
  } catch {
    return;
  }

  if (msg.type === "ready" || msg.type === "snapshot") {
    latestSnapshot = msg.state || {};
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("bus:snapshot", latestSnapshot);
    }
    return;
  }

  if (msg.type === "event") {
    latestSnapshot[msg.channel] = msg.payload;
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("bus:event", msg);
    }
  }
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 920,
    height: 620,
    minWidth: 680,
    minHeight: 420,
    alwaysOnTop: true,
    backgroundColor: "#11151d",
    title: "Interview AI Assistant",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  // Exclude the overlay window from screen capture when supported by the OS.
  mainWindow.setContentProtection(true);
  mainWindow.loadFile(path.join(__dirname, "renderer", "index.html"));
}

ipcMain.on("bus:publish", (_event, { channel, payload }) => {
  sendToPython({ type: "publish", channel, payload });
});

ipcMain.handle("bus:getSnapshot", () => {
  sendToPython({ type: "get_snapshot" });
  return latestSnapshot;
});

ipcMain.on("window:setAlwaysOnTop", (_event, enabled) => {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.setAlwaysOnTop(Boolean(enabled));
  }
});

ipcMain.on("window:setOpacity", (_event, opacity) => {
  if (mainWindow && !mainWindow.isDestroyed()) {
    const clamped = Math.min(1, Math.max(0.3, Number(opacity) || 1));
    mainWindow.setOpacity(clamped);
  }
});

app.whenReady().then(() => {
  startPythonCore();
  createWindow();

  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
    }
  });
});

app.on("will-quit", () => {
  if (pythonProc) {
    pythonProc.kill();
    pythonProc = null;
  }
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") {
    app.quit();
  }
});
