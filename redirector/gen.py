"""Generates the proxy stubs and the .def for wsock32.dll (same ordinals as the system DLL)."""
rows = [l.split() for l in open("exports.txt") if l.strip()]
OWN = {"connect"}
with open("stubs.S", "w") as s, open("wsock32.def", "w") as d, open("names.h", "w") as h:
    s.write("    .text\n")
    d.write("LIBRARY wsock32\nEXPORTS\n")
    h.write("static const char *const kNames[] = {\n")
    i = 0
    for idx, name in rows:
        ordn = int(idx) + 1
        if name in OWN:
            d.write(f"    {name}=my_{name}@12 @{ordn}\n")
            continue
        s.write(f"    .globl _p_{name}\n_p_{name}:\n    jmp *_g_real+{i*4}\n")
        d.write(f"    {name}=p_{name} @{ordn}\n")
        h.write(f'    "{name}",\n')
        i += 1
    h.write("};\n")
    s.write(f"    .data\n    .globl _g_real\n_g_real:\n    .fill {i},4,0\n")
