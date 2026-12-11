#!/usr/bin/env python3
import json
from pathlib import Path
ROOT = Path(r"D:\xiix")
d = json.loads((ROOT / "data/reports/round34/eval_weak_206_after_reject_nn_only.json").read_text(encoding="utf-8"))
frames = d["frames"]
diff = [f for f in frames if f.get("primary") != f.get("screen_id")]
print("primary != screen_id:", len(diff))
for f in diff:
    print("  ", f["path"].split(chr(92))[-1], "screen=", f["screen_id"], "primary=", f["primary"], "label=", f["label"])
import hashlib
for f in frames:
    if f["path"].split(chr(92))[-1] in ("dp_02_assign.png","frame_12_world_initial.png","frame_34_after_elevated_f.png",
                                        "frame_45_map_tab2.png","frame_46_map_tab3.png","frame_47_map_zoom.png","m2_01_confirm.png"):
        rel = str(Path(f["path"]).relative_to(ROOT)).replace("\\", "/")
        print(rel, f["sha256"][:16], f["label"], "->", f["screen_id"], f["primary"])
