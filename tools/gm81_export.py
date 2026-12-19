#!/usr/bin/env python3
"""
Export code from a .gm81 (GM8Decompiler output) into a tree of text files.

    python gm81_export.py Vanguard.gm81 out_dir

Writes:
  scripts/<name>.gml
  objects/<name>/<Event>.gml  + objects/<name>/object.json
  rooms/<name>/creation.gml   + rooms/<name>/instances.gml

Format taken from OpenGMK gm8decompiler/src/gmk.rs: every resource is a separate
zlib block: u32 exists, pascal name, f64 timestamp, u32 version, ...
"""
import json
import os
import re
import struct
import sys
import zlib

ENC = "cp1251"

EVENT_TYPES = {0: "Create", 1: "Destroy", 2: "Alarm", 3: "Step", 4: "Collision", 5: "Keyboard",
               6: "Mouse", 7: "Other", 8: "Draw", 9: "KeyPress", 10: "KeyRelease", 11: "Trigger"}
STEP_SUB = {0: "Step", 1: "BeginStep", 2: "EndStep"}
OTHER_SUB = {0: "OutsideRoom", 1: "IntersectBoundary", 2: "GameStart", 3: "GameEnd", 4: "RoomStart",
             5: "RoomEnd", 6: "NoMoreLives", 7: "AnimationEnd", 8: "EndOfPath", 9: "NoMoreHealth",
             30: "CloseButton"}
MOUSE_SUB = {0: "LeftButton", 1: "RightButton", 2: "MiddleButton", 3: "NoButton", 4: "LeftPress",
             5: "RightPress", 6: "MiddlePress", 7: "LeftRelease", 8: "RightRelease", 9: "MiddleRelease",
             10: "MouseEnter", 11: "MouseLeave", 50: "GlobalLeftButton", 53: "GlobalLeftPress",
             56: "GlobalLeftRelease", 60: "WheelUp", 61: "WheelDown"}


class R:
    def __init__(self, d):
        self.d, self.p = d, 0

    def u32(self):
        v = struct.unpack_from("<I", self.d, self.p)[0]; self.p += 4; return v

    def i32(self):
        v = struct.unpack_from("<i", self.d, self.p)[0]; self.p += 4; return v

    def f64(self):
        self.p += 8

    def s(self):
        n = self.u32()
        v = self.d[self.p:self.p + n]; self.p += n
        return v.decode(ENC, "replace").replace("\r\n", "\n")


def safe(name):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip() or "_"


def event_name(t, sub, objnames):
    base = EVENT_TYPES.get(t, f"Ev{t}")
    if t == 3:
        return STEP_SUB.get(sub, f"Step{sub}")
    if t == 2:
        return f"Alarm{sub}"
    if t == 4:
        return f"Collision_{objnames.get(sub, sub)}"
    if t == 7:
        if 10 <= sub <= 25:
            return f"User{sub - 10}"
        return OTHER_SUB.get(sub, f"Other{sub}")
    if t == 6:
        return "Mouse_" + MOUSE_SUB.get(sub, str(sub))
    if t in (5, 9, 10):
        return f"{base}_{sub}"
    if t == 8:
        return "Draw" if sub == 0 else f"Draw{sub}"
    return base


def read_action(r):
    r.u32()  # 440
    lib_id, aid, kind = r.u32(), r.u32(), r.u32()
    r.u32(); is_cond = r.u32(); r.u32(); r.u32()
    fn_name = r.s(); fn_code = r.s()
    pcount = r.u32(); n = r.u32()
    [r.u32() for _ in range(n)]
    applies_to = r.i32(); relative = r.u32()
    n = r.u32()
    params = [r.s() for _ in range(n)]
    invert = r.u32()
    return dict(lib=lib_id, id=aid, kind=kind, fn=fn_name, cond=is_cond, params=params[:pcount],
                applies_to=applies_to, relative=relative, invert=invert)


def action_text(a):
    if a["lib"] == 1 and a["id"] == 603:  # Execute code
        code = a["params"][0] if a["params"] else ""
        head = ""
        if a["applies_to"] not in (-1,):
            head = f"/// applies_to: {a['applies_to']}\n"
        return head + code
    if a["lib"] == 1 and a["id"] == 605:  # comment
        return f"/// {a['params'][0] if a['params'] else ''}"
    args = ", ".join(repr(p) for p in a["params"])
    prefix = "NOT " if a["invert"] else ""
    return f"/// DnD action: {prefix}{a['fn'] or ('lib%d:%d' % (a['lib'], a['id']))}({args})"


def parse_object(r):
    o = dict(sprite=r.i32(), solid=r.u32(), visible=r.u32(), depth=r.i32(), persistent=r.u32(),
             parent=r.i32(), mask=r.i32())
    count = r.u32() + 1
    events = []
    for t in range(count):
        while True:
            sub = r.i32()
            if sub == -1:
                break
            r.u32()
            acts = [read_action(r) for _ in range(r.u32())]
            events.append((t, sub, acts))
    o["events"] = events
    return o


def parse_room(r):
    room = {"caption": r.s()}
    room["width"], room["height"] = r.u32(), r.u32()
    r.u32(); r.u32(); r.u32()
    room["speed"] = r.u32(); room["persistent"] = r.u32(); r.u32(); r.u32()
    room["creation"] = r.s()
    for _ in range(r.u32()):
        r.p += 4 * 10
    r.u32()
    for _ in range(r.u32()):
        r.p += 4 * 14
    insts = []
    for _ in range(r.u32()):
        x, y, obj, iid = r.i32(), r.i32(), r.i32(), r.i32()
        code = r.s(); r.u32()
        insts.append((x, y, obj, iid, code))
    room["instances"] = insts
    return room


def main(src, out):
    data = open(src, "rb").read()
    blocks = []
    i = 0
    while i < len(data) - 6:
        (n,) = struct.unpack_from("<I", data, i)
        if 6 <= n <= len(data) - i - 4 and data[i + 4] == 0x78:
            try:
                d = zlib.decompressobj()
                raw = d.decompress(data[i + 4:i + 4 + n])
                if d.eof:
                    blocks.append(raw)
                    i += 4 + n
                    continue
            except zlib.error:
                pass
        i += 1

    scripts, objects, rooms = [], [], []
    for b in blocks:
        if len(b) < 20 or struct.unpack_from("<I", b, 0)[0] != 1:
            continue
        r = R(b); r.u32()
        try:
            name = r.s(); r.f64(); ver = r.u32()
            if ver == 800 and r.p + 4 <= len(b):
                # sprites/sounds/fonts are also 800; a script = one string up to the end of the block
                (n,) = struct.unpack_from("<I", b, r.p)
                if r.p + 4 + n == len(b):
                    scripts.append((name, r.s()))
            elif ver == 430:
                objects.append((name, parse_object(r)))
            elif ver == 541:
                rooms.append((name, parse_room(r)))
        except (struct.error, IndexError):
            continue

    objnames = {i: n for i, (n, _) in enumerate(objects)}
    os.makedirs(out, exist_ok=True)

    def w(path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text.rstrip() + "\n")

    for name, code in scripts:
        w(os.path.join(out, "scripts", safe(name) + ".gml"), code)

    lines_total = 0
    for name, o in objects:
        d = os.path.join(out, "objects", safe(name))
        meta = {k: o[k] for k in ("sprite", "solid", "visible", "depth", "persistent", "mask")}
        meta["parent"] = objnames.get(o["parent"], None) if o["parent"] >= 0 else None
        meta["events"] = []
        for t, sub, acts in o["events"]:
            ev = event_name(t, sub, objnames)
            text = "\n\n".join(action_text(a) for a in acts)
            meta["events"].append(ev)
            w(os.path.join(d, safe(ev) + ".gml"), text)
            lines_total += text.count("\n")
        w(os.path.join(d, "object.json"), json.dumps(meta, ensure_ascii=False, indent=1))

    for name, rm in rooms:
        d = os.path.join(out, "rooms", safe(name))
        if rm["creation"].strip():
            w(os.path.join(d, "creation.gml"), rm["creation"])
        inst = [f"/// {objnames.get(obj, obj)} id={iid} at ({x},{y})\n{code}"
                for x, y, obj, iid, code in rm["instances"] if code.strip()]
        if inst:
            w(os.path.join(d, "instances.gml"), "\n\n".join(inst))
        w(os.path.join(d, "room.json"), json.dumps(
            {"caption": rm["caption"], "width": rm["width"], "height": rm["height"],
             "speed": rm["speed"], "persistent": rm["persistent"],
             "instances": [[objnames.get(o, o), x, y] for x, y, o, _, _ in rm["instances"]]},
            ensure_ascii=False))

    print(f"blocks={len(blocks)} scripts={len(scripts)} objects={len(objects)} rooms={len(rooms)}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
