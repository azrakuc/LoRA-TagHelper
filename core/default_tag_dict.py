# -*- coding: utf-8 -*-
"""
組み込みDanbooruタグカテゴリ辞書およびルールベース推定定義
"""
from typing import Dict, List, Tuple

from .i18n import N_

# グループ定義 (ID, 表示名, 説明)
DEFAULT_TAG_GROUPS = [
    ("face_hair", N_("顔パーツ・髪"), N_("髪型、髪色、目、瞳色、頭部・顔の特徴パーツ")),
    ("clothing", N_("衣装・装飾・アクセサリー"), N_("服、下着、靴、靴下、帽子、メガネ、ネックレス等身につけるもの全般")),
    ("pose_action", N_("ポーズ・構図・動作・持ち物"), N_("姿勢、手の動作、画角、持ち物(holding等)、傘、武器など")),
    ("expression", N_("表情・視線"), N_("表情、感情、目線の向き(looking at viewer等)")),
    ("background_scene", N_("背景・風景・環境"), N_("背景色、場所、室内外、天候、時間帯、ライティング、エフェクト")),
    ("other", N_("その他"), N_("未分類タグ、独自タグ（常に末尾）"))
]

DEFAULT_GROUP_ORDER = [
    "face_hair",
    "clothing",
    "pose_action",
    "expression",
    "background_scene",
    "other"
]

# 組み込み主要Danbooruタグ辞書（小文字・スペース区切り）
BUILTIN_TAG_DICT: Dict[str, str] = {}

# 1. 顔パーツ・髪 (face_hair)
_FACE_HAIR_TAGS = [
    # 髪色
    "blonde hair", "black hair", "brown hair", "blue hair", "pink hair", "white hair", "silver hair",
    "red hair", "purple hair", "green hair", "orange hair", "grey hair", "dark blue hair", "light blue hair",
    "light brown hair", "platinum blonde hair", "streaked hair", "multicolored hair", "two-tone hair",
    "gradient hair", "aqua hair", "cyan hair",
    # 髪型
    "long hair", "short hair", "medium hair", "very long hair", "short twintails", "twintails",
    "ponytail", "side ponytail", "high ponytail", "low ponytail", "braid", "twin braids", "single braid",
    "side braid", "french braid", "bob cut", "pixie cut", "buzz cut", "hime cut", "ahoge", "antenna hair",
    "two side up", "half updo", "updo", "bun", "double bun", "hair buns", "messy hair", "straight hair",
    "wavy hair", "curly hair", "drill hair", "ringlets", "bangs", "blunt bangs", "swept bangs",
    "parted bangs", "crossed bangs", "hair between eyes", "asymmetrical bangs", "braided bangs",
    "forehead", "sidelocks", "hair over one eye", "hair over eyes", "low-tied long hair",
    # 目・瞳
    "blue eyes", "red eyes", "brown eyes", "green eyes", "purple eyes", "yellow eyes", "amber eyes",
    "hazel eyes", "pink eyes", "aqua eyes", "black eyes", "grey eyes", "orange eyes", "heterochromia",
    "bicolored eyes", "gradient eyes", "empty eyes", "heart-shaped pupils", "star-shaped pupils",
    "slit pupils", "glowing eyes", "tsurime", "tareme", "eyelashes", "long eyelashes",
    # 頭部・顔パーツ・特徴
    "pointy ears", "elf ears", "animal ears", "cat ears", "nekomimi", "dog ears", "fox ears", "wolf ears",
    "bunny ears", "rabbit ears", "bear ears", "horns", "demon horns", "dragon horns", "ram horns",
    "halo", "demon tail", "cat tail", "fox tail", "dog tail", "wings", "angel wings", "demon wings",
    "fangs", "sharp teeth", "mole", "mole under eye", "mole under mouth", "freckles", "beauty mark",
    "bandage on nose", "scar on face"
]

# 2. 衣装・装飾・アクセサリー (clothing)
_CLOTHING_TAGS = [
    # メイン衣装・制服・ドレス
    "school uniform", "serafuku", "sailor uniform", "blouse", "shirt", "t-shirt", "dress shirt", "collared shirt",
    "open shirt", "sleeveless shirt", "tank top", "crop top", "sweater", "turtleneck", "sleeveless sweater",
    "cardigan", "hoodie", "jacket", "coat", "blazer", "vest", "suit", "tuxedo", "dress", "sundress",
    "cocktail dress", "wedding dress", "evening gown", "maid", "maid apron", "maid uniform", "kimono",
    "yukata", "japanese clothes", "furisode", "haori", "hakama", "miko", "cheongsam", "china dress",
    "swimsuit", "one-piece swimsuit", "bikini", "micro bikini", "sling bikini", "school swimsuit",
    "competition swimsuit", "leotard", "bodysuit", "bunny suit", "playboy bunny", "santa costume",
    "nurse", "nun", "military uniform", "police uniform", "gym uniform", "buruma", "tracksuit", "pajamas",
    "nightgown", "robe", "bathrobe", "yukata", "apron", "naked apron",
    # ボトムス
    "skirt", "pleated skirt", "miniskirt", "micro skirt", "long skirt", "plaid skirt", "high-waist skirt",
    "frilled skirt", "bubble skirt", "shorts", "short shorts", "denim shorts", "pants", "jeans", "trousers",
    "leggings", "tights", "striped pants", "sweatpants",
    # 下着・インナー
    "panties", "white panties", "black panties", "striped panties", "side-tie panties", "lace panties",
    "thong", "g-string", "bra", "white bra", "black bra", "lace bra", "sports bra", "strapless bra",
    "underwear", "lingerie", "corset", "bustier", "garter straps", "garter belt", "slip", "camisole",
    "fundoshi", "sarashi",
    # レッグウェア・靴
    "socks", "white socks", "black socks", "ankle socks", "crew socks", "knee highs", "over-knee socks",
    "thighhighs", "white thighhighs", "black thighhighs", "striped thighhighs", "lace-trim thighhighs",
    "zettai ryouiki", "fishnets", "fishnet thighhighs", "fishnet tights", "pantyhose", "black pantyhose",
    "shoes", "loafers", "sneakers", "boots", "ankle boots", "knee boots", "thigh boots", "high heels",
    "pumps", "sandals", "slippers", "geta", "zori", "barefoot",
    # 頭・首・手・アクセサリー
    "hat", "beret", "cap", "witch hat", "sun hat", "beanie", "straw hat", "helmet", "headband", "hairband",
    "hair ribbon", "hair bow", "hairpin", "hair clip", "hair ornament", "hair flower", "ribbon", "neck ribbon",
    "bowtie", "necktie", "tie", "collar", "choker", "necklace", "pendant", "earrings", "piercing",
    "glasses", "sunglasses", "eyepatch", "mask", "mouth mask", "scarf", "muffler", "shawl", "cape", "capelet",
    "gloves", "fingerless gloves", "white gloves", "black gloves", "elbow gloves", "mittens", "wristband",
    "bracelet", "bangle", "armband", "ring", "belt", "buckle", "obi", "obijime", "sash", "buttons", "cuffs",
    "frills", "lace", "lace trim", "chain", "jewelry", "brooch"
]

# 3. ポーズ・構図・動作・持ち物 (pose_action)
_POSE_ACTION_TAGS = [
    # 姿勢
    "standing", "sitting", "sitting on ground", "sitting on chair", "sitting on bed", "lying", "lying on back",
    "lying on side", "lying on stomach", "kneeling", "squatting", "seiza", "yokozuwari", "wariza",
    "all fours", "bent over", "arched back", "fetal position", "upside-down", "floating", "flying",
    "falling", "jumping", "running", "walking", "dancing", "leaning forward", "leaning back",
    # 手足の動作・ポーズ
    "arm up", "arms up", "arm behind head", "arms behind back", "hands on hips", "hand on own cheek",
    "hands on own face", "hand to own mouth", "finger to mouth", "peace sign", "v arms", "w arms",
    "crossed arms", "arms outstretched", "salute", "shushing", "waving", "pointing", "reaching",
    "clapping", "spread arms", "spread legs", "crossed legs", "legs together", "lifted leg",
    "skirt lift", "shirt lift", "clothes pull", "adjusting clothes", "holding hair", "adjusting glasses",
    # 持ち物 (holding/道具/武器/小物)
    "holding", "holding book", "holding phone", "holding cup", "holding bag", "holding umbrella", "umbrella",
    "holding food", "holding weapon", "holding sword", "sword", "katana", "shield", "gun", "holding gun",
    "staff", "wand", "knife", "bow (weapon)", "instrument", "guitar", "microphone", "holding flower",
    "carrying", "hug", "hugging", "object hug", "carrying bag",
    # 身体特徴・露出
    "breasts", "large breasts", "small breasts", "medium breasts", "huge breasts", "flat chest",
    "cleavage", "navel", "bare shoulders", "bare arms", "bare legs", "collarbone", "midriff", "underboob",
    "sideboob", "ass", "thighs", "thick thighs", "toes", "foot focus",
    # 構図・アングル・画角
    "full body", "upper body", "portrait", "close-up", "extreme close-up", "cowboy shot", "wide shot",
    "from above", "from below", "from side", "from behind", "back", "profile", "dynamic angle",
    "dutch angle", "fisheye", "straight-on", "cinematic angle", "multiple views"
]

# 4. 表情・視線 (expression)
_EXPRESSION_TAGS = [
    # 表情
    "smile", "light smile", "grin", "evil smile", "smirk", "laughing", "open mouth", "parted lips",
    "closed mouth", "closed eyes", "one eye closed", "winking", "half-closed eyes", "expressionless",
    "frown", "pout", "blush", "heavy blush", "blushing", "flustered", "embarrassed", "shy", "happy",
    "excited", "cheerful", "sad", "crying", "tears", "tearing up", "angry", "annoyed", "glaring",
    "surprised", "scared", "confused", "dizzy", "sleepy", "yawning", "drooling", "sweat", "sweatdrop",
    "nervous sweat", "sigh", "smug", "depressed", "panicking", "thinking", "giggle", "ahegao",
    # 視線
    "looking at viewer", "looking away", "looking to the side", "looking back", "looking down", "looking up",
    "eye contact", "glance", "staring", "sideways glance", "averting eyes"
]

# 5. 背景・風景・環境 (background_scene)
_BACKGROUND_SCENE_TAGS = [
    # 背景種別
    "simple background", "white background", "black background", "grey background", "blue background",
    "pink background", "transparent background", "gradient background", "pattern background",
    "abstract background", "two-tone background", "monochrome", "greyscale",
    # 場所・屋内・屋外
    "indoors", "outdoors", "room", "bedroom", "classroom", "school", "hallway", "corridor", "library",
    "kitchen", "bathroom", "living room", "office", "balcony", "rooftop", "stairs", "window", "door",
    "bed", "chair", "sofa", "couch", "desk", "table", "curtains", "tatami", "pillow",
    "nature", "forest", "trees", "woods", "park", "garden", "flowers", "cherry blossoms", "field",
    "grass", "meadow", "beach", "ocean", "sea", "shore", "lake", "river", "water", "pool", "hot spring",
    "onsen", "mountains", "cave", "sky", "blue sky", "cloudy sky", "clouds", "cumulus", "starry sky",
    "night sky", "sun", "moon", "full moon", "crescent moon", "stars", "rainbow", "street", "city",
    "cityscape", "buildings", "ruins", "shrine", "torii", "temple", "church", "castle",
    # 時間・天候・ライティング・エフェクト
    "day", "night", "morning", "sunrise", "sunset", "dusk", "twilight", "rain", "raining", "snow",
    "snowing", "fog", "mist", "wind", "sunlight", "sunbeams", "light rays", "backlighting",
    "lens flare", "shadow", "drop shadow", "silhouetted", "depth of field", "blurry background",
    "bokeh", "sparkles", "light particles", "floating particles", "fire", "flames", "smoke", "petals",
    "falling petals", "leaves", "falling leaves", "feathers"
]

# 辞書登録
for t in _FACE_HAIR_TAGS:
    BUILTIN_TAG_DICT[t.lower()] = "face_hair"
for t in _CLOTHING_TAGS:
    BUILTIN_TAG_DICT[t.lower()] = "clothing"
for t in _POSE_ACTION_TAGS:
    BUILTIN_TAG_DICT[t.lower()] = "pose_action"
for t in _EXPRESSION_TAGS:
    BUILTIN_TAG_DICT[t.lower()] = "expression"
for t in _BACKGROUND_SCENE_TAGS:
    BUILTIN_TAG_DICT[t.lower()] = "background_scene"

# ルールベース推定パターン (サフィックス/プレフィックス)
# (prefix/suffix/keyword, match_type, group_id)
# match_type: 'prefix', 'suffix', 'contains', 'exact'
RULE_BASED_PATTERNS: List[Tuple[str, str, str]] = [
    # 持ち物・動作 (pose_action)
    ("holding ", "prefix", "pose_action"),
    ("carrying ", "prefix", "pose_action"),
    ("hug", "contains", "pose_action"),
    ("pose", "contains", "pose_action"),
    ("shot", "suffix", "pose_action"),
    ("view", "suffix", "pose_action"),
    ("angle", "suffix", "pose_action"),
    ("sitting", "contains", "pose_action"),
    ("standing", "contains", "pose_action"),
    ("lying", "contains", "pose_action"),
    ("kneeling", "contains", "pose_action"),
    ("squatting", "contains", "pose_action"),
    ("walking", "contains", "pose_action"),
    ("running", "contains", "pose_action"),
    ("jumping", "contains", "pose_action"),

    # 顔パーツ・髪 (face_hair)
    ("hair", "suffix", "face_hair"),
    ("eyes", "suffix", "face_hair"),
    ("ears", "suffix", "face_hair"),
    ("horns", "suffix", "face_hair"),
    ("bangs", "suffix", "face_hair"),
    ("tails", "suffix", "face_hair"),
    ("tail", "suffix", "face_hair"),
    ("pupils", "suffix", "face_hair"),
    ("eyebrows", "suffix", "face_hair"),
    ("eyelashes", "suffix", "face_hair"),

    # 衣装・装飾 (clothing)
    ("uniform", "suffix", "clothing"),
    ("dress", "suffix", "clothing"),
    ("skirt", "suffix", "clothing"),
    ("shirt", "suffix", "clothing"),
    ("suit", "suffix", "clothing"),
    ("coat", "suffix", "clothing"),
    ("jacket", "suffix", "clothing"),
    ("sweater", "suffix", "clothing"),
    ("cardigan", "suffix", "clothing"),
    ("hoodie", "suffix", "clothing"),
    ("top", "suffix", "clothing"),
    ("pants", "suffix", "clothing"),
    ("shorts", "suffix", "clothing"),
    ("jeans", "suffix", "clothing"),
    ("socks", "suffix", "clothing"),
    ("thighhighs", "suffix", "clothing"),
    ("stockings", "suffix", "clothing"),
    ("tights", "suffix", "clothing"),
    ("pantyhose", "suffix", "clothing"),
    ("shoes", "suffix", "clothing"),
    ("boots", "suffix", "clothing"),
    ("sandals", "suffix", "clothing"),
    ("slippers", "suffix", "clothing"),
    ("heels", "suffix", "clothing"),
    ("bra", "suffix", "clothing"),
    ("panties", "suffix", "clothing"),
    ("underwear", "suffix", "clothing"),
    ("lingerie", "suffix", "clothing"),
    ("bikini", "contains", "clothing"),
    ("swimsuit", "contains", "clothing"),
    ("leotard", "suffix", "clothing"),
    ("bodysuit", "suffix", "clothing"),
    ("hat", "suffix", "clothing"),
    ("cap", "suffix", "clothing"),
    ("beret", "suffix", "clothing"),
    ("ribbon", "suffix", "clothing"),
    ("bow", "suffix", "clothing"),
    ("bowtie", "suffix", "clothing"),
    ("tie", "suffix", "clothing"),
    ("necktie", "suffix", "clothing"),
    ("collar", "suffix", "clothing"),
    ("choker", "suffix", "clothing"),
    ("necklace", "suffix", "clothing"),
    ("pendant", "suffix", "clothing"),
    ("earrings", "suffix", "clothing"),
    ("ring", "suffix", "clothing"),
    ("bracelet", "suffix", "clothing"),
    ("gloves", "suffix", "clothing"),
    ("glasses", "suffix", "clothing"),
    ("sunglasses", "suffix", "clothing"),
    ("scarf", "suffix", "clothing"),
    ("apron", "suffix", "clothing"),
    ("belt", "suffix", "clothing"),
    ("costume", "suffix", "clothing"),

    # 表情・視線 (expression)
    ("smile", "contains", "expression"),
    ("grin", "contains", "expression"),
    ("smirk", "contains", "expression"),
    ("laughing", "contains", "expression"),
    ("frown", "contains", "expression"),
    ("pout", "contains", "expression"),
    ("blush", "contains", "expression"),
    ("mouth", "suffix", "expression"),
    ("lips", "suffix", "expression"),
    ("crying", "contains", "expression"),
    ("tears", "contains", "expression"),
    ("winking", "contains", "expression"),
    ("glance", "contains", "expression"),
    ("looking ", "prefix", "expression"),
    ("face", "suffix", "expression"),

    # 背景・風景 (background_scene)
    ("background", "suffix", "background_scene"),
    ("sky", "suffix", "background_scene"),
    ("room", "suffix", "background_scene"),
    ("indoors", "contains", "background_scene"),
    ("outdoors", "contains", "background_scene"),
    ("street", "suffix", "background_scene"),
    ("forest", "contains", "background_scene"),
    ("beach", "contains", "background_scene"),
    ("sea", "suffix", "background_scene"),
    ("ocean", "suffix", "background_scene"),
    ("sunlight", "contains", "background_scene"),
    ("particles", "suffix", "background_scene"),
    ("shadow", "suffix", "background_scene"),
    ("lighting", "suffix", "background_scene"),
]
