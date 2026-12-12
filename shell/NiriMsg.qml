pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Hyprland
import Pond.Screenshot as Screenshot

// Hyprland port of Pond's Niri bridge. The file keeps its name and public API so
// the sidebar, minimap and notifications work unchanged. Window ids are the
// numeric value of Hyprland's window address.
Singleton {
  id: root

  property var workspaces: []
  property var keyboardLayouts: []
  property int keyboardLayoutIndex: 0
  signal keyboardLayoutSwitched
  property bool overviewOpen: false
  property var dragOrigin: null
  property bool _workspaceLauncherOpen: false
  // Set to true to open the launcher when switching to an empty workspace.
  property bool launcherOnEmptyWorkspace: false
  property int _lastFocusedWorkspace: 0
  property string _lastFocusedOutput: ""
  property var _windows: ({})
  property var _appInfoCache: ({})
  property ListModel workspaceRows: ListModel {}
  property string focusedOutputName: ""

  readonly property string _bin: Quickshell.shellDir + "/../bin/"

  function _address(id) { return "0x" + Number(id).toString(16); }
  function _idOf(address) {
    const value = parseInt(String(address || "0x0"), 16);
    return value > 0 ? value : null;
  }
  // Hyprland dispatcher target: numbered workspaces by id, named ones (negative id) by name.
  function _wsSelector(id) {
    const workspace = workspaces.find(w => w.id === id);
    return id < 0 && workspace && workspace.hyprName ? "name:" + workspace.hyprName : String(id);
  }
  // Workspace drags can't reorder anything on Hyprland: ids are fixed.
  readonly property bool canReorderWorkspaces: false
  function _isRealWorkspace(id, name) {
    return id > 0 || (id < 0 && !!name && !String(name).startsWith("special"));
  }
  function _lua(text) { return "'" + String(text).replace(/\\/g, "\\\\").replace(/'/g, "\\'") + "'"; }

  // Runs one or more Hyprland dispatchers; done(success) is called afterwards.
  function _dispatch(calls, done) {
    const lua = calls.map(call => "hl.dispatch(" + call + ")").join("; ");
    const process = dispatchComponent.createObject(root, { command: ["hyprctl", "eval", lua], done: done || null });
    process.running = true;
    return true;
  }

  Component {
    id: dispatchComponent
    Process {
      id: dispatcher
      property var done
      stdout: StdioCollector { id: reply }
      onExited: code => {
        const ok = code === 0 && reply.text.trim() === "ok";
        if (!ok) console.warn("pond: hyprctl eval failed:", reply.text.trim());
        if (done) done(ok);
        root._refresh();
        destroy();
      }
    }
  }

  function focusWindow(id) {
    _dispatch(["hl.dsp.focus({ window = " + _lua("address:" + _address(id)) + " })"]);
  }

  function _focusWorkspaceCalls(id) {
    const workspace = workspaces.find(w => w.id === id);
    const calls = [];
    if (workspace && workspace.output && workspace.output !== focusedOutputName)
      calls.push("hl.dsp.focus({ monitor = " + _lua(workspace.output) + " })");
    calls.push("hl.dsp.focus({ workspace = " + _lua(_wsSelector(id)) + " })");
    return calls;
  }

  function focusWorkspace(id) {
    _dispatch(_focusWorkspaceCalls(id));
  }

  function onFocusedOutput(workspaceId) {
    return workspaces.some(w => w.id === workspaceId && w.output === focusedOutputName);
  }

  function openLauncher(workspaceId) {
    const workspace = workspaces.find(workspace => workspace.id === workspaceId);
    if (!workspace) return;
    const open = () => Quickshell.execDetached([_bin + "pond-launcher", "open"]);
    if (workspace.isFocused) open();
    else _dispatch(_focusWorkspaceCalls(workspaceId), success => { if (success) open(); });
  }

  function moveWindow(id, workspaceId, slot, done) {
    const window = _windows[id];
    if (!window || !workspaces.some(w => w.id === workspaceId))
      return false;
    if (window.workspaceId === workspaceId) {
      Qt.callLater(() => done(true));
      return true;
    }
    return _dispatch(["hl.dsp.window.move({ workspace = " + _lua(_wsSelector(workspaceId))
        + ", window = " + _lua("address:" + _address(id)) + ", follow = false })"], done);
  }

  function windowExists(id) { return _windows[id] !== undefined; }

  // Hyprland has no overview: the drag moves the real window between workspaces.
  function showWindowOverview(id, done) {
    const window = _windows[id];
    if (!window || dragOrigin) return false;
    dragOrigin = Object.assign({}, window);
    Qt.callLater(() => done(true));
    return true;
  }

  function finishWindowDrag(restore, done) {
    const origin = dragOrigin;
    if (!origin) return false;
    const finish = success => {
      dragOrigin = null;
      _recompute();
      done(success);
    };
    const current = _windows[origin.id];
    if (restore && current && current.workspaceId !== origin.workspaceId)
      return _dispatch(["hl.dsp.window.move({ workspace = " + _lua(_wsSelector(origin.workspaceId))
          + ", window = " + _lua("address:" + _address(origin.id)) + ", follow = false })"], finish);
    Qt.callLater(() => finish(true));
    return true;
  }

  // Workspaces in Hyprland are ordered by id and cannot be reordered.
  function moveWorkspace(id, targetId, done) {
    return false;
  }

  // ── State from Hyprland ──────────────────────────────────────────────────

  Connections {
    target: Hyprland
    function onRawEvent(event) {
      if (event.name === "activelayout") {
        const name = event.data.substring(event.data.indexOf(",") + 1);
        const index = root.keyboardLayouts.indexOf(name);
        if (index >= 0 && index !== root.keyboardLayoutIndex) {
          root.keyboardLayoutIndex = index;
          root.keyboardLayoutSwitched();
        } else if (index < 0) {
          keyboardQuery.running = true;
        }
        return;
      }
      if (event.name === "configreloaded")
        keyboardQuery.running = true;
      root._refresh();
    }
  }

  function _refresh() {
    if (query.running) query.again = true;
    else refreshDelay.restart();
  }

  Timer {
    id: refreshDelay
    interval: 25
    onTriggered: query.running = true
  }

  Process {
    id: query
    property bool again: false
    running: true
    command: ["sh", "-c", 'printf \'{"w":%s,"c":%s,"m":%s}\\n\' "$(hyprctl -j workspaces)" "$(hyprctl -j clients)" "$(hyprctl -j monitors)"']
    stdout: StdioCollector {
      onStreamFinished: {
        try {
          root._apply(JSON.parse(text));
        } catch (e) {
          console.log("pond: bad hyprctl reply:", e);
        }
      }
    }
    onExited: if (again) { again = false; root._refresh(); }
  }

  Process {
    id: keyboardQuery
    running: true
    command: ["python3", Quickshell.shellDir + "/settings/hypr.py", "keyboard"]
    stdout: StdioCollector {
      onStreamFinished: {
        try {
          const state = JSON.parse(text);
          root.keyboardLayouts = state.names;
          root.keyboardLayoutIndex = state.current_idx;
        } catch (e) {
          console.log("pond: keyboard layouts unavailable:", e);
        }
      }
    }
  }

  IpcHandler {
    target: "screenshot"
    function captured(path: string): void {
      Screenshot.State.receive(path, Displays.sidebarFor(root.focusedOutputName));
    }
  }

  function _apply(state) {
    const monitors = state.m || [];
    const focusedMonitor = monitors.find(m => m.focused);
    focusedOutputName = focusedMonitor ? focusedMonitor.name : "";
    const activeIds = monitors.map(m => m.activeWorkspace?.id);

    // Window positions become Niri-style (column, row) slots per workspace.
    const wins = {};
    const tiled = {};
    for (const c of state.c || []) {
      if (!c.mapped || c.hidden || !c.workspace || !_isRealWorkspace(c.workspace.id, c.workspace.name)) continue;
      const id = _idOf(c.address);
      if (id === null) continue;
      wins[id] = {
        id: id, pid: c.pid, workspaceId: c.workspace.id, isFocused: c.focusHistoryID === 0,
        isFloating: !!c.floating, appId: c["class"] || c.initialClass || "",
        x: c.at[0], y: c.at[1], layout: null
      };
      if (!c.floating) (tiled[c.workspace.id] = tiled[c.workspace.id] || []).push(wins[id]);
    }
    for (const wsId in tiled) {
      const columns = [...new Set(tiled[wsId].map(w => w.x))].sort((a, b) => a - b);
      for (const w of tiled[wsId]) {
        const column = columns.indexOf(w.x) + 1;
        const row = tiled[wsId].filter(o => o.x === w.x && o.y < w.y).length + 1;
        w.layout = { pos_in_scrolling_layout: [column, row] };
      }
    }
    _windows = wins;

    // Hyprland keeps fixed (often persistent) workspaces: list every real one per
    // monitor in id order, numbered first and named ones (e.g. "gaming") after.
    const list = [];
    for (const w of state.w || []) {
      if (!_isRealWorkspace(w.id, w.name)) continue;
      list.push({
        id: w.id, name: w.id < 0 ? w.name : "", hyprName: w.name || "", output: w.monitor || "",
        activeWindowId: _idOf(w.lastwindow),
        isActive: activeIds.includes(w.id),
        isFocused: !!focusedMonitor && focusedMonitor.activeWorkspace?.id === w.id,
        isUrgent: false
      });
    }
    list.sort((a, b) => {
      const outputOrder = a.output.localeCompare(b.output);
      if (outputOrder !== 0) return outputOrder;
      if ((a.id < 0) !== (b.id < 0)) return a.id < 0 ? 1 : -1;
      return a.id < 0 ? a.name.localeCompare(b.name) : a.id - b.id;
    });
    const counters = {};
    for (const w of list) w.idx = counters[w.output] = (counters[w.output] || 0) + 1;
    workspaces = list;

    // Like Pond on Niri: switching to an empty workspace offers the launcher.
    const focused = list.find(w => w.isFocused);
    const focusedId = focused ? focused.id : 0;
    const occupied = focused && Object.values(wins).some(w => w.workspaceId === focusedId);
    // Only a workspace switch on the same monitor counts: moving the pointer
    // to another monitor also changes the focused workspace in Hyprland.
    const sameOutput = focusedOutputName === _lastFocusedOutput;
    if (launcherOnEmptyWorkspace && _lastFocusedWorkspace && sameOutput && focusedId !== _lastFocusedWorkspace
        && focused && !occupied && !dragOrigin) {
      _workspaceLauncherOpen = true;
      Quickshell.execDetached([_bin + "pond-launcher", "open"]);
    } else if (_workspaceLauncherOpen && occupied) {
      _workspaceLauncherOpen = false;
      Quickshell.execDetached([_bin + "pond-launcher", "close"]);
    }
    _lastFocusedWorkspace = focusedId;
    _lastFocusedOutput = focusedOutputName;
    _recompute();
  }

  function appMatches(appId, appName, desktopEntry) {
    function normalize(value) {
      return String(value || "").toLowerCase().replace(/\.desktop$/, "").replace(/[^a-z0-9]+/g, "");
    }
    const wanted = desktopEntry || appName;
    if (!appId || !wanted) return false;
    const entry = DesktopEntries.heuristicLookup(appId);
    const target = DesktopEntries.heuristicLookup(wanted);
    if (entry && target) return entry.id === target.id;
    return [appId, entry?.id, entry?.name].some(value => normalize(value) === normalize(wanted));
  }

  function focusApp(appName, desktopEntry) {
    const window = Object.values(_windows).find(w => appMatches(w.appId, appName, desktopEntry));
    if (window) focusWindow(window.id);
    return !!window;
  }

  property var _agents: ({})

  IpcHandler {
    target: "agents"
    function status(pid: int, state: string, time: real): void {
      const old = root._agents[pid] || {};
      if (old.time > time)
        return;
      root._agents[pid] = { state: state, time: time };
      root._recompute();
    }
  }

  function _appInfo(appId) {
    if (_appInfoCache[appId])
      return _appInfoCache[appId];
    const lower = appId.toLowerCase();
    const entry = appId && (DesktopEntries.heuristicLookup(appId)
           || DesktopEntries.byId(appId)
           || DesktopEntries.byId(lower)
           || DesktopEntries.heuristicLookup(lower));
    const iconName = entry?.icon || lower;
    const info = {
      iconName: iconName,
      iconSource: entry && !Quickshell.hasThemeIcon(iconName) && _hicolorIcon(iconName)
          || Quickshell.iconPath(iconName, "application-x-executable")
    };
    if (entry)
      _appInfoCache[appId] = info;
    return info;
  }

  function _hicolorIcon(name) {
    const dataHome = Quickshell.env("XDG_DATA_HOME") || Quickshell.env("HOME") + "/.local/share";
    const dataDirs = (Quickshell.env("XDG_DATA_DIRS") || "/usr/local/share:/usr/share").split(":");
    for (const dir of [dataHome, ...dataDirs]) {
      for (const size of ["scalable", "512x512", "256x256", "128x128", "64x64", "48x48"]) {
        const path = dir + "/icons/hicolor/" + size + "/apps/" + name
            + (size === "scalable" ? ".svg" : ".png");
        if (Quickshell.iconPath(path, true))
          return "file://" + path;
      }
    }
    return "";
  }

  function _wsIdxOf(wsId) {
    for (const ws of workspaces)
      if (ws.id === wsId) return ws.idx;
    return 999;
  }

  function _layoutPos(w) {
    return w.layout && w.layout.pos_in_scrolling_layout
      ? w.layout.pos_in_scrolling_layout : [999, 999];
  }

  function _compareWindows(a, b) {
    const ws = _wsIdxOf(a.workspaceId) - _wsIdxOf(b.workspaceId);
    if (ws !== 0) return ws;
    const ap = _layoutPos(a), bp = _layoutPos(b);
    if (ap[0] !== bp[0]) return ap[0] - bp[0];
    if (ap[1] !== bp[1]) return ap[1] - bp[1];
    return a.id - b.id;
  }

  function _recompute() {
    // The drag's source delegate and drop slots must survive live window moves.
    if (dragOrigin) return;
    // Annotate workspace occupancy for the sidebar.
    const occupied = {};
    for (const id in _windows) {
        occupied[_windows[id].workspaceId] = true;
    }
    let changed = false;
    const anno = workspaces.map(w => {
      const has = !!occupied[w.id];
      if (has !== w.hasWindows) changed = true;
      return Object.assign({}, w, { hasWindows: has });
    });
    if (changed) workspaces = anno;

    const list = [];
    for (const id in _windows) {
        list.push(_windows[id]);
    }
    list.sort(_compareWindows);

    const windowsByWorkspace = {};
    for (const w of list) {
      if (!windowsByWorkspace[w.workspaceId])
        windowsByWorkspace[w.workspaceId] = [];
      windowsByWorkspace[w.workspaceId].push(w);
    }

    // Hyprland: every workspace gets a row. The first empty one per output keeps
    // the always-visible "+" when that output has no windows at all.
    const byOutput = {};
    const creationRows = {};
    for (const ws of anno) {
      const outputName = ws.output || "";
      if (!byOutput[outputName])
        byOutput[outputName] = [];
      byOutput[outputName].push(ws);
    }
    for (const outputName in byOutput) {
      const outputWorkspaces = byOutput[outputName];
      const empty = outputWorkspaces.find(ws => !ws.hasWindows && (ws.isActive || ws.isFocused))
          || outputWorkspaces.find(ws => !ws.hasWindows);
      if (empty) creationRows[empty.id] = true;
    }

    const rows = [];
    const rowOrdinals = {};
    for (const ws of anno) {
      const wsWindows = windowsByWorkspace[ws.id] || [];
      const windowRecords = [];

      for (const w of wsWindows) {
        const info = _appInfo(w.appId);
        const agent = _agents[w.pid];
        const dotState = !agent?.state ? "" : agent.state === "blocked" ? "attention"
            : agent.state === "working" || agent.state === "unread" ? agent.state : "read";
        windowRecords.push({
          winId: w.id,
          iconName: info.iconName,
          iconSource: dotState ? "" : info.iconSource,
          dotState: dotState,
          loaderVariant: w.id % 4 + 1
        });
      }

      const outputName = ws.output || "";
      const rowOrdinal = rowOrdinals[outputName] || 0;
      rowOrdinals[outputName] = rowOrdinal + 1;

      rows.push({
        workspaceId: ws.id,
        outputName: outputName,
        isActive: !!ws.isActive,
        isCreationRow: !!creationRows[ws.id],
        outputHasWindows: byOutput[outputName].some(workspace => workspace.hasWindows),
        activeWindowId: ws.activeWindowId ?? -1,
        windowsJson: JSON.stringify(windowRecords),
        sidebarRowOrdinal: rowOrdinal,
        // Every row is numbered; the label is Hyprland's own id, or the
        // initial of a named workspace.
        sidebarWorkspaceNumber: rowOrdinal + 1,
        sidebarWorkspaceLabel: ws.id > 0 ? String(ws.id) : ws.name.charAt(0).toUpperCase()
      });
    }

    _syncModel(workspaceRows, rows, "workspaceId");
  }

  function _syncModel(model, desired, identityKey) {
    for (let i = 0; i < desired.length; i++) {
      const d = desired[i];
      let j = -1;
      for (let s = i; s < model.count; s++) {
        if (model.get(s)[identityKey] === d[identityKey]) { j = s; break; }
      }
      if (j === -1) {
        model.insert(i, d);
        continue;
      }
      if (j !== i)
        model.move(j, i, 1);
      const cur = model.get(i);
      for (const key of Object.keys(d))
        if (cur[key] !== d[key])
          model.setProperty(i, key, d[key]);
    }
    while (model.count > desired.length)
      model.remove(model.count - 1);
  }
}
