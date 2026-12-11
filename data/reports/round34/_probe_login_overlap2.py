import sys
from pathlib import Path
ROOT = Path(r"D:/xiix")
sys.path.insert(0, str(ROOT))
from scripts.verify_real_mode import RealPerceptionRunner
from scripts.audit_missing_target_frames import read_frame

runner = RealPerceptionRunner("assets/templates", "auto")
def texts_of(p):
    frame = read_frame(Path(p))
    perc = runner.perceive(frame)
    return [h["text"] if isinstance(h, dict) else h.text for h in (perc.get("ocr") or [])], perc.get("screen_id")

target = ROOT/"data/reports/objective_rounds/objective_011_final_handoff/live_session/frame_34_after_elevated_f.png"
login_dir = ROOT/"data/real_frames/login_live_20261129"

tt, tp = texts_of(target)
print("TARGET:", target.name, "-> screen:", tp)
print("  texts:", tt)
print()
login_words = set()
for p in sorted(login_dir.glob("*.png")):
    tx, sc = texts_of(p)
    print("  LOGIN", p.name, "-> screen:", sc, "| texts:", tx[:14])
    login_words |= set(tx)
print()
tw = set(tt)
print("登录语料词数:", len(login_words), " 目标帧词数:", len(tw))
print("交集:", sorted(login_words & tw))
print("目标帧独有词:", sorted(tw - login_words))
