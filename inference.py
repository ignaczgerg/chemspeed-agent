
#!/usr/bin/env python3
"""Watch a SQLite-backed reaction queue, run image-based inference,
update the selected reaction table with the outcome, then loop forever.

Changes versus the original version
----------------------------------
*   **Table-agnostic** - pass `--table reactions | multi_reactions …` at runtime or
    set `TABLE_NAME` env-var; a small whitelist guards against injection.
*   All SQL statements now interpolate the validated `TABLE` variable.
*   Extra logging and small clean-ups, original numerical logic unchanged.

Example
-------
```
python inference.py \
    --table multi_reactions \
    --db-path chemspeed.db \
    --unet-ckpt models/unet_best.pth \
    --radnet-ckpt models/best.pt
```
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import time
from pathlib import Path
from typing import Final

import torch
import segmentation_models_pytorch as smp
from PIL import Image  # noqa: F401  - kept for backward compatibility
from tqdm import tqdm

from config import num_classes, target_size
from model import PretrainedModel
from utils import parse_image

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

ALLOWED_TABLES: Final[set[str]] = {"reactions", "multi_reactions"}

def safe_table_name(name: str | None) -> str:
    """Return a validated table name (defaulting to env→reactions)."""
    tbl = name or os.getenv("TABLE_NAME", "reactions")
    if tbl not in ALLOWED_TABLES:
        raise ValueError(f"Unknown/unsafe table name: {tbl!r}")
    return tbl


def load_models(unet_ckpt: str | None, radnet_ckpt: str, device: torch.device):
    """Load U-Net (segmentation) and RadNet (classification) weights."""

    # U-Net - optional
    seg_model = None
    if unet_ckpt and Path(unet_ckpt).is_file():
        seg_model = smp.Unet(
            encoder_name="resnet34",
            encoder_weights=None,
            in_channels=1,
            classes=2,
            activation=None,
        )
        seg_sd = torch.load(unet_ckpt, map_location="cpu")
        seg_model.load_state_dict(seg_sd)
        seg_model = seg_model.to(device).eval()

    # RadNet - mandatory
    cls_model = PretrainedModel(num_classes=num_classes, target_size=target_size).to(device)
    rad_sd = torch.load(radnet_ckpt, map_location=device)
    cls_model.load_state_dict(rad_sd["model_state_dict"])
    cls_model = cls_model.eval()

    return seg_model, cls_model


def main() -> None:
    p = argparse.ArgumentParser(description="Offline inference for ImagesTransferred reactions")
    p.add_argument("--table", help="reaction table to use", default=None)
    p.add_argument("--db-path", default="chemspeed.db")
    p.add_argument("--unet-ckpt", default="wandb/latest-run/files/unet_best.pth")
    p.add_argument("--radnet-ckpt", default="wandb/latest-run/files/best.pt")
    p.add_argument("--threshold", type=float, default=0.5, help="film-positive probability threshold")
    p.add_argument("--delay", type=int, default=1, help="seconds after folder appears before processing")
    p.add_argument("--margin", type=int, default=0, help="margin passed to parse_image")
    p.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
    args = p.parse_args()

    TABLE = safe_table_name(args.table)
    print(f"[inference] using table: {TABLE}")

    device = torch.device(args.device)
    seg_model, cls_model = load_models(args.unet_ckpt, args.radnet_ckpt, device)

    conn = sqlite3.connect(args.db_path, check_same_thread=False)
    cursor = conn.cursor()

    SELECT_JOBS_SQL = f"""
        SELECT ReactionID, ImageFolder
          FROM {TABLE}
         WHERE Status = 'ImagesTransferred'
      ORDER BY ReactionID ASC
         LIMIT 1;
    """
    UPDATE_DONE_SQL = f"""
        UPDATE {TABLE}
           SET RealOutcome = ?, Status = 'Finished'
         WHERE ReactionID = ?;
    """

    while True:
        # ------------------------------------------------------------------
        # 1) find the newest *ImagesTransferred* reaction
        # ------------------------------------------------------------------
        cursor.execute(SELECT_JOBS_SQL)
        row = cursor.fetchone()
        if row is None:
            print("No ImagesTransferred reactions - sleeping 10 s…")
            time.sleep(10)
            continue

        reaction_id, img_folder = row
        print(f"[{reaction_id}] folder = {img_folder}")

        while not Path(img_folder).is_dir():
            print("  - folder not present yet; sleeping 5 s…")
            time.sleep(5)
        print(f"  - folder detected; waiting extra {args.delay}s for copying…")
        time.sleep(args.delay)


        film_count, total = 0, 0
        for fname in sorted(os.listdir(img_folder)):
            if not fname.lower().endswith((".tiff", ".png")):
                continue
            img_t, mask_t = parse_image(
                str(Path(img_folder, fname)),
                target_size,
                force_reprocess=False,
                seg_model=seg_model,
                use_roi=seg_model is not None,
                margin=args.margin,
                device=device,
            )

            
            liq_np  = (mask_t[0].cpu().numpy() * 255).astype("uint8")
            film_np = (mask_t[1].cpu().numpy() * 255).astype("uint8")
            Image.fromarray(liq_np).save(Path(img_folder) / f"{Path(fname).stem}_liquid_mask.png")
            Image.fromarray(film_np).save(Path(img_folder) / f"{Path(fname).stem}_film_mask.png")

            x = img_t.unsqueeze(0).to(device)
            m = mask_t.unsqueeze(0).to(device)
            with torch.no_grad():
                pred = int(cls_model((x, m)).argmax(dim=1).item())
            
            if pred == 1:
                film_count += pred
            
            total += 1
            label = "film-positive" if pred else "film-negative"
            print(f"    {fname}: {label} | {pred}")

        ratio = film_count / total if total else 0.0
        outcome = int(ratio > args.threshold)
        print(f"Result: {film_count}/{total} frames positive (ratio={ratio:.3f}) ---> outcome={outcome}")

        # give external systems a chance to sync files
        print("Waiting 5 s before DB update…")
        for _ in tqdm(range(5), desc="sleep", unit="s"):
            time.sleep(1)

        try:
            cursor.execute(UPDATE_DONE_SQL, (outcome, reaction_id))
            conn.commit()
            print(f"[+] Reaction {reaction_id} updated to Finished; looping.")
        except Exception as exc:
            print("[-] DB update failed:", exc)
            time.sleep(1)
            # on failure we *do not* mark the row Finished will retry


if __name__ == "__main__":
    main()
