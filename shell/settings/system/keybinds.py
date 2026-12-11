#!/usr/bin/env python3
import ctypes
import json
import os
from pathlib import Path
import re
import sys
import textwrap

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from control import keyboard, layouts, run
import hypr
MODIFIERS = {'mod': 'Mod', 'super': 'Mod', 'win': 'Mod', 'ctrl': 'Ctrl', 'control': 'Ctrl', 'shift': 'Shift', 'alt': 'Alt'}


class RuleNames(ctypes.Structure):
    _fields_ = [(name, ctypes.c_char_p) for name in ('rules', 'model', 'layout', 'variant', 'options')]


def key_names():
    ids = {item['label']: item['id'] for item in layouts()}
    state = keyboard()
    chosen = [ids.get(name, 'us') for name in state['names']]
    layout, variant = zip(*(value.rstrip(')').partition('(')[::2] for value in chosen))
    xkb = ctypes.CDLL('libxkbcommon.so.0')
    xkb.xkb_context_new.restype = xkb.xkb_keymap_new_from_names.restype = ctypes.c_void_p
    xkb.xkb_keymap_new_from_names.argtypes = [ctypes.c_void_p, ctypes.POINTER(RuleNames), ctypes.c_int]
    symbols = ctypes.POINTER(ctypes.c_uint32)
    xkb.xkb_keymap_key_get_syms_by_level.argtypes = [ctypes.c_void_p] + [ctypes.c_uint32] * 3 + [ctypes.POINTER(symbols)]
    rules = RuleNames(layout=','.join(layout).encode(), variant=','.join(variant).encode())
    keymap = xkb.xkb_keymap_new_from_names(xkb.xkb_context_new(0), ctypes.byref(rules), 0)
    if not keymap: raise RuntimeError('Could not read the keyboard layout')
    current = state['current_idx']
    result = {}
    for code in range(8, 256):
        found = []
        for index in [current] + [i for i in range(len(chosen)) if i != current]:
            pointer = symbols()
            if xkb.xkb_keymap_key_get_syms_by_level(keymap, code, index, 0, ctypes.byref(pointer)) == 1: found.append(pointer[0])
        if not found: continue
        buffer = ctypes.create_string_buffer(64)
        xkb.xkb_keysym_get_name(next((s for s in found if 0x20 < s < 0x7f), found[0]), buffer, 64)
        name = buffer.value.decode()
        side = name[:-2].lower() if name.endswith(('_L', '_R')) else ''
        result[code] = MODIFIERS.get(side, name.upper() if len(name) == 1 else name)
    return result


HYPR_MODMASK = {'Shift': 1, 'Ctrl': 4, 'Alt': 8, 'Mod': 64}
LISTED = [b for b in hypr.BINDS if b.get('listed')]


def signature(keys):
    return frozenset(key.lower() for key in keys[:-1]), keys[-1].lower()


def keys_of(state, bind):
    value = hypr.bind_keys(state, bind)
    return value.split('+') if value else []


def foreign_binds(state):
    """Hyprland shortcuts that are not Pond's, as (signature, description)."""
    ours = {signature(keys_of(state, b)) for b in hypr.BINDS if keys_of(state, b)}
    result = {}
    for b in hypr.hyprctl_json('binds'):
        if b.get('mouse') or not b.get('key'): continue
        mods = [name for name, bit in HYPR_MODMASK.items() if b['modmask'] & bit]
        sig = signature(mods + [b['key']])
        if sig in ours: continue
        result[sig] = b.get('description') or (b.get('dispatcher', '').removeprefix('HL.Dispatcher(').rstrip(')')
                                               .replace('_', ' ').capitalize() + ' (Hyprland)')
    return result


def load():
    state = hypr.load_state()
    binds = [{'id': index, 'section': b['section'], 'label': b['label'], 'keys': keys_of(state, b)}
             for index, b in enumerate(LISTED)]
    return {'binds': binds, 'names': key_names()}


def bind(identifier, combo, force=''):
    if not re.fullmatch(r'(\w+\+)*\w+', combo): raise ValueError('Invalid shortcut')
    with hypr.Locked():
        state = hypr.load_state()
        target = LISTED[int(identifier)]
        wanted = signature(combo.split('+'))
        other = next((b for b in hypr.BINDS if b is not target and keys_of(state, b)
                      and signature(keys_of(state, b)) == wanted), None)
        if other and not force: return {'conflict': other.get('label', other['keys'])}
        foreign = foreign_binds(state).get(wanted)
        if foreign and not force: return {'conflict': foreign}
        if other: state['binds'][other['id']] = ''
        state['binds'][target['id']] = combo
        if combo == target['keys']: state['binds'].pop(target['id'])
        hypr.apply(state)
    return load()


def reset():
    with hypr.Locked():
        state = hypr.load_state()
        state['binds'] = {}
        hypr.apply(state)
    return load()


if __name__ == '__main__':
    try:
        action, *args = sys.argv[1:]
        print(json.dumps({'load': load, 'bind': bind, 'reset': reset}[action](*args)))
    except Exception as error:
        print(json.dumps({'error': str(error)}))
        sys.exit(1)
