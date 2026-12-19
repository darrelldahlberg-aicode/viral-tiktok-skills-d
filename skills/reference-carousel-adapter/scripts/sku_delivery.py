#!/usr/bin/env python3
"""Review a SKU carousel or record a manually verified TikTok post. All operations are local."""

import argparse
import copy
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from render_overlay import _relative_path, render_config

SLUG = r"[a-z0-9][a-z0-9-]{0,63}"
SKU = r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}"
HANDLE = r"[a-z0-9_][a-z0-9._]{0,23}"
POST_ID = r"[1-9][0-9]{0,19}"
DIGEST = r"[a-f0-9]{64}"
SCOPE = ("owner_id", "sku", "asset_id", "tiktok_handle")
USAGE = "tiktok-organic"
HANDOFF = "creative-publishing-handoff/v1"
RECEIPT = "creative-post-receipt/v1"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def identifier(value, pattern, name):
    require(isinstance(value, str) and re.fullmatch(pattern, value), f"Invalid {name}")
    return value


def text(value, name):
    require(isinstance(value, str) and value.strip(), f"Missing {name}")
    return value


def read_json(path):
    value = json.loads(path.read_text(encoding="utf-8"))
    require(isinstance(value, dict), f"{path.name} must contain an object")
    return value


def formatted(value):
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def fingerprint(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(data.encode()).hexdigest()


def file_digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def utc(value):
    identifier(value, r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", "UTC timestamp")
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def prepare(config_path, snapshot=None, regular=None, bold=None):
    config = read_json(config_path)
    def capture(path):
        content = path.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        if snapshot is not None:
            (snapshot / digest).write_bytes(content)
        return digest

    # Delivery requires the reviewed font files, even when the CLI also supplies a path.
    fonts = config.get("font_files", {})
    bound = {name: capture(_relative_path(value, config_path.parent))
             for name, value in fonts.items()}
    for name, override in (("regular", regular), ("bold", bold)):
        if override:
            require(file_digest(Path(override).expanduser()) == bound.get(name),
                    "Font override differs from reviewed font_files")
    require(all(style.get("font") in bound for style in config["styles"].values()),
            "Declare each delivery font in font_files before approval")
    brief = config.pop("delivery")
    require(set(brief) == set(SCOPE) | {"asset_path", "variants"}, "Invalid delivery fields")
    scope = {key: identifier(brief[key], pattern, key)
             for key, pattern in zip(SCOPE, (SLUG, SKU, SLUG, HANDLE))}
    product_hash = capture(_relative_path(text(brief["asset_path"], "asset_path"), config_path.parent))
    variants = {}
    require(isinstance(brief["variants"], list) and brief["variants"], "Provide at least one variant")
    for variant in brief["variants"]:
        require(set(variant) == {"variant_id", "hook", "caption"}, "Invalid variant fields")
        key = identifier(variant["variant_id"], SLUG, "variant_id")
        require(key not in variants, "Duplicate variant_id")
        hook = variant["hook"]
        require(isinstance(hook, list) and hook and all(isinstance(s, str) and s.strip() for s in hook),
                "Hook must contain nonblank lines")
        text(variant["caption"], "caption")
        variants[key] = variant

    slides = config["slides"]
    require(isinstance(slides, list) and slides and slides[0].get("layers") and
            slides[0]["layers"][0].get("lines") == ["{hook}"],
            "Use {hook} as the first slide's first text layer")
    # Bind every background and overlaid image to its bytes; working paths and
    # requested output names never become part of the publishing handoff.
    normalized = copy.deepcopy(config)
    normalized["font_files"] = bound
    seen = set()
    for slide in normalized["slides"]:
        slide.pop("output", None)
        media = [(slide, "background")]
        media.extend((asset, "path") for asset in slide.get("asset_layers", []))
        for layer, key in media:
            digest = capture(_relative_path(text(layer[key], key), config_path.parent))
            seen.add(digest)
            layer[key] = digest
    require(product_hash in seen, "Approved product asset must appear in a slide")
    brief_hash = fingerprint({"scope": scope, "template": normalized, "variants": variants})
    scope.update(asset_sha256=product_hash, usage=USAGE, brief_sha256=brief_hash)
    return normalized if snapshot is not None else config, variants, scope


def current_grant(approval_path, scope, now):
    approval = read_json(approval_path)
    for key, value in scope.items():
        require(approval.get(key) == value, f"Approval mismatch: {key}")
    require(approval.get("status") == "approved", "Usage approval is not active")
    approval_id = identifier(approval["approval_id"], SLUG, "approval_id")
    evidence_hash = identifier(approval["evidence_sha256"], DIGEST, "evidence_sha256")
    evidence = approval_path.parent / text(approval["evidence_path"], "evidence_path")
    require(evidence.stat().st_size and file_digest(evidence) == evidence_hash,
            "Usage evidence is empty or its checksum differs")
    expiry = approval["valid_until"]
    require(expiry is None or now < utc(expiry), "Usage approval expired")
    return {"approval_id": approval_id, "evidence_sha256": evidence_hash, "valid_until": expiry}


def make_handoff(scope, grant, variant, slides):
    data = {"schema_version": HANDOFF, "platform": "tiktok", **scope, **grant, **variant, "slides": slides}
    return {**data, "creative_id": "cr_" + fingerprint(data)[:32]}


def slide_list(folder, count):
    files = [f"{number:02d}.png" for number in range(1, count + 1)]
    return [{"file": name, "sha256": file_digest(folder / name)} for name in files]


def deliver(config_path, approval_path, out, regular=None, bold=None):
    config, variants, scope = prepare(config_path)
    grant = current_grant(approval_path, scope, datetime.now(timezone.utc))
    out = out.resolve()
    require(not out.exists(), "Delivery directory exists; use a fresh directory")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        inputs = Path(tmp) / "inputs"
        inputs.mkdir()
        config, variants, frozen = prepare(config_path, inputs, regular, bold)
        require(frozen == scope, "Inputs changed before render")
        batch = Path(tmp) / "batch"
        for key, variant in variants.items():
            folder = batch / key
            template = copy.deepcopy(config)
            for number, slide in enumerate(template["slides"], 1):
                slide["output"] = str(folder / f"{number:02d}.png")
            template["slides"][0]["layers"][0]["lines"] = variant["hook"]
            photos = render_config(template, inputs, None, None)
            handoff = make_handoff(scope, grant, variant, slide_list(folder, len(photos)))
            (folder / "handoff.json").write_text(formatted(handoff), encoding="utf-8")
        require(prepare(config_path)[2] == scope, "Inputs changed during render")
        require(current_grant(approval_path, scope, datetime.now(timezone.utc)) == grant,
                "Approval changed during render")
        batch.rename(out)
    return [out / key / "handoff.json" for key in variants]


def record(config_path, approval_path, handoff_path, receipts_dir, post_id, post_url, verified):
    require(verified is True, "Confirm a human checked the live post, account and slides")
    now = datetime.now(timezone.utc)
    config, variants, scope = prepare(config_path)
    grant = current_grant(approval_path, scope, now)
    handoff = read_json(handoff_path)
    key = identifier(handoff["variant_id"], SLUG, "variant_id")
    require(key in variants, "Unapproved variant")
    expected = make_handoff(scope, grant, variants[key], slide_list(handoff_path.parent, len(config["slides"])))
    require(handoff == expected, "Rendered handoff no longer matches the approved delivery")
    identifier(post_id, POST_ID, "TikTok post ID")
    urls = {f"https://www.tiktok.com/@{scope['tiktok_handle']}/{kind}/{post_id}" for kind in ("photo", "video")}
    require(post_url in urls, "Post URL must match the approved account and exact TikTok post ID")
    receipt = {"schema_version": RECEIPT,
               **{field: handoff[field] for field in ("owner_id", "sku", "asset_id", "creative_id", "variant_id", "platform")},
               "post_id": post_id, "post_url": post_url}
    receipts_dir.mkdir(parents=True, exist_ok=True)
    path = receipts_dir / f"tiktok-{post_id}.json"
    # Link a complete file into place once. Concurrent retries share the first
    # timestamp and a different SKU or variant cannot claim the same post ID.
    with tempfile.TemporaryDirectory(dir=receipts_dir) as tmp:
        staged = Path(tmp) / "receipt.json"
        stamped = {**receipt, "verified_at": now.strftime("%Y-%m-%dT%H:%M:%SZ")}
        staged.write_text(formatted(stamped), encoding="utf-8")
        try:
            os.link(staged, path)
        except FileExistsError:
            existing = read_json(path)
            utc(existing.pop("verified_at"))
            require(existing == receipt, "Post ID already recorded for a different handoff")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    review = commands.add_parser("review", help="Show the exact scope and hashes for the rights reviewer")
    review.add_argument("config", type=Path)
    receipt = commands.add_parser("receipt", help="Record a live post you checked manually")
    receipt.add_argument("config", type=Path)
    receipt.add_argument("--approval", type=Path, required=True)
    receipt.add_argument("--handoff", type=Path, required=True)
    receipt.add_argument("--receipts-dir", type=Path, required=True)
    receipt.add_argument("--post-url", required=True)
    receipt.add_argument("--post-id", required=True)
    receipt.add_argument("--verified", action="store_true")
    args = parser.parse_args()
    try:
        if args.action == "review":
            print(formatted(prepare(args.config)[2]), end="")
        else:
            print(record(args.config, args.approval, args.handoff, args.receipts_dir, args.post_id,
                         args.post_url, args.verified))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.exit(2, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
