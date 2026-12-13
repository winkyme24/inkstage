"""Generate invented review books with the same registry entry used by the API."""

import argparse
from dataclasses import replace
from pathlib import Path
from uuid import UUID

from app.outputs.contracts import ExportOptions
from app.outputs.registry import file_output
from app.services.output_data import LayoutMark, NovelLayoutSettings
from tests.test_novel_output import context, scene


def samples():
    yield (
        "short",
        context(
            [scene(1, "灯亮了。\n她把钥匙收进口袋。", title="门廊")],
            settings=NovelLayoutSettings(title="窗前的灯", author="样稿"),
        ),
    )
    volumes = [
        scene(1, "船开了。\n天色渐明。", title="启程"),
        scene(2, "他抬头看了看天。", title="等风"),
        scene(3, "船靠了岸。", title="归来"),
    ]
    yield (
        "volumes",
        context(
            volumes,
            marks=(
                LayoutMark(scene_id=volumes[0].id, start="volume", volume_title="出海"),
                LayoutMark(
                    scene_id=volumes[2].id, start="volume", volume_heading="卷二　归港"
                ),
            ),
            settings=NovelLayoutSettings(
                title="两段航程", synopsis="旅途记事。\n\n前言到此。", author="样稿"
            ),
        ),
    )
    odd = [
        scene(
            1, "开头\n\n　　\n　　普通缩进\n　　　　深缩进\n\t制表符\n", title="起笔"
        ),
        scene(
            2,
            "# 旧题\n1. 原样\n> 括号 [字]、* _ ` < & >\n"
            "𠀀🙂\n去掉\ufffe\uffff\x0b再读。",
        ),
        scene(3, "场景之间有分隔。"),
        scene(4, None, title="尚无正文"),
        scene(5, "还未排序。", placed=False, title="未排入的场景"),
        scene(6, "这段不导出。", title="省略"),
    ]
    yield (
        "odd-cases",
        context(
            odd,
            marks=(
                LayoutMark(
                    scene_id=odd[0].id,
                    start="volume",
                    volume_heading="卷一　原题 ",
                    heading="第三十七回　原题 ",
                ),
                LayoutMark(scene_id=odd[1].id, start="continue"),
                LayoutMark(scene_id=odd[2].id, start="join"),
                LayoutMark(scene_id=odd[5].id, left_out=True),
            ),
            settings=NovelLayoutSettings(
                title="不同符号的试读稿\n副标题", scene_break="mark"
            ),
        ),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    destination = parser.parse_args().output
    destination.mkdir(parents=True, exist_ok=True)
    renderer = file_output("novel")
    for index, (name, book) in enumerate(samples(), 1):
        book = replace(book, project_id=UUID(int=index))
        for fmt in ("docx", "epub"):
            exported = renderer.render(book, fmt, ExportOptions())
            (destination / f"{name}.{fmt}").write_bytes(exported.content)


if __name__ == "__main__":
    main()
