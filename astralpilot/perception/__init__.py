"""perception 包：拍完之后的「认一认」。"""

from astralpilot.perception.assets import AssetStore, ScreenAsset, TemplateAsset
from astralpilot.perception.matcher import MatcherConfig, MatchStats, TemplateMatcher
from astralpilot.perception.ocr import OcrConfig, OcrEngine, OcrStats

__all__ = [
    "AssetStore",
    "ScreenAsset",
    "TemplateAsset",
    "MatcherConfig",
    "MatchStats",
    "TemplateMatcher",
    "OcrConfig",
    "OcrEngine",
    "OcrStats",
]
