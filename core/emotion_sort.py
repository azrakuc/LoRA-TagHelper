"""表情の行を喜怒哀楽の順に並べる（v0.15）。civitai-tagwork の「AIで感情順に並べ替える」の取り込み。

分類は「グループ（EMOTION_GROUPS の順）と、感情の強さ（1〜5）」で、グループ → 強さ → 名前 → タグの順に並べる。
AI に分類させる（classify_with_ai）か、AI を使わずにタグと名前の言葉で分類する（classify_by_words）。
並べ替えはどちらもここで行う（AI には分類だけを返させる）。
"""

import json
import re
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .tag_dictionary import normalize_tag
from .tag_parser import parse_tags
from .tag_set import TagSetEntry

# 並べる順。番号は 1 から（AI への指示にも使う）
EMOTION_GROUPS = [
    "平常・思考", "喜び・笑顔", "照れ", "悲しみ・涙", "怒り・不満・嫌悪", "驚き・動揺・不安", "その他・感情なし",
]
NEUTRAL, JOY, SHY, SAD, ANGRY, SURPRISE, OTHER = range(1, len(EMOTION_GROUPS) + 1)
DEFAULT_INTENSITY = 3
MIN_INTENSITY, MAX_INTENSITY = 1, 5
AI_BATCH_SIZE = 40     # 1 回の AI の要求で分類する行の数（最大出力トークンに収まる数）

Classification = Tuple[int, int]     # (グループの番号, 強さ)

# ---- AI を使わない分類 ----
# タグ → (グループ, 重み, 強さ)。重みの合計が大きいグループにする（頬の赤みなど、どの感情にも付くタグは軽くする）
_TAG_WORDS: Dict[str, Tuple[int, int, int]] = {}


def _words(group: int, weight: int, intensity: int, tags: str) -> None:
    _TAG_WORDS.update((tag.strip(), (group, weight, intensity)) for tag in tags.split(","))


_words(NEUTRAL, 3, 1, "expressionless,serious,sleepy,sleeping,peaceful,jitome")
_words(NEUTRAL, 3, 2, "thinking")
_words(NEUTRAL, 3, 1, "zzz,tired")
_words(JOY, 2, 2, "smile,light smile,:3,smug,smirk,proud,cheerful")
_words(JOY, 1, 3, ":d,;d,open mouth smile")
_words(JOY, 3, 3, "grin,doyagao,singing")
_words(JOY, 4, 4, "happy,happy smile,joyful,laughing,^o^,^ ^,+ +")
_words(SHY, 1, 2, "blush,nose blush,red cheek")
_words(SHY, 4, 2, "shy,bashful")
_words(SHY, 4, 3, "embarrassed,shame")
_words(SHY, 5, 5, "full-face blush")
_words(SAD, 3, 2, "sad,lonely,unhappy,melancholy,gloomy,disappointed,a little sad,sad smile")
_words(SAD, 4, 3, "tearful,tearing up,tears,devastated")
_words(SAD, 5, 4, "crying")
_words(SAD, 5, 5, "sobbing,streaming tears,crying with eyes open")
_words(SAD, 3, 2, "sigh,lamentation")
_words(ANGRY, 3, 2, "pout,grumpy,sulky look,annoyed,a little angry,frown")
_words(ANGRY, 4, 3, "angry,glaring,disgust,scowl,grimace,v-shaped eyebrows,anger vein")
_words(ANGRY, 4, 5, "shouting,clenched teeth")
_words(ANGRY, 3, 2, "bored,displeased,dissatisfied,stern")
_words(ANGRY, 4, 5, "furious")
_words(SURPRISE, 3, 2, "nervous,uneasiness,sweat,sweat marks,sweatdrop,a puzzled look,perplexed,confused")
_words(SURPRISE, 4, 3, "surprised,upset,stunned,pale face,worried,scared")
_words(SURPRISE, 5, 4, "amazed,astonished,shocked")
_words(SURPRISE, 3, 2, "disconcerted,stressed,wince")
_words(SURPRISE, 4, 3, "frightened,afraid")

# 名前に含まれる言葉（利用者が付けた名前なので、タグより重くする）
_NAME_WORDS = [
    (NEUTRAL, "無表情|真剣|睡眠|眠り|お眠|寝顔|平和|思考|疲労"),
    (SHY, "照れ|恥|はにかみ"),
    (SAD, "泣|涙|悲|寂し|落ち込|がっかり|沈み|憂鬱|暗い|不幸|嘆|溜息"),
    (ANGRY, "怒|不満|不機嫌|不快|冷徹|飽き|睨|膨れ|ふくれ|しかめ|嫌悪|イライラ|オコ|ジト"),
    (SURPRISE, "驚|びっくり|衝撃|放心|動揺|不安|困|神経質|青ざめ|しょぼん|怯|恐|当惑|狼狽|ストレス"),
    (JOY, "笑|喜|幸せ|幸福|ドヤ|自慢|ニヤ|歌唱"),
]
_NAME_WEIGHT = 8


def classify_by_words(entry: TagSetEntry) -> Classification:
    """タグと名前の言葉で分類する。どれにも当たらなければ「その他」。"""
    scores: Dict[int, int] = {}
    intensities: Dict[int, int] = {}
    for tag in parse_tags(entry.tags):
        word = _TAG_WORDS.get(normalize_tag(tag))
        if word:
            group, weight, intensity = word
            scores[group] = scores.get(group, 0) + weight
            intensities[group] = max(intensities.get(group, MIN_INTENSITY), intensity)
    # 名前は括弧の前（「照れ笑顔 (smile, shame)」の「照れ笑顔」）を見る。最初に当たった言葉のグループにする
    label = re.split(r"[(（]", entry.name)[0]
    for group, pattern in _NAME_WORDS:
        if re.search(pattern, label):
            scores[group] = scores.get(group, 0) + _NAME_WEIGHT
            break
    if not scores:
        return OTHER, DEFAULT_INTENSITY
    best = max(scores, key=lambda group: (scores[group], -group))
    return best, intensities.get(best, DEFAULT_INTENSITY)


# ---- AI による分類 ----
AI_SYSTEM_PROMPT = f"""入力は顔の表情の一覧です。各行は「番号|名前|タグ」です。
各行を次のグループのどれか 1 つに分類し、さらにグループ内での感情の強さを {MIN_INTENSITY}(弱い・控えめ)〜{MAX_INTENSITY}(強い・大きい)で付けてください。

グループ:
""" + "\n".join(f"{number}. {name}" for number, name in enumerate(EMOTION_GROUPS, 1)) + f"""

ルール:
- 名前だけで決めず、名前とタグの両方から主な感情を判断する。
- 複数の感情を含む場合は、最も強く表れている感情のグループにする。
- 判断できない行、歌唱・キス・舌出しなど感情表現が主目的でない行は「{EMOTION_GROUPS[-1]}」({OTHER})にする。
- 照れ(blush, shy, bashful, shame などが中心)は「喜び・笑顔」ではなく「照れ」にする。

出力は {{"r": [[番号, グループ番号, 強さ], ...]}} の JSON だけ。全ての番号を 1 回ずつ含めること。"""

AI_SCHEMA = {
    "type": "object",
    "properties": {"r": {"type": "array", "items": {"type": "array", "items": {"type": "integer"}}}},
    "required": ["r"],
}


def ai_request_count(count: int) -> int:
    return (count + AI_BATCH_SIZE - 1) // AI_BATCH_SIZE


def parse_ai_classifications(text: str) -> Dict[int, Classification]:
    """AI の応答から {番号: (グループ, 強さ)} を取り出す。不正な項目は無視し、JSON でなければ ValueError。"""
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    data = json.loads(cleaned)
    rows = data.get("r") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise ValueError("the response has no list")
    result = {}
    for row in rows:
        try:
            number, group, intensity = int(row[0]), int(row[1]), int(row[2])
        except (TypeError, ValueError, IndexError, KeyError):
            continue
        if 1 <= group <= OTHER:
            result[number] = (group, min(max(intensity, MIN_INTENSITY), MAX_INTENSITY))
    return result


def classify_with_ai(entries: Sequence[TagSetEntry], provider, tracker=None,
                     cancelled: Optional[Callable[[], bool]] = None,
                     progress: Optional[Callable[[int, int], None]] = None) -> Optional[List[Classification]]:
    """AI に分類させる（別スレッドで動かせる）。中止されたら None。応答にない行は、言葉で分類する。

    送る前に tracker.check()（1 分・1 日の上限）、送った後に tracker.record() で、AIタグ補完と同じ記録に数える。
    通信の失敗などは例外のまま投げる。
    """
    found: Dict[int, Classification] = {}
    for start in range(0, len(entries), AI_BATCH_SIZE):
        if cancelled is not None and cancelled():
            return None
        if tracker is not None:
            tracker.check()
        lines = "\n".join(f"{start + i}|{e.name}|{e.tags}"
                          for i, e in enumerate(entries[start:start + AI_BATCH_SIZE]))
        try:
            result = provider.generate(AI_SYSTEM_PROMPT, lines, schema=AI_SCHEMA)
        except Exception as error:
            if tracker is not None and getattr(error, "usage", None) is not None:
                tracker.record(error.usage, getattr(error, "requests", 1))
            raise
        if tracker is not None:
            tracker.record(result.usage, result.requests)
        found.update(parse_ai_classifications(result.text))
        if progress is not None:
            progress(min(start + AI_BATCH_SIZE, len(entries)), len(entries))
    if cancelled is not None and cancelled():
        return None
    return [found.get(index) or classify_by_words(entry) for index, entry in enumerate(entries)]


def emotion_order(entries: Sequence[TagSetEntry], classes: Sequence[Classification]) -> List[int]:
    """並べ替えた順の、元の番号の一覧。"""
    return sorted(range(len(entries)), key=lambda i: (*classes[i], entries[i].name, entries[i].tags, i))


__all__ = [
    "AI_BATCH_SIZE", "EMOTION_GROUPS", "ai_request_count", "classify_by_words", "classify_with_ai", "emotion_order",
    "parse_ai_classifications",
]
