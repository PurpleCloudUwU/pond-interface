# Pond Interface on Hyprland

This branch is an **unofficial** community port of [Pond Interface](https://github.com/bflycomputer/pond-interface)
from Niri to Hyprland. It is not made, supported or endorsed by Butterfly Interaction, Inc.
Please report problems with this port here, not upstream.

## What changed

- `shell/NiriMsg.qml` keeps its name and public API, but talks to Hyprland
  (`Quickshell.Hyprland` events + `hyprctl -j workspaces/clients/monitors`, actions via
  `hyprctl eval`). Sidebar, minimap and notifications work unchanged on top of it.
- Minimap on Hyprland:
  - every real workspace gets a row: numbered ones first, then named ones (shown by name).
    Special/scratchpad workspaces are hidden.
  - dragging a window onto a workspace moves the real window (Hyprland has no overview).
  - workspace drag-to-reorder and column reordering are off: Hyprland workspace ids are
    fixed and there are no scrolling columns.
- `shell/settings/hypr.py`: Pond's settings (displays, keybinds, cursor, appearance) are
  stored in `~/.config/pond-interface/hyprland.json` and rendered to
  `~/.config/hypr/config/pond.lua`. Your own Hyprland files are never rewritten.
- `bin/`: small wrappers (`pond-session`, `pond-lock`, `pond-launcher`, `pond-clipboard`,
  `pond-screenshot`, …) that replace the Niri spawn commands.
- Launcher: Vicinae, with fuzzel as fallback.
- Sidebar: an extra tray card (`shell/tray/`) under the installs card.

## Requirements

- Hyprland with the **Lua config** (tested on 0.57.2). The port uses `hyprctl eval`,
  so a classic `hyprland.conf` setup won't work without changes.
- Quickshell, Qt 6.12+, KF6 NetworkManagerQt, and the same dependencies as upstream Pond Interface.
- Optional: vicinae (or fuzzel), grim, slurp, cliphist, capitaine-cursors.

## Install

```sh
git clone -b hyprland <this repo> ~/.local/share/pond-interface
cd ~/.local/share/pond-interface
cmake -B build && cmake --build build          # native lock screen module (Pond.System)
mkdir -p qml/Pond && cp -r build/Pond/System qml/Pond/System
ln -s ~/.local/share/pond-interface/shell ~/.config/quickshell/pond-shell
```

Run `python3 shell/settings/hypr.py render` once to generate
`~/.config/hypr/config/pond.lua`, then add this near the end of `~/.config/hypr/hyprland.lua`:

```lua
require("config.pond")
```

`pond.lua` starts `bin/pond-session` (launcher daemon + Pond shell) when Hyprland starts.

## Per-machine settings

Put machine-specific values in `~/.config/pond-interface/env` (sourced by `bin/pond-env`):

```sh
POND_LOCK_OUTPUTS=DP-1      # lock screen UI only on these outputs (comma list; empty = all)
POND_LAUNCHER_DELAY=10      # start the Vicinae server late if a monitor comes up slowly
```

## License

Same as upstream: the source code is under the BSD 3-Clause License, see [LICENSE](LICENSE)
(Copyright (c) 2026, Butterfly Interaction Inc.). The changes in this branch are released
under the same license.

Pond Gramercy is licensed to Butterfly Interaction, Inc. by ABC Dinamo. The font files are
not included here and may not be redistributed.
