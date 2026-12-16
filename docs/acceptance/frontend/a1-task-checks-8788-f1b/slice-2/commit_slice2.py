"""Fast-forward refs/heads/test/v2-a1-task-checks-8788-f1b by one commit that ADDS a new folder
docs/acceptance/frontend/a1-task-checks-8788-f1b/slice-2/ (all files of <source_dir>). Standard library only.
Usage: python -I commit_slice2.py <gitdir> <source_dir>
Reuses the object reader/writer and insert() from commit_evidence.py (its main() is not run).
Touches only new loose objects and the one ref (which must currently equal PARENT).
"""
import hashlib, json, os, re, sys, time, zlib

TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "commit_evidence.py")
ns = {"__name__": "commit_evidence_base"}
exec(compile(open(TOOL, encoding="utf-8").read().split("\ndef main():")[0], TOOL, "exec"), ns)
read_obj, parse_tree, ser_tree, write_obj, insert = (ns["read_obj"], ns["parse_tree"], ns["ser_tree"],
                                                     ns["write_obj"], ns["insert"])
GD, SRC, REF, PREFIX, IDENT = ns["GD"], ns["SRC"], ns["REF"], ns["PREFIX"], ns["IDENT"]

PARENT = "ef0e28236c12d5d4bc181592399eb711c43cd892"
FOLDER = "slice-2"
MSG = "chore: add A1 slice-2 evidence for one task on 8788\n"


def main():
    ref_path = os.path.join(GD, *REF.split("/"))
    cur = open(ref_path, encoding="ascii").read().strip()
    if cur != PARENT:
        sys.exit(f"REFUSED: ref is {cur}, expected {PARENT}")
    files = sorted(f for f in os.listdir(SRC) if os.path.isfile(os.path.join(SRC, f)))
    secret = re.compile(rb"sk-[A-Za-z0-9]{16,}|(?i:api[_-]?key)\s*[=:]\s*['\"]?[A-Za-z0-9]{16,}")
    for f in files:
        assert not f.startswith(".env"), f
        assert not f.startswith("pre-") and f not in {"product.png", "task.json"}, "excluded file " + f
        assert not secret.search(open(os.path.join(SRC, f), "rb").read()), "possible secret in " + f
    pt, pb = read_obj(PARENT)
    assert pt == "commit"
    ptree = pb.split(b"\n", 1)[0].split(b" ")[1].decode()
    leaf = write_obj("tree", ser_tree([(b"100644", f.encode(), write_obj("blob", open(os.path.join(SRC, f), "rb").read()))
                                       for f in files]))
    root = insert(ptree, PREFIX + [FOLDER], leaf)  # asserts slice-2 does not exist yet
    ts = f"{int(time.time())} +0700"
    commit = write_obj("commit", f"tree {root}\nparent {PARENT}\nauthor {IDENT} {ts}\ncommitter {IDENT} {ts}\n\n{MSG}".encode())
    # compare-and-swap via git's lock protocol: exclusive <ref>.lock, re-check under the lock, rename
    lock = ref_path + ".lock"
    try:
        fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o644)
    except FileExistsError:
        sys.exit(f"REFUSED: {lock} exists (another writer holds the ref)")
    # Phase 1 (pre-publication): the lock is ours until the rename is attempted, so any failure or
    # interrupt here (refusal, write error, Ctrl-C) removes it.
    try:
        with os.fdopen(fd, "wb") as fh:
            if not os.path.isfile(ref_path):
                sys.exit(f"REFUSED: {REF} is not a loose ref file")
            now = open(ref_path, encoding="ascii").read().strip()
            if now != PARENT:
                sys.exit(f"REFUSED: ref moved to {now}, expected {PARENT}")
            fh.write((commit + "\n").encode("ascii"))
    except BaseException:
        os.remove(lock)
        raise
    # Phase 2 (publication): only an OSError proves the rename did not happen, so only then is the
    # lock still ours to remove. An interrupt during or after the rename never deletes by pathname:
    # the lock may already be gone and <ref>.lock may belong to a later writer. At worst a stale
    # lock is left behind, which blocks writers (like git) instead of breaking another one.
    try:
        os.replace(lock, ref_path)
    except OSError:
        os.remove(lock)
        raise

    # ---- read-back verification ----
    rep = {"commit": commit, "tree": root, "parent": PARENT, "parent_tree": ptree,
           "ref_file": open(ref_path).read().strip(), "readback": []}
    for t, sha in ns["written"]:
        raw = zlib.decompress(open(os.path.join(GD, "objects", sha[:2], sha[2:]), "rb").read())
        rep["readback"].append([t, sha, hashlib.sha1(raw).hexdigest() == sha])
    ct, cb = read_obj(commit)
    parents = [l for l in cb.split(b"\n\n", 1)[0].split(b"\n") if l.startswith(b"parent ")]
    rep["single_parent"] = parents == [f"parent {PARENT}".encode()]
    new_t, old_t, path, levels_ok = root, ptree, [], True
    for part in PREFIX:
        ne = {e[1]: e for e in parse_tree(read_obj(new_t)[1])}
        oe = {e[1]: e for e in parse_tree(read_obj(old_t)[1])}
        same = {k: v for k, v in ne.items() if k != part.encode()} == {k: v for k, v in oe.items() if k != part.encode()}
        rep.setdefault("level_check", []).append({"/".join(path) or "<root>": same})
        levels_ok &= same
        new_t, old_t = ne[part.encode()][2], oe[part.encode()][2]
        path.append(part)
    ne = {n.decode(): (m, s) for m, n, s in parse_tree(read_obj(new_t)[1])}
    oe = {n.decode(): (m, s) for m, n, s in parse_tree(read_obj(old_t)[1])}
    base = "/".join(PREFIX) + "/"
    rep["slice1_entries_unchanged"] = {k: v for k, v in ne.items() if k != FOLDER} == oe
    sub = parse_tree(read_obj(ne[FOLDER][1])[1])
    rep["added"] = []
    for m, n, s in sub:
        body = read_obj(s)[1]
        src = open(os.path.join(SRC, n.decode()), "rb").read()
        rep["added"].append({"path": base + FOLDER + "/" + n.decode(), "blob": s, "bytes": len(body),
                             "sha256": hashlib.sha256(body).hexdigest(), "matches_source": body == src})
    rep["modified"] = sorted(base + k for k in ne.keys() & oe.keys() if ne[k] != oe[k])
    rep["deleted"] = sorted(base + k for k in oe.keys() - ne.keys())
    rep["other_levels_unchanged"] = levels_ok
    rep["all_ok"] = (all(r[2] for r in rep["readback"]) and rep["single_parent"] and levels_ok
                     and rep["slice1_entries_unchanged"] and not rep["modified"] and not rep["deleted"]
                     and all(a["matches_source"] for a in rep["added"]) and len(rep["added"]) == len(files))
    print(json.dumps(rep, ensure_ascii=False, indent=1))


main()
