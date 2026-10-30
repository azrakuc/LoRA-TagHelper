#!/usr/bin/env python3
"""Wiki由来の候補辞書を、LoRA-TagHelperのソート向けに補正する。
usage: python refine_tag_dictionary.py --input tag_dictionary_seed.json --overrides refine_overrides.json --output tag_dictionary_refined.json
処理順: 1) remove  2) move_by_regex  3) attire を正規表現で細分  4) force(手動リスト)で上書き  5) 色バリアント展開  6) 検証
"""
import argparse, json, re, datetime
from collections import OrderedDict

def norm(t): return re.sub(r"\s+", " ", t.strip().lower().replace("_", " "))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True); ap.add_argument("--overrides", required=True)
    ap.add_argument("--output", required=True, help="アプリ用(大分類)")
    ap.add_argument("--detail-output", help="詳細分類のみの辞書(任意)")
    a = ap.parse_args()
    seed = json.load(open(a.input, encoding="utf-8")); ov = json.load(open(a.overrides, encoding="utf-8"))
    order = ov["category_order"]
    tag2cat = OrderedDict()                       # 正規化タグ -> カテゴリ
    for cid, c in seed["categories"].items():
        for t in c["tags"]: tag2cat.setdefault(norm(t), cid)
    for t in ov.get("remove", []): tag2cat.pop(norm(t), None)
    for r in ov.get("move_by_regex", []):
        rx = re.compile(r["regex"])
        for t, c in list(tag2cat.items()):
            if c in r["from"] and rx.search(t): tag2cat[t] = r["to"]
    split = [(c, re.compile(p)) for c, p in ov["attire_split"]]
    for t, c in list(tag2cat.items()):
        if c == "attire":
            for cid, rx in split:
                if rx.search(t): tag2cat[t] = cid; break
    for cid, tags in ov["force"].items():          # 手動リストが最優先
        for t in tags: tag2cat[norm(t)] = cid
    for cid, nouns in ov["variant_nouns"].items():  # 「色 + 名詞」展開
        for n in nouns:
            for col in ov["variant_colors"]:
                tag2cat.setdefault(norm(f"{col} {n}"), cid)
    cats = OrderedDict((cid, []) for cid in order)
    for t, c in tag2cat.items():
        cats.setdefault(c, []).append(t)
    labels = {**{k: v.get("label", k) for k, v in seed["categories"].items()}, **ov.get("labels", {}), "other": "その他"}
    out = {"version": 1, "updated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "category_order": order,
           "categories": {c: {"label": labels.get(c, c), "tags": sorted(set(cats[c]), key=cats[c].index),
                              **({"position": "keep"} if c == "other" else {})} for c in order},
           "aliases": seed.get("aliases", {}), "other": {"position": "keep"}, "rules": seed.get("rules", {})}
    # 検証: カテゴリ重複なし / 全サブカテゴリがいずれかの大分類に属する
    seen = {}
    for c, v in out["categories"].items():
        for t in v["tags"]:
            assert t not in seen, f"duplicate {t}: {seen[t]} / {c}"; seen[t] = c
    assert set(out["categories"]) == set(order)
    if a.detail_output:
        json.dump(out, open(a.detail_output, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    # 大分類へ集約: tags はサブカテゴリ順に連結、subcategories に内訳を保持
    groups = ov["groups"]
    grouped = [s for _, _, subs in groups for s in subs]
    assert sorted(grouped + ["other"]) == sorted(order), "groups と category_order の不一致"
    gcats = OrderedDict()
    for gid, glabel, subs in groups:
        gcats[gid] = {"label": glabel, "tags": [t for s in subs for t in out["categories"][s]["tags"]],
                      "subcategories": OrderedDict((s, {"label": out["categories"][s]["label"],
                                                         "tags": out["categories"][s]["tags"]}) for s in subs)}
    gcats["other"] = {"label": "その他", "tags": [], "position": "keep"}
    final = {**out, "category_order": [g for g, _, _ in groups] + ["other"], "categories": gcats}
    json.dump(final, open(a.output, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for g, v in gcats.items(): print(f"{g:12} {len(v['tags']):5}  ({', '.join(v.get('subcategories', {}))})")
    print("total", len(seen))

if __name__ == "__main__": main()
