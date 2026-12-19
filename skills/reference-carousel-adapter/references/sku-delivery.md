# Approved SKU delivery

A publisher receives numbered PNGs and one `handoff.json` for each selected hook. Each handoff identifies the owner, SKU, product asset, destination TikTok handle, caption and approved organic usage. It lists the grant reference, expiry, evidence checksum and rendered file checksums. A separate receipt records the post verified by a person. Both commands operate on local files.

## Try the three-hook example

From the repository root, on Linux with Pillow and DejaVu Sans installed:

```bash
skill=skills/reference-carousel-adapter
demo="$skill/assets/demo-bench"
python3 "$skill/scripts/sku_delivery.py" review "$demo/carousel.json"
python3 "$skill/scripts/render_overlay.py" "$demo/carousel.json" \
  --approval "$demo/approval.json" --delivery-dir runs/bench-publish \
  --font-regular /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf
```

Declare each font in font_files before review. The demo grant pins the exact DejaVu Sans bytes. Changing fonts requires a fresh grant. Rendering uses verified private copies of all inputs. The example illustrates the fictional BENCH-01 with an original bench drawing and a synthetic grant. Open `entryway`, `fit-check` and `morning` in the delivery directory. Each contains a different opening slide and the same follow-up slide. The sample has no published post.

## Prepare an owned product

1. Copy the example config to a private working folder. Replace its image with the owner's approved product photo. Set `delivery.owner_id`, exact `sku`, `asset_id`, `asset_path` and destination `tiktok_handle` (lowercase, without @). Use the asset as a background or image layer. Add the approved variants and captions. The first slide's first text layer uses `["{hook}"]`; the renderer inserts each variant's lines. Paths are relative to the config. Output filenames follow slide order.
2. Run `review` on the config. Give the rights reviewer the actual brief, media, proposed text, destination, and the scope and hashes it prints. The owner or authorized reviewer supplies the usage record. The [example grant](../assets/demo-bench/approval.json) shows its shape. The grant must cover the exact owner, SKU, asset bytes, destination, all brief media and copy, and `tiktok-organic` usage. A grant includes an opaque `approval_id`, status `approved`, `evidence_path`, the SHA-256 of the evidence file, and `valid_until` as UTC seconds or `null` for an explicit open-ended grant. Evidence paths are relative to the grant. Retain the actual dated sign-off in private storage. The program checks the supplied grant and evidence for consistency. The reviewer establishes the authority to grant those rights.
3. Run the overlay renderer with the current grant and a fresh delivery directory. Check each slide in the indicated order and confirm the caption. Give the publisher the selected variant's folder. Any new asset, background, overlay, caption or hook requires review. A revoked, mismatched or expired grant blocks delivery.
4. After a human publishes, open the live post. Match the account, slides and caption to the chosen handoff. Copy the full canonical post URL and its exact decimal ID. Run the command below using your own paths and values.

```bash
python3 "$skill/scripts/sku_delivery.py" receipt "$config" \
  --approval "$grant" --handoff "$variant_dir/handoff.json" \
  --post-id "$post_id" --post-url "$post_url" --verified \
  --receipts-dir "$private_receipts"
```

The operator's `--verified` records the human check. The command rechecks the current grant, its evidence, slide files, approved destination and URL/ID match. It does not contact TikTok. Use one private receipts directory across publishing runs. Replaying a post returns the original receipt. Reusing its ID for another creative fails.

## Private import contract

Send only the receipt file `tiktok-<post_id>.json` to the private OS. Keep rights documents, live account exports and order or attribution records in private systems. The fields below are exhaustive.

| Field | Format |
|---|---|
| `schema_version` | Literal `creative-post-receipt/v1` |
| `owner_id`, `asset_id`, `variant_id` | Stable 1–64 character lowercase ASCII slugs. Start with a letter or digit. Subsequent characters also allow a hyphen. |
| `sku` | Case-sensitive catalog key up to 64 ASCII characters. Start with a letter or digit. Subsequent characters also allow period, underscore or hyphen. |
| `creative_id` | `cr_` plus 32 lowercase hexadecimal characters. Derived from the approved handoff contents, including final slide hashes. |
| `platform` | Literal `tiktok` |
| `post_id` | Decimal string, 1–20 digits, positive, without leading zeros. Preserve it as text. |
| `post_url` | Exact HTTPS `www.tiktok.com/@<approved_handle>/photo/<post_id>` or corresponding `/video/` URL, with no query or fragment. |
| `verified_at` | Time the operator recorded the check, in UTC with second precision (`YYYY-MM-DDTHH:MM:SSZ`). |

Use `(platform, post_id)` to deduplicate imports. Resolve `(owner_id, creative_id, variant_id)` against the expected private creative and SKU before attaching private results.
