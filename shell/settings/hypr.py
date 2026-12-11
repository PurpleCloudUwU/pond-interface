#!/usr/bin/env python3
"""Hyprland backend for Pond's settings helpers.

Pond keeps its own settings in ~/.config/pond-interface/hyprland.json and renders
them to ~/.config/hypr/config/pond.lua, which hyprland.lua requires last. The
user's own Hyprland files are never rewritten.
"""
import fcntl
import itertools
import json
import os
from pathlib import Path
import subprocess
import tempfile

HOME = Path.home()
CONFIG = Path(os.environ.get('XDG_CONFIG_HOME', HOME / '.config'))
STATE = CONFIG / 'pond-interface/hyprland.json'
LUA = CONFIG / 'hypr/config/pond.lua'
ROOT = Path(__file__).resolve().parents[2]
BIN = ROOT / 'bin'

TRANSFORMS = ['Normal', '90', '180', '270', 'Flipped', 'Flipped90', 'Flipped180', 'Flipped270']

# Pond shell shortcuts. 'id' is stable; 'keys' uses Pond's notation (Mod, Ctrl, Shift, Alt).
BINDS = [
    {'id': 'launcher', 'section': 'Shell', 'label': 'Open Launcher', 'keys': 'Mod+Space',
     'cmd': f'{BIN}/pond-launcher', 'listed': True},
    {'id': 'clipboard', 'section': 'Shell', 'label': 'Open Clipboard History', 'keys': 'Mod+V',
     'cmd': f'{BIN}/pond-clipboard', 'listed': True},
    {'id': 'keyboard', 'section': 'Shell', 'label': 'Switch Keyboard Language', 'keys': 'Mod+K',
     'cmd': 'hyprctl switchxkblayout all next', 'listed': True},
    {'id': 'lock', 'section': 'Shell', 'label': 'Lock Screen', 'keys': 'Mod+L',
     'cmd': f'{BIN}/pond-lock', 'listed': True},
    {'id': 'sidebar', 'section': 'Shell', 'label': 'Expand/Collapse Sidebar', 'keys': 'Mod+B',
     'cmd': 'qs -c pond-shell ipc call sidebar toggle', 'listed': True},
    {'id': 'settings', 'section': 'Shell', 'label': 'Toggle Settings', 'keys': 'Mod+Comma',
     'cmd': 'qs -c pond-shell ipc call settings toggle', 'listed': True},
    {'id': 'settings-alt', 'section': 'Shell', 'label': 'Toggle Settings (alternative)', 'keys': 'Mod+Z',
     'cmd': 'qs -c pond-shell ipc call settings toggle', 'listed': False},
    {'id': 'wallpaper', 'section': 'Shell', 'label': 'Open Appearance Settings', 'keys': 'Mod+Shift+W',
     'cmd': 'qs -c pond-shell ipc call settings open appearance', 'listed': True},
    {'id': 'screenshot', 'section': 'Screenshots', 'label': 'Screenshot (Region)', 'keys': 'Print',
     'cmd': f'{BIN}/pond-screenshot region', 'listed': True},
    {'id': 'screenshot-mod', 'section': 'Screenshots', 'label': 'Screenshot', 'keys': 'Mod+S',
     'cmd': f'{BIN}/pond-screenshot region', 'listed': True},
    {'id': 'screenshot-shift', 'section': 'Screenshots', 'label': 'Screenshot (alternative)', 'keys': 'Mod+Shift+S',
     'cmd': f'{BIN}/pond-screenshot region', 'listed': False},
    {'id': 'screenshot-full', 'section': 'Screenshots', 'label': 'Screenshot (Screen)', 'keys': 'Mod+Print',
     'cmd': f'{BIN}/pond-screenshot output', 'listed': True},
    # Pond's window keybinds (Niri's scrolling-layout column actions left out).
    {'id': 'close', 'section': 'Window Movement and Focus', 'keys': 'Mod+Q', 'dsp': 'hl.dsp.window.close()', 'label': 'Close Window', 'listed': True},
    {'id': 'focus-left', 'section': 'Window Movement and Focus', 'keys': 'Mod+Left', 'dsp': "hl.dsp.focus({ direction = 'left' })"},
    {'id': 'move-left', 'section': 'Window Movement and Focus', 'keys': 'Mod+Ctrl+Left', 'dsp': "hl.dsp.window.move({ direction = 'l' })"},
    {'id': 'focus-monitor-left', 'section': 'Window Movement and Focus', 'keys': 'Mod+Shift+Left', 'dsp': "hl.dsp.focus({ monitor = 'l' })"},
    {'id': 'move-monitor-left', 'section': 'Window Movement and Focus', 'keys': 'Mod+Shift+Ctrl+Left', 'dsp': "hl.dsp.window.move({ monitor = 'l' })"},
    {'id': 'focus-right', 'section': 'Window Movement and Focus', 'keys': 'Mod+Right', 'dsp': "hl.dsp.focus({ direction = 'right' })"},
    {'id': 'move-right', 'section': 'Window Movement and Focus', 'keys': 'Mod+Ctrl+Right', 'dsp': "hl.dsp.window.move({ direction = 'r' })"},
    {'id': 'focus-monitor-right', 'section': 'Window Movement and Focus', 'keys': 'Mod+Shift+Right', 'dsp': "hl.dsp.focus({ monitor = 'r' })"},
    {'id': 'move-monitor-right', 'section': 'Window Movement and Focus', 'keys': 'Mod+Shift+Ctrl+Right', 'dsp': "hl.dsp.window.move({ monitor = 'r' })"},
    {'id': 'focus-up', 'section': 'Window Movement and Focus', 'keys': 'Mod+Up', 'dsp': "hl.dsp.focus({ direction = 'up' })"},
    {'id': 'move-up', 'section': 'Window Movement and Focus', 'keys': 'Mod+Ctrl+Up', 'dsp': "hl.dsp.window.move({ direction = 'u' })"},
    {'id': 'focus-monitor-up', 'section': 'Window Movement and Focus', 'keys': 'Mod+Shift+Up', 'dsp': "hl.dsp.focus({ monitor = 'u' })"},
    {'id': 'move-monitor-up', 'section': 'Window Movement and Focus', 'keys': 'Mod+Shift+Ctrl+Up', 'dsp': "hl.dsp.window.move({ monitor = 'u' })"},
    {'id': 'focus-down', 'section': 'Window Movement and Focus', 'keys': 'Mod+Down', 'dsp': "hl.dsp.focus({ direction = 'down' })"},
    {'id': 'move-down', 'section': 'Window Movement and Focus', 'keys': 'Mod+Ctrl+Down', 'dsp': "hl.dsp.window.move({ direction = 'd' })"},
    {'id': 'focus-monitor-down', 'section': 'Window Movement and Focus', 'keys': 'Mod+Shift+Down', 'dsp': "hl.dsp.focus({ monitor = 'd' })"},
    {'id': 'move-monitor-down', 'section': 'Window Movement and Focus', 'keys': 'Mod+Shift+Ctrl+Down', 'dsp': "hl.dsp.window.move({ monitor = 'd' })"},
    {'id': 'ws-next', 'section': 'Workspace Switching', 'keys': 'Mod+mouse_down', 'dsp': "hl.dsp.focus({ workspace = 'm+1' })"},
    {'id': 'ws-prev', 'section': 'Workspace Switching', 'keys': 'Mod+mouse_up', 'dsp': "hl.dsp.focus({ workspace = 'm-1' })"},
    {'id': 'move-ws-next', 'section': 'Workspace Switching', 'keys': 'Mod+Ctrl+mouse_down', 'dsp': "hl.dsp.window.move({ workspace = 'm+1' })"},
    {'id': 'move-ws-prev', 'section': 'Workspace Switching', 'keys': 'Mod+Ctrl+mouse_up', 'dsp': "hl.dsp.window.move({ workspace = 'm-1' })"},
    {'id': 'ws-1', 'section': 'Workspace Switching', 'keys': 'Mod+code:10', 'dsp': "hl.dsp.focus({ workspace = '1' })"},
    {'id': 'move-ws-1', 'section': 'Workspace Switching', 'keys': 'Mod+Ctrl+code:10', 'dsp': "hl.dsp.window.move({ workspace = '1' })"},
    {'id': 'ws-2', 'section': 'Workspace Switching', 'keys': 'Mod+code:11', 'dsp': "hl.dsp.focus({ workspace = '2' })"},
    {'id': 'move-ws-2', 'section': 'Workspace Switching', 'keys': 'Mod+Ctrl+code:11', 'dsp': "hl.dsp.window.move({ workspace = '2' })"},
    {'id': 'ws-3', 'section': 'Workspace Switching', 'keys': 'Mod+code:12', 'dsp': "hl.dsp.focus({ workspace = '3' })"},
    {'id': 'move-ws-3', 'section': 'Workspace Switching', 'keys': 'Mod+Ctrl+code:12', 'dsp': "hl.dsp.window.move({ workspace = '3' })"},
    {'id': 'ws-4', 'section': 'Workspace Switching', 'keys': 'Mod+code:13', 'dsp': "hl.dsp.focus({ workspace = '4' })"},
    {'id': 'move-ws-4', 'section': 'Workspace Switching', 'keys': 'Mod+Ctrl+code:13', 'dsp': "hl.dsp.window.move({ workspace = '4' })"},
    {'id': 'ws-5', 'section': 'Workspace Switching', 'keys': 'Mod+code:14', 'dsp': "hl.dsp.focus({ workspace = '5' })"},
    {'id': 'move-ws-5', 'section': 'Workspace Switching', 'keys': 'Mod+Ctrl+code:14', 'dsp': "hl.dsp.window.move({ workspace = '5' })"},
    {'id': 'ws-6', 'section': 'Workspace Switching', 'keys': 'Mod+code:15', 'dsp': "hl.dsp.focus({ workspace = '6' })"},
    {'id': 'move-ws-6', 'section': 'Workspace Switching', 'keys': 'Mod+Ctrl+code:15', 'dsp': "hl.dsp.window.move({ workspace = '6' })"},
    {'id': 'ws-7', 'section': 'Workspace Switching', 'keys': 'Mod+code:16', 'dsp': "hl.dsp.focus({ workspace = '7' })"},
    {'id': 'move-ws-7', 'section': 'Workspace Switching', 'keys': 'Mod+Ctrl+code:16', 'dsp': "hl.dsp.window.move({ workspace = '7' })"},
    {'id': 'ws-8', 'section': 'Workspace Switching', 'keys': 'Mod+code:17', 'dsp': "hl.dsp.focus({ workspace = '8' })"},
    {'id': 'move-ws-8', 'section': 'Workspace Switching', 'keys': 'Mod+Ctrl+code:17', 'dsp': "hl.dsp.window.move({ workspace = '8' })"},
    {'id': 'ws-9', 'section': 'Workspace Switching', 'keys': 'Mod+code:18', 'dsp': "hl.dsp.focus({ workspace = '9' })"},
    {'id': 'move-ws-9', 'section': 'Workspace Switching', 'keys': 'Mod+Ctrl+code:18', 'dsp': "hl.dsp.window.move({ workspace = '9' })"},
    {'id': 'ws-previous', 'section': 'Workspace Switching', 'keys': 'Mod+Tab', 'dsp': "hl.dsp.focus({ workspace = 'previous' })", 'label': 'Previous Workspace', 'listed': True},
    {'id': 'float', 'section': 'Modes', 'keys': 'Mod+T', 'dsp': "hl.dsp.window.float({ action = 'toggle' })", 'label': 'Toggle Floating', 'listed': True},
    {'id': 'fullscreen', 'section': 'Modes', 'keys': 'Mod+F', 'dsp': 'hl.dsp.window.fullscreen()', 'label': 'Fullscreen', 'listed': True},
    {'id': 'quit', 'section': 'Exit / Power', 'keys': 'Ctrl+Alt+Delete', 'dsp': 'hl.dsp.exit()', 'label': 'Quit Hyprland', 'listed': True},
    {'id': 'monitors-off', 'section': 'Exit / Power', 'keys': 'Mod+Shift+P', 'dsp': "hl.dsp.dpms({ action = 'off' })", 'label': 'Turn Off Screens', 'listed': True},
    {'id': 'volume-up', 'section': 'Media', 'keys': 'XF86AudioRaiseVolume', 'opts': 'locked = true, repeating = true',
     'cmd': 'qs -c pond-shell ipc call volume increase'},
    {'id': 'volume-down', 'section': 'Media', 'keys': 'XF86AudioLowerVolume', 'opts': 'locked = true, repeating = true',
     'cmd': 'qs -c pond-shell ipc call volume decrease'},
    {'id': 'mute', 'section': 'Media', 'keys': 'XF86AudioMute', 'opts': 'locked = true',
     'cmd': 'qs -c pond-shell ipc call volume muteOutput'},
    {'id': 'mic-mute', 'section': 'Media', 'keys': 'XF86AudioMicMute', 'opts': 'locked = true',
     'cmd': 'qs -c pond-shell ipc call volume muteInput'},
    {'id': 'play', 'section': 'Media', 'keys': 'XF86AudioPlay', 'opts': 'locked = true',
     'cmd': 'qs -c pond-shell ipc call media playPause'},
    {'id': 'pause', 'section': 'Media', 'keys': 'XF86AudioPause', 'opts': 'locked = true',
     'cmd': 'qs -c pond-shell ipc call media playPause'},
    {'id': 'next', 'section': 'Media', 'keys': 'XF86AudioNext', 'opts': 'locked = true',
     'cmd': 'qs -c pond-shell ipc call media next'},
    {'id': 'previous', 'section': 'Media', 'keys': 'XF86AudioPrev', 'opts': 'locked = true',
     'cmd': 'qs -c pond-shell ipc call media previous'},
    {'id': 'brightness-up', 'section': 'Media', 'keys': 'XF86MonBrightnessUp', 'opts': 'locked = true, repeating = true',
     'cmd': 'qs -c pond-shell ipc call brightness increase'},
    {'id': 'brightness-down', 'section': 'Media', 'keys': 'XF86MonBrightnessDown', 'opts': 'locked = true, repeating = true',
     'cmd': 'qs -c pond-shell ipc call brightness decrease'},
]

# Shortcuts in the stock config that call the Noctalia shell Pond replaces.
RETIRED = ['SUPER + X', 'SUPER + period', 'SUPER + ALT + C', 'SUPER + A', 'SUPER + Tab']

HYPR_MODS = {'mod': 'SUPER', 'super': 'SUPER', 'ctrl': 'CONTROL', 'control': 'CONTROL',
             'shift': 'SHIFT', 'alt': 'ALT'}


def run(*args, timeout=15):
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if p.returncode or p.stdout.startswith('Error'):
        raise RuntimeError(p.stderr.strip() or p.stdout.strip() or f'{args[0]} failed')
    return p.stdout


def hyprctl_json(*args):
    return json.loads(run('hyprctl', '-j', *args))


def atomic_write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        file.write(text)
    try:
        if path.exists():
            temporary.chmod(path.stat().st_mode)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def load_state():
    try:
        state = json.loads(STATE.read_text())
    except (FileNotFoundError, ValueError):
        state = {}
    for key in ('input', 'monitors', 'binds'):
        state.setdefault(key, {})
    state.setdefault('primary', '')
    return state


def save_state(state):
    atomic_write(STATE, json.dumps(state, indent=2) + '\n')


class Locked:
    """Serialise read-modify-write cycles of the Pond state."""
    def __enter__(self):
        STATE.parent.mkdir(parents=True, exist_ok=True)
        self.file = (STATE.parent / '.hyprland.lock').open('w')
        fcntl.flock(self.file, fcntl.LOCK_EX)
        return self

    def __exit__(self, *_):
        self.file.close()


# ── Keys ──────────────────────────────────────────────────────────────────────

def hypr_key(combo):
    *mods, key = combo.split('+')
    return ' + '.join([HYPR_MODS.get(m.lower(), m.upper()) for m in mods] + [key])


def bind_keys(state, bind):
    value = state['binds'].get(bind['id'], bind['keys'])
    return value or ''


def lua_string(value):
    return json.dumps(str(value))


# ── Rendering ────────────────────────────────────────────────────────────────

def render(state=None):
    state = load_state() if state is None else state
    out = ['-- Generated by Pond Interface (shell/settings/hypr.py). Do not edit:',
           '-- change these settings in Pond, or remove require("config.pond") from',
           '-- hyprland.lua to go back to the previous setup.', '']

    out.append('hl.env("XCURSOR_THEME", "capitaine-cursors")')
    out.append('hl.env("XCURSOR_SIZE", "24")')
    out.append('hl.on("hyprland.start", function ()')
    out.append('    hl.exec_cmd("hyprctl setcursor capitaine-cursors 24")')
    out.append(f'    hl.exec_cmd({lua_string(BIN / "pond-session")})')
    out.append('end)')
    out.append('')

    # Window look from Pond's Niri layout: thin grey focus ring, 10px gutters, 12px corners.
    out += ['hl.config({',
            '    general = {',
            '        gaps_in = 5,',
            '        gaps_out = 10,',
            '        border_size = 2,',
            '        col = {',
            '            active_border = "rgba(8a8a8a99)",',
            '            inactive_border = "rgba(50505055)",',
            '        },',
            '    },',
            '    group = {',
            '        col = {',
            '            border_active = "rgba(8a8a8a99)",',
            '            border_inactive = "rgba(50505055)",',
            '            border_locked_active = "rgba(b0b0b0aa)",',
            '            border_locked_inactive = "rgba(50505055)",',
            '        },',
            '        groupbar = {',
            '            col = {',
            '                active = "rgba(8a8a8a99)",',
            '                inactive = "rgba(50505055)",',
            '                locked_active = "rgba(b0b0b0aa)",',
            '                locked_inactive = "rgba(50505055)",',
            '            },',
            '        },',
            '    },',
            '    decoration = {',
            '        rounding = 12,',
            '    },',
            '})', '']

    inp = state['input']
    if inp:
        fields = []
        for key in ('kb_layout', 'kb_variant'):
            if key in inp: fields.append(f'        {key} = {lua_string(inp[key])},')
        for key in ('sensitivity', 'scroll_factor'):
            if key in inp: fields.append(f'        {key} = {float(inp[key])},')
        if 'accel_profile' in inp: fields.append(f'        accel_profile = {lua_string(inp["accel_profile"])},')
        if 'natural_scroll' in inp: fields.append(f'        natural_scroll = {str(bool(inp["natural_scroll"])).lower()},')
        if 'touchpad_natural_scroll' in inp:
            fields.append(f'        touchpad = {{ natural_scroll = {str(bool(inp["touchpad_natural_scroll"])).lower()} }},')
        out += ['hl.config({', '    input = {', *fields, '    },', '})', '']

    for name, m in sorted(state['monitors'].items()):
        out += ['hl.monitor({',
                f'    output    = {lua_string(name)},',
                f'    mode      = {lua_string(m["mode"])},',
                f'    position  = {lua_string(m["position"])},',
                f'    scale     = {lua_string(m["scale"])},',
                f'    transform = {int(m.get("transform", 0))},',
                f'    vrr       = {int(m.get("vrr", 0))},',
                '})']
    if state['monitors']: out.append('')

    out.append('local function pond_bind(keys, cmd, opts)')
    out.append('    pcall(hl.unbind, keys)')
    out.append('    hl.bind(keys, hl.dsp.exec_cmd(cmd), opts)')
    out.append('end')
    out.append('local function pond_bind_dsp(keys, dispatcher, opts)')
    out.append('    pcall(hl.unbind, keys)')
    out.append('    hl.bind(keys, dispatcher, opts)')
    out.append('end')
    for keys in RETIRED:
        out.append(f'pcall(hl.unbind, {lua_string(keys)})')
    for bind in BINDS:
        keys = bind_keys(state, bind)
        if not keys: continue
        opts = '{ ' + bind['opts'] + ' }' if bind.get('opts') else 'nil'
        # hl.unbind matches the modifier order literally; clear every spelling.
        *mods, key = hypr_key(keys).split(' + ')
        for order in sorted(set(itertools.permutations(mods)) - {tuple(mods)}):
            out.append(f'pcall(hl.unbind, {lua_string(" + ".join([*order, key]))})')
        if 'dsp' in bind:
            out.append(f'pond_bind_dsp({lua_string(hypr_key(keys))}, {bind["dsp"]}, {opts})')
        else:
            out.append(f'pond_bind({lua_string(hypr_key(keys))}, {lua_string(bind["cmd"])}, {opts})')
    out.append('')

    atomic_write(LUA, '\n'.join(out))


def reload():
    run('hyprctl', 'reload', 'config-only')
    errors = run('hyprctl', 'configerrors').strip()
    if errors and errors != 'ok' and 'no errors' not in errors.lower():
        raise RuntimeError('Hyprland config error: ' + errors.splitlines()[0])


def apply(state):
    """Save, render and reload; restore the previous state if Hyprland rejects it."""
    previous = load_state()
    save_state(state)
    render(state)
    try:
        reload()
    except Exception:
        save_state(previous)
        render(previous)
        try: reload()
        except Exception: pass
        raise


# ── Monitors (as Niri-shaped output dicts, so Pond's display logic stays intact) ──

def outputs():
    result = {}
    for m in hyprctl_json('monitors', 'all'):
        if m.get('disabled'):
            continue
        modes = []
        for text in m.get('availableModes', []):
            size, rate = text.removesuffix('Hz').split('@')
            w, h = map(int, size.split('x'))
            modes.append({'width': w, 'height': h, 'refresh_rate': round(float(rate) * 1000)})
        current = {'width': m['width'], 'height': m['height'], 'refresh_rate': round(m['refreshRate'] * 1000)}
        index = min(range(len(modes)), key=lambda i: (modes[i]['width'] != current['width'],
                    modes[i]['height'] != current['height'],
                    abs(modes[i]['refresh_rate'] - current['refresh_rate']))) if modes else None
        if index is None or (modes[index]['width'], modes[index]['height']) != (current['width'], current['height']) \
                or abs(modes[index]['refresh_rate'] - current['refresh_rate']) > 500:
            modes.append(current)
            index = len(modes) - 1
        transform = TRANSFORMS[int(m.get('transform', 0)) % 8]
        w, h = m['width'] / m['scale'], m['height'] / m['scale']
        if transform in ('90', '270', 'Flipped90', 'Flipped270'): w, h = h, w
        result[m['name']] = {
            'name': m['name'], 'make': m.get('make'), 'model': m.get('model'), 'serial': m.get('serial'),
            'modes': modes, 'current_mode': index, 'is_custom_mode': False,
            'vrr_supported': bool(m.get('hardwareDetails', {}).get('vrrCapable', True)),
            'vrr_enabled': bool(m.get('vrr')),
            'logical': {'x': m['x'], 'y': m['y'], 'width': int(w), 'height': int(h),
                        'scale': round(m['scale'], 4), 'transform': transform},
        }
    return result


def monitor_entry(m):
    mode = m['modes'][m['current_mode']]
    return {'mode': f'{mode["width"]}x{mode["height"]}@{mode["refresh_rate"] / 1000:.3f}',
            'position': f'{m["logical"]["x"]}x{m["logical"]["y"]}',
            'scale': f'{m["logical"]["scale"]:g}',
            'transform': TRANSFORMS.index(m['logical']['transform']),
            'vrr': 1 if m.get('vrr_enabled') else 0}


# ── Keyboard ─────────────────────────────────────────────────────────────────

def main_keyboard():
    keyboards = hyprctl_json('devices').get('keyboards', [])
    return next((k for k in keyboards if k.get('main')), keyboards[0] if keyboards else None)


def keyboard():
    """Niri-compatible {'names': [...], 'current_idx': n} from Hyprland."""
    import sys
    system = str(Path(__file__).resolve().parent / 'system')
    if system not in sys.path: sys.path.insert(0, system)
    from control import layouts  # local import: control imports this module
    k = main_keyboard()
    if not k: return {'names': [], 'current_idx': 0}
    labels = {item['id']: item['label'] for item in layouts()}
    layout_ids = [v.strip() for v in (k.get('layout') or 'us').split(',')]
    variants = [v.strip() for v in (k.get('variant') or '').split(',')]
    names = []
    for i, layout in enumerate(layout_ids):
        variant = variants[i] if i < len(variants) else ''
        identifier = f'{layout}({variant})' if variant else layout
        names.append(labels.get(identifier, labels.get(layout, identifier)))
    current = names.index(k.get('active_keymap')) if k.get('active_keymap') in names else 0
    current = k.get('active_layout_index', current) if isinstance(k.get('active_layout_index'), int) else current
    return {'names': names, 'current_idx': max(0, min(current, len(names) - 1))}


if __name__ == '__main__':
    import sys
    if sys.argv[1:] == ['render']:
        render()
    elif sys.argv[1:] == ['keyboard']:
        print(json.dumps(keyboard()))
    else:
        raise SystemExit('usage: hypr.py render|keyboard')
