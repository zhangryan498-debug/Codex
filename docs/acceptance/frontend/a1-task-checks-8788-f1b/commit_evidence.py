"""Evidence-only git commit without a git client (Python standard library only).

Usage: python -I commit_evidence.py <gitdir> <source_dir>
Writes ONLY new loose objects and ONE new ref. Never touches existing refs, packed-refs,
HEAD, index or any working tree. Refuses if the target ref exists. Rollback: delete the ref file.
"""
import glob, hashlib, json, os, re, sys, time, zlib

PARENT = "7976257c707e96a7a29d3b3a36bcde120fc63290"
REF = "refs/heads/test/v2-a1-task-checks-8788-f1b"
PREFIX = ["docs", "acceptance", "frontend", "a1-task-checks-8788-f1b"]
MSG = "chore: add A1 task-check evidence for 8788 F1b (slice 1)\n"
IDENT = "Frontend Lead <frontend-lead@dt.local>"

GD, SRC = sys.argv[1], sys.argv[2]
_idx = None


def load_packs():
    global _idx
    _idx = {}
    for ip in glob.glob(os.path.join(GD, "objects", "pack", "*.idx")):
        d = open(ip, "rb").read()
        assert d[:4] == b"\xfftOc" and int.from_bytes(d[4:8], "big") == 2, ip
        n = int.from_bytes(d[8 + 255 * 4:8 + 256 * 4], "big")
        sh = 8 + 256 * 4
        off = sh + n * 20 + n * 4
        big = off + n * 4
        pack = open(ip[:-4] + ".pack", "rb").read()
        for i in range(n):
            s = d[sh + i * 20:sh + i * 20 + 20].hex()
            o = int.from_bytes(d[off + i * 4:off + i * 4 + 4], "big")
            if o & 0x80000000:
                j = o & 0x7fffffff
                o = int.from_bytes(d[big + j * 8:big + j * 8 + 8], "big")
            _idx[s] = (pack, o)


def apply_delta(base, delta):
    i = 0

    def varint():
        nonlocal i
        r = s = 0
        while True:
            b = delta[i]; i += 1
            r |= (b & 0x7f) << s; s += 7
            if not b & 0x80:
                return r
    varint(); tgt = varint(); out = bytearray()
    while i < len(delta):
        op = delta[i]; i += 1
        if op & 0x80:
            off = sz = 0
            for k in range(4):
                if op & (1 << k):
                    off |= delta[i] << (8 * k); i += 1
            for k in range(3):
                if op & (0x10 << k):
                    sz |= delta[i] << (8 * k); i += 1
            out += base[off:off + (sz or 0x10000)]
        elif op:
            out += delta[i:i + op]; i += op
        else:
            raise ValueError("bad delta op")
    assert len(out) == tgt
    return bytes(out)


TYPES = {1: "commit", 2: "tree", 3: "blob", 4: "tag"}


def pack_obj(pack, start):
    p = start
    c = pack[p]; p += 1
    typ = (c >> 4) & 7; size = c & 15; s = 4
    while c & 0x80:
        c = pack[p]; p += 1; size |= (c & 0x7f) << s; s += 7
    if typ == 6:
        c = pack[p]; p += 1; n = c & 0x7f
        while c & 0x80:
            c = pack[p]; p += 1; n = ((n + 1) << 7) | (c & 0x7f)
        bt, base = pack_obj(pack, start - n)
        return bt, apply_delta(base, zlib.decompressobj().decompress(memoryview(pack)[p:], size))
    if typ == 7:
        bt, base = read_obj(pack[p:p + 20].hex()); p += 20
        return bt, apply_delta(base, zlib.decompressobj().decompress(memoryview(pack)[p:], size))
    return TYPES[typ], zlib.decompressobj().decompress(memoryview(pack)[p:], size)


def read_obj(sha):
    lp = os.path.join(GD, "objects", sha[:2], sha[2:])
    if os.path.exists(lp):
        raw = zlib.decompress(open(lp, "rb").read())
        hdr, body = raw.split(b"\0", 1)
        assert hashlib.sha1(raw).hexdigest() == sha
        return hdr.split(b" ")[0].decode(), body
    if _idx is None:
        load_packs()
    t, body = pack_obj(*_idx[sha])
    assert hashlib.sha1(f"{t} {len(body)}".encode() + b"\0" + body).hexdigest() == sha
    return t, body


def parse_tree(body):
    out, i = [], 0
    while i < len(body):
        sp = body.index(b" ", i); nul = body.index(b"\0", sp)
        out.append((body[i:sp], body[sp + 1:nul], body[nul + 1:nul + 21].hex()))
        i = nul + 21
    return out


def ser_tree(entries):
    key = lambda e: e[1] + (b"/" if e[0] == b"40000" else b"")
    return b"".join(m + b" " + n + b"\0" + bytes.fromhex(s) for m, n, s in sorted(entries, key=key))


written = []


def write_obj(t, body):
    raw = f"{t} {len(body)}".encode() + b"\0" + body
    sha = hashlib.sha1(raw).hexdigest()
    p = os.path.join(GD, "objects", sha[:2], sha[2:])
    if not os.path.exists(p):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "wb") as f:
            f.write(zlib.compress(raw))
        os.replace(tmp, p)
        written.append((t, sha))
    return sha


def insert(tree_sha, parts, leaf_sha):
    entries = parse_tree(read_obj(tree_sha)[1]) if tree_sha else []
    name = parts[0].encode()
    cur = [e for e in entries if e[1] == name]
    if len(parts) == 1:
        assert not cur, "target folder already exists in parent tree"
        new = leaf_sha
    else:
        assert not cur or cur[0][0] == b"40000"
        new = insert(cur[0][2] if cur else None, parts[1:], leaf_sha)
    entries = [e for e in entries if e[1] != name] + [(b"40000", name, new)]
    return write_obj("tree", ser_tree(entries))


def main():
    ref_path = os.path.join(GD, *REF.split("/"))
    pr = os.path.join(GD, "packed-refs")
    if os.path.exists(ref_path) or (os.path.exists(pr) and REF in open(pr, encoding="utf-8").read()):
        sys.exit("REFUSED: ref already exists")
    if os.path.isfile(os.path.join(GD, "refs", "heads", "test")):
        sys.exit("REFUSED: refs/heads/test is a ref file")
    files = sorted(f for f in os.listdir(SRC) if os.path.isfile(os.path.join(SRC, f)))
    secret = re.compile(rb"sk-[A-Za-z0-9]{16,}|(?i:api[_-]?key)\s*[=:]\s*['\"]?[A-Za-z0-9]{16,}")
    for f in files:
        assert not f.startswith(".env"), f
        assert not secret.search(open(os.path.join(SRC, f), "rb").read()), "possible secret in " + f
    leaf = write_obj("tree", ser_tree([(b"100644", f.encode(), write_obj("blob", open(os.path.join(SRC, f), "rb").read())) for f in files]))
    pt, pbody = read_obj(PARENT)
    assert pt == "commit"
    ptree = pbody.split(b"\n", 1)[0].split(b" ")[1].decode()
    root = insert(ptree, PREFIX, leaf)
    ts = f"{int(time.time())} +0700"
    commit = write_obj("commit", f"tree {root}\nparent {PARENT}\nauthor {IDENT} {ts}\ncommitter {IDENT} {ts}\n\n{MSG}".encode())
    os.makedirs(os.path.dirname(ref_path), exist_ok=True)
    with open(ref_path, "x", encoding="ascii", newline="\n") as f:
        f.write(commit + "\n")

    # ---- read-back verification ----
    rep = {"commit": commit, "tree": root, "parent": PARENT, "parent_tree": ptree, "ref": REF,
           "ref_file": open(ref_path).read().strip(), "written_objects": len(written), "readback": []}
    for t, sha in written:
        raw = zlib.decompress(open(os.path.join(GD, "objects", sha[:2], sha[2:]), "rb").read())
        rep["readback"].append([t, sha, hashlib.sha1(raw).hexdigest() == sha])
    ct, cb = read_obj(commit)
    assert ct == "commit" and cb.startswith(f"tree {root}\nparent {PARENT}\n".encode())
    # walk and compare each level with the parent's
    new_t, old_t, path, unchanged = root, ptree, [], True
    for part in PREFIX:
        ne = {e[1]: e for e in parse_tree(read_obj(new_t)[1])}
        oe = {e[1]: e for e in parse_tree(read_obj(old_t)[1])} if old_t else {}
        others_same = {k: v for k, v in ne.items() if k != part.encode()} == {k: v for k, v in oe.items() if k != part.encode()}
        rep.setdefault("level_check", []).append({"/".join(path) or "<root>": others_same})
        unchanged &= others_same
        new_t = ne[part.encode()][2]; old_t = oe[part.encode()][2] if part.encode() in oe else None
        path.append(part)
    added = []
    for m, n, s in parse_tree(read_obj(new_t)[1]):
        bt, bb = read_obj(s)
        added.append({"path": "/".join(PREFIX + [n.decode()]), "blob": s, "bytes": len(bb),
                      "matches_source": bb == open(os.path.join(SRC, n.decode()), "rb").read()})
    rep["parent_entries_unchanged"] = unchanged
    rep["added"] = added
    rep["all_readback_ok"] = all(r[2] for r in rep["readback"]) and all(a["matches_source"] for a in added)
    print(json.dumps(rep, ensure_ascii=False, indent=1))


main()
