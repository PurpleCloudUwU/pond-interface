#!/usr/bin/env python3
"""Display settings (Hyprland port): advertised modes, persistent changes and draft layouts.

No custom modes. Validate under a lock, atomically save, reload and verify.
A failed transaction restores both the saved configuration and live outputs.
"""
import copy
import fcntl
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hypr

SCALES = (0.25, 0.5, 0.75, 1, 1.25, 1.5, 1.75, 2)
TRANSFORMS = {
    'Normal': 'normal', '90': '90', '180': '180', '270': '270',
    'Flipped': 'flipped', 'Flipped90': 'flipped-90',
    'Flipped180': 'flipped-180', 'Flipped270': 'flipped-270',
}


def run(*args):
    p = subprocess.run(args, capture_output=True, text=True, timeout=15)
    if p.returncode:
        raise RuntimeError(p.stderr.strip() or p.stdout.strip() or 'Display command failed')
    return p.stdout


def outputs():
    return hypr.outputs()


def mode_id(m):
    return f'{m["width"]}x{m["height"]}@{m["refresh_rate"] / 1000:.3f}'


def current_mode(m):
    return m['modes'][m['current_mode']]


def advertised_modes(m):
    return [(i, mode) for i, mode in enumerate(m['modes'])
            if not (m.get('is_custom_mode') and i == m['current_mode'])]


def logical_size(m):
    mode, logical = current_mode(m), m['logical']
    w, h = mode['width'] / logical['scale'], mode['height'] / logical['scale']
    if str(logical['transform']).lower() in ('90', '270', 'flipped90', 'flipped270'): w, h = h, w
    return w, h


def rotated_transform(transform, direction):
    rotations = ('Flipped', 'Flipped90', 'Flipped180', 'Flipped270') if transform.startswith('Flipped') else ('Normal', '90', '180', '270')
    step = {'clockwise': -1, 'counterclockwise': 1}[direction]
    return rotations[(rotations.index(transform) + step) % 4]


def placement(m):
    # IPC sizes truncate fractions; placement must cover the entire output.
    w, h = map(math.ceil, logical_size(m))
    return dict(m['logical'], width=w, height=h)


def identity(m):
    return ' '.join(m.get(k) or 'Unknown' for k in ('make', 'model', 'serial'))


def geometry(data):
    return [{"name": k, "identity": identity(v), **placement(v)} for k, v in sorted(data.items())]


def primary(data):
    saved = hypr.load_state().get('primary', '')
    if saved in data: return saved
    try: focused = next(m['name'] for m in hypr.hyprctl_json('monitors') if m.get('focused'))
    except (StopIteration, RuntimeError, ValueError): focused = ''
    # Without a saved choice, prefer the largest, fastest display.
    def rank(name):
        mode = current_mode(data[name])
        return (-mode['width'] * mode['height'], -mode['refresh_rate'], name != focused, name)
    return min(data, key=rank, default='')


def status(data=None):
    data = outputs() if data is None else data
    monitors = []
    for name, monitor in sorted(data.items()):
        mode = current_mode(monitor)
        modes = [m for _, m in advertised_modes(monitor)]
        resolutions = sorted({(m['width'], m['height']) for m in modes},
                             key=lambda s: (-s[0] * s[1], -s[0]))
        rates = sorted({m['refresh_rate'] for m in modes
                        if (m['width'], m['height']) == (mode['width'], mode['height'])}, reverse=True)
        # Fractional scaling is a compositor capability, not an EDID mode list.
        scales = sorted(set(SCALES) | {monitor['logical']['scale']})
        label = 'Built-in' if name.startswith(('eDP-', 'LVDS-', 'DSI-', 'DPI-')) else monitor.get('model') or monitor.get('make') or name
        monitors.append(dict(name=name, label=label,
            identity=identity(monitor), logical=placement(monitor), mode=mode_id(mode),
            width=mode['width'], height=mode['height'], refresh=mode['refresh_rate'],
            scale=monitor['logical']['scale'], scales=scales,
            resolutions=[dict(label=f'{w} x {h}', value=f'{w}x{h}') for w, h in resolutions],
            rates=[dict(label=f'{rate / 1000:.3f}'.rstrip('0').rstrip('.') + ' Hz', value=str(rate)) for rate in rates],
            vrrSupported=bool(monitor.get('vrr_supported')), vrrEnabled=bool(monitor.get('vrr_enabled'))))
    labels = [m['label'] for m in monitors]
    for m in monitors:
        if labels.count(m['label']) > 1: m['label'] += ' (' + m['name'] + ')'
    return dict(monitors=monitors, geometry=geometry(data), primary=primary(data))


def overlaps(a, b):
    return (a['x'] < b['x'] + b['width'] and b['x'] < a['x'] + a['width']
            and a['y'] < b['y'] + b['height'] and b['y'] < a['y'] + a['height'])


def adjacent(a, b):
    return (((a['x'] + a['width'] == b['x'] or b['x'] + b['width'] == a['x'])
             and min(a['y'] + a['height'], b['y'] + b['height']) > max(a['y'], b['y']))
            or ((a['y'] + a['height'] == b['y'] or b['y'] + b['height'] == a['y'])
                and min(a['x'] + a['width'], b['x'] + b['width']) > max(a['x'], b['x'])))


def validate_layout(rects):
    if not rects:
        raise ValueError('No connected displays')
    for i, a in enumerate(rects):
        for k in ('x', 'y', 'width', 'height'):
            if type(a[k]) is not int or abs(a[k]) > 1000000:
                raise ValueError('Invalid display coordinates')
        if a['width'] <= 0 or a['height'] <= 0:
            raise ValueError('Invalid display size')
        if any(overlaps(a, b) for b in rects[i + 1:]):
            raise ValueError('Displays cannot overlap')
    reached = {0}
    while True:
        more = {i for i, a in enumerate(rects) if any(adjacent(a, rects[j]) for j in reached)} - reached
        if not more:
            break
        reached |= more
    if len(reached) != len(rects):
        raise ValueError('Display edges must touch so the cursor can move between them')


def normalize(rects):
    minx, miny = min(r['x'] for r in rects), min(r['y'] for r in rects)
    return [dict(r, x=r['x'] - minx, y=r['y'] - miny) for r in rects]


def reflow(before, after):
    """Keep edge relationships when mode, scale or rotation changes display sizes."""
    old = {r['name']: r for r in geometry(before)}
    pending = geometry(after)
    placed = [pending.pop(0)]
    while pending:
        # Prefer a neighbour in the original topology (also handles 3+ outputs).
        pick = next(((i, p) for i, r in enumerate(pending) for p in placed
                     if adjacent(old[r['name']], old[p['name']])), (0, placed[0]))
        i, anchor = pick
        r = pending.pop(i)
        a, b = old[r['name']], old[anchor['name']]
        x, y = anchor['x'] + a['x'] - b['x'], anchor['y'] + a['y'] - b['y']
        if a['x'] == b['x'] + b['width']: x = anchor['x'] + anchor['width']
        elif a['x'] + a['width'] == b['x']: x = anchor['x'] - r['width']
        if a['y'] == b['y'] + b['height']: y = anchor['y'] + anchor['height']
        elif a['y'] + a['height'] == b['y']: y = anchor['y'] - r['height']
        candidates = [dict(r, x=x, y=y)]
        for p in placed:
            cy = max(p['y'] - r['height'] + 1, min(y, p['y'] + p['height'] - 1))
            cx = max(p['x'] - r['width'] + 1, min(x, p['x'] + p['width'] - 1))
            candidates += [dict(r, x=p['x'] - r['width'], y=cy), dict(r, x=p['x'] + p['width'], y=cy),
                           dict(r, x=cx, y=p['y'] - r['height']), dict(r, x=cx, y=p['y'] + p['height'])]
        valid = [c for c in candidates if not any(overlaps(c, p) for p in placed)
                 and any(adjacent(c, p) for p in placed)]
        placed.append(min(valid, key=lambda c: (c['x'] - x)**2 + (c['y'] - y)**2))
    return normalize(placed)


def publish():
    return {}


def same_settings(actual, wanted):
    if set(actual) != set(wanted): return False
    for name, m in wanted.items():
        a = actual[name]
        if identity(a) != identity(m) or mode_id(current_mode(a)) != mode_id(current_mode(m)): return False
        if a.get('vrr_enabled') != m.get('vrr_enabled'): return False
        if any(a['logical'][k] != m['logical'][k] for k in ('x', 'y', 'width', 'height', 'transform')): return False
        if abs(a['logical']['scale'] - m['logical']['scale']) > .01: return False
    return True


def wait_for(wanted):
    for _ in range(40):
        actual = outputs()
        if same_settings(actual, wanted): return actual
        time.sleep(.1)
    raise RuntimeError('Hyprland did not accept the requested display settings')


def save_monitors(data, primary_name=None):
    with hypr.Locked():
        state = hypr.load_state()
        previous = json.loads(json.dumps(state))
        state['monitors'] = {name: hypr.monitor_entry(m) for name, m in data.items()}
        if primary_name is not None: state['primary'] = primary_name
        hypr.save_state(state)
        hypr.render(state)
        hypr.run('hyprctl', 'reload')
    return previous


def restore(previous):
    hypr.save_state(previous)
    hypr.render(previous)
    hypr.run('hyprctl', 'reload')


def apply(action, name='', value='', expected_identity=''):
    lock_path = hypr.STATE.parent / '.pond-display.lock'
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        before = outputs()
        wanted = copy.deepcopy(before)
        changes = {}
        if action == 'arrange':
            request = json.loads(name)
            if request['baseline'] != geometry(before): raise ValueError('Displays changed. Reopen Arrange and try again.')
            positions = request['positions']
            if len(positions) != len(before) or {p['name'] for p in positions} != set(before): raise ValueError('Displays changed. Reopen Arrange and try again.')
            rects = [dict(r, x=next(p['x'] for p in positions if p['name'] == r['name']),
                          y=next(p['y'] for p in positions if p['name'] == r['name'])) for r in geometry(before)]
            rects = normalize(rects)
        else:
            if name not in before: raise ValueError('Display is no longer connected')
            if expected_identity and identity(before[name]) != expected_identity: raise ValueError('The selected display changed. Please select it again.')
            m = wanted[name]
            if action == 'scale':
                scale = float(value)
                if not math.isfinite(scale) or scale not in set(SCALES) | {m['logical']['scale']}: raise ValueError('Unsupported display scale')
                m['logical']['scale'] = scale
                changes[name] = {'scale': f'scale {scale:g}'}
            elif action == 'rotate':
                transform = rotated_transform(m['logical']['transform'], value)
                m['logical']['transform'] = transform
                changes[name] = {'transform': 'transform ' + json.dumps(TRANSFORMS[transform])}
            elif action in ('resolution', 'refresh'):
                mode = current_mode(m)
                candidates = [(i, x) for i, x in advertised_modes(m) if (f'{x["width"]}x{x["height"]}' == value if action == 'resolution'
                              else x['width'] == mode['width'] and x['height'] == mode['height'] and str(x['refresh_rate']) == value)]
                if not candidates: raise ValueError('This display does not advertise that mode')
                index, selected = min(candidates, key=lambda entry: abs(entry[1]['refresh_rate'] - mode['refresh_rate']))
                m['current_mode'] = index
                m['is_custom_mode'] = False
                changes[name] = {'mode': 'mode ' + json.dumps(mode_id(selected)), 'modeline': None}
            elif action == 'vrr':
                if not m.get('vrr_supported') or value not in ('on', 'off'): raise ValueError('Adaptive sync is unavailable on this display')
                m['vrr_enabled'] = value == 'on'
                changes[name] = {'variable-refresh-rate': 'variable-refresh-rate' if value == 'on' else None}
            elif action == 'primary':
                pass
            else: raise ValueError('Unknown display action')
            w, h = map(int, logical_size(m))
            m['logical'].update(width=w, height=h)
            rects = reflow(before, wanted) if action in ('scale', 'resolution', 'rotate') else geometry(before)
        if action not in ('refresh', 'vrr', 'primary'): validate_layout(rects)
        for r in rects:
            wanted[r['name']]['logical'].update(x=r['x'], y=r['y'])
            changes.setdefault(r['name'], {})['position'] = f'position x={r["x"]} y={r["y"]}'
        if geometry(outputs()) != geometry(before): raise ValueError('Displays changed. Please try again.')
        previous = save_monitors(wanted, name if action == 'primary' else None)
        try:
            result = wait_for(wanted) if action != 'primary' else outputs()
            return status(result)
        except Exception as error:
            try:
                restore(previous)
                wait_for(before)
            except Exception as rollback: raise RuntimeError(f'{error}; could not fully restore displays: {rollback}') from error
            raise


def main():
    try:
        action, *args = sys.argv[1:]
        result = status() if action == 'status' else publish() if action == 'publish' else apply(action, *args)
        print(json.dumps(result))
    except Exception as error:
        print(json.dumps({'error': str(error)})); sys.exit(1)


if __name__ == '__main__': main()
