"""Read the native Create Game menu from a full-window test capture."""
import argparse
import json
from pathlib import Path
import re


def editor_state(footer, rotation_title="", rotation_actions=""):
    """Recognize the closed tab or either of the observed editor views."""
    if footer.casefold() == "set game options":
        return False, None
    if footer.casefold() == "menu":
        return True, None
    if rotation_title.casefold() == "games in rotation" and rotation_actions.casefold() == "move up or down":
        return True, "rotation"
    return None, None


def inspect(image_path, reader):
    from PIL import Image, ImageStat

    with Image.open(image_path) as raw:
        if raw.size != (1296, 759):
            return {"screen": "unknown", "reason": "requires the native 1296x759 window capture"}
        image = raw.convert("RGB")

    def recognize(box):
        output = reader(image.crop(box), use_det=False, use_cls=False)
        if output.txts and output.scores[0] >= 0.90:
            return output.txts[0].strip()
        return ""

    title = recognize((526, 86, 766, 130))
    if title.casefold() != "create game":
        return {"screen": "unknown", "title": title}
    tabs = ("Server Options", "Advanced Options", "Game Options", "Start Game")
    centers = (480, 610, 730, 830)
    shades = [ImageStat.Stat(image.crop((x - 10, 181, x + 10, 186))).mean for x in centers]
    ranks = sorted(range(4), key=lambda i: sum(shades[i]), reverse=True)
    tab = tabs[ranks[0]] if sum(shades[ranks[0]]) - sum(shades[ranks[1]]) > 120 else None
    result = {"screen": title, "tab": tab}
    if (recognize((341, 230, 491, 258)).casefold() == "game options"
            and recognize((187, 408, 345, 442)).casefold().rstrip(":") == "time limit"):
        result["tab"] = "Game Options"
        footer = recognize((480, 695, 717, 726))
        editing, row = editor_state(footer)
        if editing is None:
            editing, row = editor_state(footer, recognize((778, 228, 1001, 260)),
                                        recognize((620, 695, 849, 729)))
        result["editing"] = editing
        if row is not None:
            result["row"] = row
        elif editing is True:
            result["selected_info"] = recognize((650, 257, 802, 292))
            rows = ("rotation", "map", "mode", "layout", "score", "time", "rounds")
            shades = [sum(ImageStat.Stat(image.crop((340, y - 5, 360, y + 4))).mean) / 3
                      for y in range(276, 457, 30)]
            order = sorted(range(len(rows)), key=shades.__getitem__, reverse=True)
            result["row"] = rows[order[0]] if shades[order[0]] - shades[order[1]] >= 36 else None
        value = recognize((442, 407, 556, 445))
        match = re.fullmatch(r"(5|10|15|20|25|30)\s*min\.?", value, re.IGNORECASE)
        result["time_limit_minutes"] = int(match.group(1)) if match else None
        result["map"] = recognize((390, 285, 625, 320))
        result["mode"] = recognize((390, 317, 625, 353))
        result["layout"] = recognize((390, 348, 625, 380))
    return result


def main():
    from rapidocr import RapidOCR

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("images", type=Path, nargs="+")
    args = parser.parse_args()
    reader = RapidOCR(params={"Global.log_level": "error", "EngineConfig.onnxruntime.intra_op_num_threads": 2,
                              "EngineConfig.onnxruntime.inter_op_num_threads": 1})
    for path in args.images:
        print(json.dumps({"image": str(path), **inspect(path, reader)}))


if __name__ == "__main__":
    main()
