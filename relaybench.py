#!/usr/bin/env python3
"""Bind an independent review to the exact bytes of one local artifact."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys
import unicodedata

VERSION = "0.1.0"
HANDOFF = "relaybench/handoff/v1"
REVIEW = "relaybench/review/v1"
MAX_RECORD = 64 * 1024


class Conflict(Exception):
    """An otherwise well-formed handoff cannot be approved."""


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def label(value, field, limit=100):
    check(isinstance(value, str) and 0 < len(value) <= limit
          and value == value.strip(), f"invalid {field}: use 1–{limit} trimmed characters")
    check(not any(unicodedata.category(c).startswith("C") for c in value),
          f"invalid {field}: use printable text")
    return value


def identity(name):
    return " ".join(unicodedata.normalize("NFKC", name).casefold().split())


def independent(author, reviewer):
    if identity(author) == identity(reviewer):
        raise Conflict("author and reviewer must differ")


def file_state(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def read_local(path, *, record=False):
    """Stream artifacts; cap record sizes. Never consume devices or named pipes."""
    before = path.lstat()
    check(stat.S_ISREG(before.st_mode), f"expected a regular file: {path}")
    digest = hashlib.sha256()
    data = bytearray()
    size = 0

    def opener(name, flags):
        flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        return os.open(name, flags)

    with open(path, "rb", opener=opener) as stream:
        if file_state(before) != file_state(os.fstat(stream.fileno())):
            raise Conflict(f"file changed before reading: {path}")
        while True:
            chunk = stream.read(8192 if record else 1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if record:
                check(size <= MAX_RECORD, "record too large")
                data.extend(chunk)
            digest.update(chunk)
        if (size != before.st_size
                or file_state(before) != file_state(os.fstat(stream.fileno()))
                or file_state(before) != file_state(path.lstat())):
            raise Conflict(f"file changed while reading: {path}")
    return digest.hexdigest(), size, data


def no_duplicates(pairs):
    obj = {}
    for key, value in pairs:
        check(key not in obj, "duplicate JSON key")
        obj[key] = value
    return obj


def checksum(body):
    canonical = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def save(path, body):
    record = dict(body, checksum=checksum(body))
    out = (json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    check(len(out) <= MAX_RECORD, "record too large")
    # Exclusive creation protects all inputs, even if a path aliases an input.
    with open(path, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
        stream.write(out)


def load(path, schema):
    file_hash, _, raw = read_local(path, record=True)
    body = json.loads(raw.decode("utf-8"), object_pairs_hook=no_duplicates)
    check(isinstance(body, dict) and body.get("schema") == schema, "wrong record type")
    keys = {"schema", "sha256", "checksum"}
    if schema == HANDOFF:
        keys.update({"author", "id", "bytes"})
        check(type(body.get("bytes")) is int and body["bytes"] >= 0, "invalid byte count")
        label(body.get("author"), "author")
        check(isinstance(body.get("id"), str) and re.fullmatch("[0-9a-f]{32}", body["id"]),
              "invalid handoff id")
    else:
        keys.update({"reviewer", "handoff_sha256", "decision", "note"})
        label(body.get("reviewer"), "reviewer")
        label(body.get("note"), "note", 2000)
        check(body.get("decision") in ("pass", "reject"), "invalid decision")
    check(set(body) == keys, "unexpected or missing fields")
    for field in keys.intersection({"sha256", "checksum", "handoff_sha256"}):
        check(isinstance(body[field], str) and re.fullmatch("[0-9a-f]{64}", body[field]),
              f"invalid {field}")
    check(body.pop("checksum") == checksum(body), "record checksum mismatch")
    return file_hash, body


def run(args):
    if args.command == "prepare":
        author = label(args.author, "author")
        digest, size, _ = read_local(args.artifact)
        save(args.out, dict(schema=HANDOFF, id=secrets.token_hex(16), author=author,
                            sha256=digest, bytes=size))
        print(f"PREPARED {digest} ({size} bytes)")
        return 0

    handoff_hash, handoff = load(args.handoff, HANDOFF)
    digest, size, _ = read_local(args.artifact)
    if (digest, size) != (handoff["sha256"], handoff["bytes"]):
        raise Conflict("stale handoff: artifact bytes differ; prepare a new handoff")

    if args.command == "review":
        reviewer = label(args.reviewer, "reviewer")
        note = label(args.note, "note", 2000)
        independent(handoff["author"], reviewer)
        save(args.out, dict(schema=REVIEW, handoff_sha256=handoff_hash,
                            sha256=digest, reviewer=reviewer, decision=args.decision, note=note))
        print(f"RECORDED {args.decision} {digest}")
        return 0

    _, review = load(args.review, REVIEW)
    if review["handoff_sha256"] != handoff_hash or review["sha256"] != digest:
        raise Conflict("stale review: review does not match this handoff")
    independent(handoff["author"], review["reviewer"])
    if review["decision"] != "pass":
        raise Conflict(f"rejected by {review['reviewer']}: {review['note']}")
    print(f"PASS {digest} | {review['reviewer']}: {review['note']}")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"RelayBench {VERSION}")
    commands = parser.add_subparsers(dest="command", required=True)
    for action, description in (("prepare", "fingerprint an artifact"),
                                ("review", "record a human or agent decision"),
                                ("verify", "require a matching pass decision")):
        sub = commands.add_parser(action, help=description)
        sub.add_argument("artifact", type=Path, metavar="ARTIFACT")
        if action == "prepare":
            sub.add_argument("--author", required=True)
        else:
            sub.add_argument("--handoff", type=Path, required=True)
        if action == "review":
            sub.add_argument("--reviewer", required=True)
            sub.add_argument("--decision", choices=("pass", "reject"), required=True)
            sub.add_argument("--note", required=True, help="single-line rationale, up to 2000 characters")
        if action == "verify":
            sub.add_argument("--review", type=Path, required=True)
        else:
            sub.add_argument("--out", type=Path, required=True, help="new JSON file; never overwritten")
    try:
        return run(parser.parse_args())
    except Conflict as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError, RecursionError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
