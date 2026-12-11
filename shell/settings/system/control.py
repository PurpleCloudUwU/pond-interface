#!/usr/bin/env python3
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

from PyQt6.QtCore import QDateTime, QLocale, QTimeZone

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hypr
ENGLISH = QLocale('en_US')


def run(*args, timeout=15):
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if p.returncode: raise RuntimeError(p.stderr.strip() or 'Could not change system settings')
    return p.stdout


def layouts():
    result = {}
    for rules in ('evdev.xml', 'evdev.extras.xml'):
        for layout in ET.parse(f'/usr/share/X11/xkb/rules/{rules}').iterfind('layoutList/layout'):
            name = layout.findtext('configItem/name')
            if name == 'custom': continue
            result.setdefault(name, {'id': name, 'label': layout.findtext('configItem/description'),
                                     'listed': rules == 'evdev.xml'})
            for variant in layout.iterfind('variantList/variant'):
                identifier = f"{name}({variant.findtext('configItem/name')})"
                result[identifier] = {'id': identifier, 'label': variant.findtext('configItem/description')}
    return list(result.values())


def languages(names=()):
    result = [item for item in layouts() if item.get('listed') or item['id'] == 'us(colemak_dh)' or item['label'] in names]
    return sorted(result, key=lambda item: item['label'].casefold())


def keyboard():
    return hypr.keyboard()


def option(name):
    value = hypr.hyprctl_json('getoption', name)
    return next(v for k, v in value.items() if k not in ('option', 'set'))


def zone(identifier, now):
    tz = QTimeZone(identifier.encode())
    offset = tz.offsetFromUtc(now)
    label = tz.displayName(now, QTimeZone.NameType.LongName, ENGLISH)
    return {'id': identifier, 'label': label, 'minutes': offset // 60,
            'offset': f'GMT{"-" if offset < 0 else "+"}{abs(offset) // 3600:02}:{abs(offset) // 60 % 60:02}',
            'search': label + ' ' + tz.abbreviation(now)}


def timezones(current):
    with open('/usr/share/zoneinfo/zone.tab') as table:
        identifiers = sorted(line.split('\t')[2].strip() for line in table if not line.startswith('#'))
    now = QDateTime.currentDateTimeUtc()
    groups = {}
    for i in [current, 'UTC', *identifiers]:
        z = zone(i, now)
        groups.setdefault((z['label'], z['minutes'], QTimeZone(i.encode()).offsetFromUtc(now.addMonths(6))), z)
    labels = [z['label'] for z in groups.values()]
    for z in groups.values():
        if labels.count(z['label']) > 1: z['label'] += ' – ' + z['id'].rpartition('/')[2].replace('_', ' ')
    return sorted(groups.values(), key=lambda z: (z['minutes'], z['label']))


def pointer_settings(device):
    prefix = 'input:touchpad:' if device == 'touchpad' else 'input:'
    return {'speed': (float(option('input:sensitivity')) + 1) / 2,
            'scroll': float(option(prefix + 'scroll_factor')),
            'acceleration': option('input:accel_profile') != 'flat',
            'natural': bool(option(prefix + 'natural_scroll'))}


def status():
    ids = {item['label']: item['id'] for item in layouts()}
    names = keyboard()['names']
    timezone = bytes(QTimeZone.systemTimeZoneId()).decode()
    devices = subprocess.run(['udevadm', 'info', '--export-db', '--subsystem-match=input'], capture_output=True, text=True).stdout
    return {'selectedLanguages': [ids.get(name, name) for name in names], 'languageNames': names,
            'timezone': timezone, 'timezoneLabel': zone(timezone, QDateTime.currentDateTimeUtc())['label'],
            'pointers': {device: pointer_settings(device) for device in ('mouse', 'touchpad')},
            'pointerDevice': 'touchpad' if 'ID_INPUT_TOUCHPAD=1' in devices else 'mouse'}


def load():
    result = status()
    return dict(result, languages=languages(result['languageNames']), timezones=timezones(result['timezone']))


def apply_languages(layout, variant, names):
    with hypr.Locked():
        state = hypr.load_state()
        state['input'].update(kb_layout=layout, kb_variant=variant)
        hypr.apply(state)
    for _ in range(30):
        if keyboard()['names'] == names: return
        time.sleep(.1)
    raise RuntimeError('Hyprland did not apply the keyboard languages')


def toggle_language(identifier):
    catalog = layouts()
    labels = {item['id']: item['label'] for item in catalog}
    ids = {item['label']: item['id'] for item in catalog}
    current = keyboard()
    unknown = [name for name in current['names'] if name not in ids]
    if unknown: raise ValueError('Unknown keyboard language: ' + unknown[0])
    if identifier not in labels: raise ValueError('Unknown keyboard language')
    chosen = [ids[name] for name in current['names']]
    if identifier in chosen: chosen.remove(identifier)
    else: chosen.append(identifier)
    if not chosen: raise ValueError('Keep at least one keyboard language')
    names = [labels[value] for value in chosen]
    layout, variant = zip(*(value.rstrip(')').partition('(')[::2] for value in chosen))
    apply_languages(','.join(layout), ','.join(variant), names)
    active = current['names'][current['current_idx']]
    if active in names: run('hyprctl', 'switchxkblayout', 'all', str(names.index(active)))
    return status()


def set_timezone(identifier):
    run('sudo', '-n', '/usr/bin/timedatectl', 'set-timezone', identifier)
    return status()


def set_mouse(pointers):
    pointers = json.loads(pointers)
    # Hyprland shares speed and acceleration between mice and touchpads; the
    # device Pond is showing decides them.
    device = status()['pointerDevice']
    values = pointers[device]
    with hypr.Locked():
        state = hypr.load_state()
        state['input'].update(sensitivity=round(values['speed'] * 2 - 1, 2),
                              accel_profile='adaptive' if values['acceleration'] else 'flat',
                              scroll_factor=round(max(pointers['mouse']['scroll'], .1), 2),
                              natural_scroll=bool(pointers['mouse']['natural']),
                              touchpad_natural_scroll=bool(pointers['touchpad']['natural']))
        hypr.apply(state)
    return status()


if __name__ == '__main__':
    try:
        action, *args = sys.argv[1:]
        print(json.dumps({'load': load, 'keyboard': toggle_language, 'timezone': set_timezone, 'mouse': set_mouse}[action](*args)))
    except Exception as error:
        print(json.dumps({'error': str(error)}))
        sys.exit(1)
