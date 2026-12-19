#!/usr/bin/env python3
"""
Patcher for Vanguard.exe (Cardfight!! Area, GameMaker 8.1): replaces the hardcoded
lobby address 78.107.248.143 with our server's address, so players would need no
VPN or redirection.

How it works (from the OpenGMK gm8exe sources, gamedata/gm81.rs):
  * game data lives in the exe, encrypted with an XOR stream; the mask depends only
    on the position, so patch = old_bytes ^ old_text ^ new_text;
  * GML code is stored as text inside zlib blocks (u32 length + zlib);
  * the block with the address is inflated, the string replaced and deflated back to THE SAME
    length (if shorter, padded with zeros: zlib stops at the end of the stream).

Example:
    python patch_client.py Vanguard.exe Vanguard_patched.exe --host 1.2.3.4
The original is not changed. Re-patching an already patched exe: --old-host 1.2.3.4

WARNING (checked 2026-12-18): the Vanguard.exe 4.25.3 runtime checks the integrity
of the game data: ANY change inside it (even in a GML comment) -> the game silently
quits in <1 s. The patcher is correct (GM8Decompiler reads the result, the pipeline with no
change gives the original byte for byte), but it is useless for this client. Kept as a
research tool; the working approach is redirecting the connection outside the exe.
"""
import argparse
import hashlib
import struct
import sys
import zlib

OLD_HOST = "78.107.248.143"
LOAD_SEQ_POS = 0x226CF3
LOAD_SEQ = bytes([0xE8, 0x80, 0xF2, 0xDD, 0xFF, 0xC7, 0x45, 0xF0])
GM81_MAGIC = 0xF7140067


def seek_value(data, pos, value):
    """Finds the GM8.1 magic spread over two dwords (like seek_value in gm81.rs)."""
    end = len(data) - 8
    while pos < end:
        d1, d2 = struct.unpack_from("<II", data, pos)
        if (d1 & 0xFF00FF00) | (d2 & 0x00FF00FF) == value:
            return pos + 8
        pos += 1
    raise ValueError("GM8.1 header not found")


def xor_stream(data):
    """Returns (encryption start, mask generator function)."""
    if data[LOAD_SEQ_POS:LOAD_SEQ_POS + 8] != LOAD_SEQ:
        raise ValueError("does not look like a standard GameMaker 8.1 exe")
    header_start = struct.unpack_from("<I", data, LOAD_SEQ_POS + 8)[0]
    pos = seek_value(data, header_start, GM81_MAGIC)
    key_num, seed1 = struct.unpack_from("<II", data, pos)
    key = f"_MJD{key_num}#RWK".encode("ascii")
    key_utf16 = b"".join(bytes([c, 0]) for c in key)
    seed2 = zlib.crc32(key_utf16) ^ 0xFFFFFFFF     # YoYo CRC = crc32 without the final XOR
    start = pos + 8 + (seed2 & 0xFF) + 10
    return start, seed1, seed2


def masks(seed1, seed2, count):
    out = bytearray(count * 4)
    for i in range(count):
        seed1 = (0xFFFF & seed1) * 0x9069 + (seed1 >> 16)
        seed2 = (0xFFFF & seed2) * 0x4650 + (seed2 >> 16)
        struct.pack_into("<I", out, i * 4, ((seed1 << 16) + (seed2 & 0xFFFF)) & 0xFFFFFFFF)
    return out


def decrypt(data):
    start, s1, s2 = xor_stream(data)
    n = (len(data) - start) // 4
    m = masks(s1, s2, n)
    plain = bytearray(data)
    body = int.from_bytes(data[start:start + n * 4], "little") ^ int.from_bytes(m, "little")
    plain[start:start + n * 4] = body.to_bytes(n * 4, "little")
    return plain, start, m


def asset_section(plain, start):
    """Finds the second layer (GM8.0 swap table) after settings and D3DX8.dll."""
    q = start - 74                      # position right after the magic (start = q + 8 + 64 + 10)
    p = q + 20
    p += 4 + struct.unpack_from("<I", plain, p)[0]          # settings
    p += 4 + struct.unpack_from("<I", plain, p)[0]          # dll name
    p += 4 + struct.unpack_from("<I", plain, p)[0]          # the dll itself
    g1, g2 = struct.unpack_from("<II", plain, p)
    p += 8 + g1 * 4
    table = bytes(plain[p:p + 256])
    p += 256 + g2 * 4
    ln = struct.unpack_from("<I", plain, p)[0]
    return p + 4, ln, table


def swap_decrypt(buf, table):
    rev = bytearray(256)
    for i, v in enumerate(table):
        rev[v] = i
    n = len(buf)
    for i in range(n, 1, -1):           # i = pos+2 .. pos+len (relative)
        buf[i - 1] = (rev[buf[i - 1]] - (buf[i - 2] + (i - 1))) & 0xFF
    for i in range(n - 1, -1, -1):
        b = max(i - table[i & 0xFF], 0)
        buf[i], buf[b] = buf[b], buf[i]


def swap_encrypt(buf, table):
    n = len(buf)
    for i in range(n):                  # swaps in reverse order
        b = max(i - table[i & 0xFF], 0)
        buf[i], buf[b] = buf[b], buf[i]
    for i in range(2, n + 1):           # forward pass: E[i-1] from P[i-1] and the already known E[i-2]
        buf[i - 1] = table[(buf[i - 1] + buf[i - 2] + (i - 1)) & 0xFF]


def find_blocks(plain, needle):
    """All zlib blocks (data position, length, text) whose text contains needle."""
    import re
    hits = []
    for mo in re.finditer(rb"\x78[\x01\x5e\x9c\xda]", plain):
        i = mo.start()
        if i < 4:
            continue
        ln = struct.unpack_from("<I", plain, i - 4)[0]
        if not 2 < ln <= len(plain) - i:
            continue
        try:
            raw = zlib.decompress(bytes(plain[i:i + ln]))
        except zlib.error:
            continue
        if needle in raw:
            hits.append((i, ln, raw))
    return hits


def compress_exact(variants, ln):
    """Finds a text variant and zlib settings that give EXACTLY ln bytes.
    Zero padding is not allowed: strict inflaters treat the tail as corruption."""
    import itertools
    for raw in variants:
        for level, mem, strat in itertools.product(range(9, 0, -1), range(9, 0, -1),
                                                   (zlib.Z_DEFAULT_STRATEGY, zlib.Z_FILTERED,
                                                    zlib.Z_HUFFMAN_ONLY, zlib.Z_RLE)):
            c = zlib.compressobj(level, zlib.DEFLATED, 15, mem, strat)
            comp = c.compress(raw) + c.flush()
            if len(comp) == ln:
                return comp
    raise ValueError("could not find a compression of the exact length")


def replace_variants(raw, old, new):
    """Replaces 'old' with 'new' keeping the text length (string length prefixes in
    the resource are untouched): the difference is padded with spaces/tabs OUTSIDE quotes."""
    pad = len(old) - len(new)
    if pad < 0:
        raise ValueError(f"the new address is longer than {len(old)} characters")
    q_old, q_new = b"'" + old + b"'", b"'" + new + b"'"
    for chars in (b" ", b"\t", b" \t"):
        for split in range(pad + 1):
            filler = (chars * pad)[:pad]
            yield raw.replace(q_old, filler[:split] + q_new + filler[split:])


def unpack_assets(data):
    plain, start, m = decrypt(data)
    apos, alen, table = asset_section(plain, start)
    assets = bytearray(plain[apos:apos + alen])
    swap_decrypt(assets, table)
    return plain, start, m, apos, alen, table, assets


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--host", required=True, help="new lobby address (IPv4 or name)")
    ap.add_argument("--old-host", default=OLD_HOST)
    a = ap.parse_args()
    if len(a.host) > len(a.old_host) or "'" in a.host:
        sys.exit("bad address")

    data = open(a.src, "rb").read()
    plain, start, m, apos, alen, table, assets = unpack_assets(data)
    old, new = a.old_host.encode(), a.host.encode()
    hits = find_blocks(assets, b"'" + old + b"'")
    if not hits:
        sys.exit(f"address {a.old_host} not found (exe already patched to another address?)")
    for pos, ln, raw in hits:
        comp = compress_exact(replace_variants(raw, old, new), ln)
        new_raw = zlib.decompress(comp)
        assert len(new_raw) == len(raw) and new_raw.count(b"'" + new + b"'") == raw.count(b"'" + old + b"'")
        assets[pos:pos + ln] = comp
        print(f"asset block +0x{pos:X} len {ln}: {raw.count(old)} x {a.old_host} -> {a.host}")

    swap_encrypt(assets, table)
    plain[apos:apos + alen] = assets
    n = (len(data) - start) // 4
    out = bytearray(plain)
    body = int.from_bytes(plain[start:start + n * 4], "little") ^ int.from_bytes(m, "little")
    out[start:start + n * 4] = body.to_bytes(n * 4, "little")

    # self-check: fully decrypt the result and find the new address
    *_, check = unpack_assets(bytes(out))
    assert find_blocks(check, b"'" + new + b"'"), "self-check failed"
    assert not find_blocks(check, b"'" + old + b"'"), "the old address is still there"
    open(a.dst, "wb").write(out)
    print("written", a.dst, "sha256", hashlib.sha256(out).hexdigest()[:16])


if __name__ == "__main__":
    main()
