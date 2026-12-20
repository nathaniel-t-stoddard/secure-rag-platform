"""Cut the committed excerpt (``data/sample/``) from the full public downloads (``data/public/``).

The excerpt keeps the source formats, so the same parsers read the excerpt and the full corpus:

* NIST SP 800-53 Rev. 5: an OSCAL catalog with families AC, AU, IA and IR plus five SC controls,
  without the SP 800-53A assessment objectives and methods.
* FAR: subparts 3.1, 4.4, 4.19, 24.1 and 39.1 as plain HTML ``<article>`` elements, with the site's
  navigation, scripts and definition tooltips removed.

Usage: ``rag-sample [--public data/public] [--out data/sample]``
"""

from __future__ import annotations

import argparse
import json
from html import escape
from pathlib import Path
from typing import Any

from selectolax.lexbor import LexborHTMLParser, LexborNode

from app.core.config import REPO_ROOT

NIST_FAMILIES = {"ac", "au", "ia", "ir"}
NIST_EXTRA_CONTROLS = {"sc-7", "sc-8", "sc-12", "sc-13", "sc-28"}
FAR_SUBPARTS = {"3": ["3.1"], "4": ["4.4", "4.19"], "24": ["24.1"], "39": ["39.1"]}
KEEP_PART_NAMES = {"statement", "item", "guidance"}
KEEP_ATTRS = {"id", "data-part", "data-part-number"}


def _trim_control(control: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {k: control[k] for k in ("id", "class", "title") if k in control}
    out["props"] = _keep_props(control)
    params = [_trim_param(prm) for prm in control.get("params", [])]
    if params:
        out["params"] = params
    out["parts"] = [_trim_part(p) for p in control.get("parts", []) if p.get("name") in KEEP_PART_NAMES]
    if control.get("controls"):
        out["controls"] = [_trim_control(c) for c in control["controls"]]
    return out


def _keep_props(obj: dict[str, Any]) -> list[dict[str, Any]]:
    """Only the props the parser reads: the display label and the withdrawn status."""
    return [
        {"name": p["name"], "value": p["value"]}
        for p in obj.get("props", [])
        if (p.get("name") == "label" and p.get("class") not in ("sp800-53a", "zero-padded"))
        or p.get("name") == "status"
    ]


def _trim_param(param: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"id": param["id"]}
    if "label" in param:
        out["label"] = param["label"]
    if "select" in param:
        out["select"] = {k: param["select"][k] for k in ("how-many", "choice") if k in param["select"]}
    return out


def _trim_part(part: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {k: part[k] for k in ("id", "name", "prose") if k in part}
    props = _keep_props(part)
    if props:
        out["props"] = props
    kids = [_trim_part(p) for p in part.get("parts", []) if p.get("name") in KEEP_PART_NAMES]
    if kids:
        out["parts"] = kids
    return out


def cut_nist(src: Path, dest: Path) -> int:
    catalog = json.loads(src.read_text())["catalog"]
    groups = []
    for group in catalog["groups"]:
        controls = [
            _trim_control(c)
            for c in group.get("controls", [])
            if group["id"] in NIST_FAMILIES or c["id"] in NIST_EXTRA_CONTROLS
        ]
        if controls:
            groups.append(
                {"id": group["id"], "class": group.get("class"), "title": group["title"], "controls": controls}
            )
    meta = catalog["metadata"]
    excerpt = {
        "catalog": {
            "uuid": catalog["uuid"],
            "metadata": {
                "title": meta["title"],
                "version": meta.get("version"),
                "remarks": "Excerpt for secure-rag-platform: families AC, AU, IA, IR and controls "
                "SC-7, SC-8, SC-12, SC-13, SC-28, without assessment objectives. Public domain (NIST).",
            },
            "groups": groups,
        }
    }
    dest.write_text(json.dumps(excerpt, indent=1, ensure_ascii=False) + "\n")
    return sum(len(g["controls"]) for g in groups)


def _clean(node: LexborNode) -> str:
    """Serialize an article with only structural attributes; links and tooltips become plain text."""
    for el in node.traverse(include_text=False):
        for attr in list(el.attributes):
            if attr not in KEEP_ATTRS:
                del el.attrs[attr]
    for tag in ("script", "style", "nav", "button"):
        for el in node.css(tag):
            el.decompose()
    for el in node.css("a"):
        el.unwrap()
    return node.html or ""


def cut_far(src: Path, dest: Path, part: str, subparts: list[str]) -> int:
    tree = LexborHTMLParser(src.read_text(encoding="utf-8"))
    articles = []
    for subpart in subparts:
        node = tree.css_first(f'article[id="FAR_Subpart_{subpart.replace(".", "_")}"]')
        if node is None:
            raise RuntimeError(f"FAR subpart {subpart} not found in {src.name}")
        articles.append(_clean(node))
    title = f"FAR Part {part} (excerpt: subparts {', '.join(subparts)})"
    dest.write_text(
        "<!DOCTYPE html>\n"
        f'<html lang="en"><head><meta charset="utf-8"><title>{escape(title)}</title></head><body>\n'
        f'<article id="FAR_Part_{part}" data-part="part" data-part-number="{part}">\n'
        + "\n".join(articles)
        + "\n</article></body></html>\n",
        encoding="utf-8",
    )
    return len(articles)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--public", type=Path, default=REPO_ROOT / "data/public")
    ap.add_argument("--out", type=Path, default=REPO_ROOT / "data/sample")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    n = cut_nist(args.public / "nist-sp800-53r5-catalog.json", args.out / "nist-sp800-53r5-excerpt.json")
    print(f"NIST: {n} controls")
    for part, subparts in FAR_SUBPARTS.items():
        cut_far(args.public / f"far-part-{part}.html", args.out / f"far-part-{part}-excerpt.html", part, subparts)
        print(f"FAR part {part}: subparts {', '.join(subparts)}")


if __name__ == "__main__":
    main()
