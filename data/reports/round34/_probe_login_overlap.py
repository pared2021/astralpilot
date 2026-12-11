import json, sys
from pathlib import Path
ROOT = Path(r"D:/xiix")
sys.path.insert(0, str(ROOT))
from astralpilot.core.config import Config
from astralpilot.core.types import Frame
from astralpilot.runtime.bootstrap import build_perception, build_screen_graph
from astralpilot.perception.assets import AssetStore
import cv2

cfg = Config.load()
graph = build_screen_graph(cfg)
store = AssetStore(root=Path("assets/templates").resolve(), namespaces=("real",))
store.load_index(force=True)
perception = build_perception(cfg, store, graph)

target = ROOT/"data/reports/objective_rounds/objective_011_final_handoff/live_session/frame_34_after_elevated_f.png"
login_dir = ROOT/"data/real_frames/login_live_20261129"
login_frames = sorted(login_dir.glob("*.png")) if login_dir.is_dir() else []

def texts_of(p):
    img = cv2.imread(str(p))
    if img is None: return None
    perc = perception.perceive(Frame(image=img))
    return [h.text for h in perc.texts]

t = texts_of(target)
print("TARGET frame_34_after_elevated_f.png  texts:", t)
print()
lt = {}
for p in login_frames:
    tx = texts_of(p)
    if tx is None: continue
    lt[p.name] = tx
print("REAL LOGIN CORPUS files:", len(lt))
for name, tx in list(lt.items())[:4]:
    print("  ", name, "->", tx[:24])
print()
login_words = set()
for tx in lt.values(): login_words |= set(tx)
target_words = set(t or [])
print("login corpus 词数:", len(login_words), " target 词数:", len(target_words))
print("交集:", sorted(login_words & target_words))
print("target 独有词（示例 40）:", sorted(target_words - login_words)[:40])
