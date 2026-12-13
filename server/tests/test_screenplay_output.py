from dataclasses import replace
from io import BytesIO
from xml.etree.ElementTree import fromstring
from zipfile import ZipFile

import pytest

from app.outputs.contracts import ExportOptions
from app.outputs.registry import file_output
from app.services.output_data import LayoutMark, ScreenplayLayoutSettings
from app.services.scene_assembly import AssemblyReport
from tests.test_novel_output import context, scene
from tests.test_novel_publication import W, word_styles, word_text


@pytest.mark.parametrize(
    ("numbering", "last_number", "unplaced_number"),
    [("continuous", 3, 4), ("per_episode", 1, 1)],
)
def test_screenplay_word_and_text_keep_the_same_script(
    numbering, last_number, unplaced_number
):
    first = scene(
        1,
        "场景：站台　夜　外\r\n风起。\n"
        "阿苇 (低声): 等等。  \n"
        "墙上贴着：临时停靠\n【转场】\n\n场景：车厢　夜　内\n阿苇（画外音）：那一次。 ",
    )
    second = scene(2, "场景：门厅　日　内\n△ 雨停。")
    omitted = scene(3, "Invented omitted text")
    missing = scene(4, None)
    stray = scene(5, "内景　月台　日\n△ 候车。", placed=False)
    ctx = context(
        [first, second, omitted, missing, stray],
        marks=(
            LayoutMark(scene_id=first.id, start="chapter", heading="第三集　旧站"),
            LayoutMark(scene_id=second.id, start="chapter", title="回程"),
            LayoutMark(scene_id=omitted.id, left_out=True),
        ),
        report=AssemblyReport(
            not_chosen=[missing.id], unfinished=[first.id], unplaced=[stray.id]
        ),
    )
    ctx = replace(
        ctx,
        form="screenplay",
        settings=ScreenplayLayoutSettings(
            title="示例剧本",
            author="示例作者",
            synopsis="梗概",
            note="说明",
            scene_numbering=numbering,
            text_encoding="gb18030",
        ),
        words={**ctx.words, "speakers": "人物"},
        speakers={"阿苇": "阿苇"},
        prose_changed=(second.id,),
    )
    renderer = file_output("screenplay")
    report = renderer.report(ctx)
    assert report.not_adapted == [missing.id]
    assert report.prose_changed == [second.id]
    assert report.unfinished == [first.id]
    assert report.left_out == [omitted.id]
    assert [(entry.scene_id, entry.lines) for entry in report.doubtful_lines] == [
        (first.id, [4])
    ]
    expected = [
        "第三集　旧站",
        "1　站台　夜　外",
        "人物：阿苇",
        "△ 风起。",
        "阿苇（低声）：等等。  ",
        "墙上贴着：临时停靠",
        "【转场】",
        "",
        "2　车厢　夜　内",
        "人物：阿苇",
        "阿苇（画外音）：那一次。 ",
    ]
    last = f"{last_number}　门厅　日　内"
    unplaced_line = f"{unplaced_number}　月台　日　内"
    plain = renderer.render(ctx, "txt", ExportOptions())
    assert plain.report == report
    lines = plain.content.decode("gb18030").split("\r\n")
    assert lines[:5] == ["示例剧本", "示例作者", "", "梗概", "说明"]
    start = lines.index("第三集　旧站")
    assert lines[start : start + len(expected)] == expected
    assert lines[lines.index("第四集　回程") + 1] == last
    assert unplaced_line in lines
    assert "【此处缺：Scene 4】" in lines and "Invented omitted text" not in lines
    range_text = renderer.render(ctx, "txt", ExportOptions(first=2, last=2))
    assert last in range_text.content.decode("gb18030")
    assert "第三集" not in range_text.content.decode("gb18030")
    stable_range = ExportOptions(first_scene=second.id, last_scene=second.id)
    assert renderer.render(ctx, "txt", stable_range) == range_text
    scoped = renderer.report(ctx, stable_range)
    assert scoped == range_text.report
    assert not scoped.unfinished and not scoped.doubtful_lines and not scoped.unplaced
    assert scoped.prose_changed == [second.id]

    document = renderer.render(ctx, "docx", ExportOptions())
    with ZipFile(BytesIO(document.content)) as archive:
        root = fromstring(archive.read("word/document.xml"))
        styles = fromstring(archive.read("word/styles.xml"))
    paragraphs = root.findall(".//w:body/w:p", W)
    body = [word_text(p) for p in paragraphs if not word_styles(p).startswith("TOC")]
    start = body.index("第三集　旧站")
    assert body[start : start + len(expected)] == expected
    scene_lines = [word_text(p) for p in paragraphs if word_styles(p) == "SceneLine"]
    assert scene_lines == [expected[1], expected[8], last, unplaced_line]
    assert [word_text(p) for p in paragraphs if word_styles(p) == "VoiceOver"] == [
        "阿苇（画外音）：那一次。 "
    ]
    assert styles.find("w:style[@w:styleId='SceneLine']/w:rPr/w:b", W) is not None


def test_cast_headings_and_speech_styles_without_episodes():
    data = scene(
        1,
        "第一场　桥头　夜　外\n"
        "舟童: 该走了。\n"
        "青石（低声，OS）：等等。\n别名：现在。\n"
        "旁白：灯亮了。\n字幕：次日。\n画外音：慢慢来。\n众人：好。\n群众：好。\n"
        "远处有人喊：等等。\n时间：夜\n　　风停了。\n"
        "场景：\n\n\n1. 外景 桥尾 夜\n"
        "  人物：旧友、路人　\n青石：收绳。\n"
        "内景　小屋　日\n青石（内心独白）：回来了。",
    )
    standalone = scene(2, "\n\n△ 推门。")
    unplaced = scene(3, "△ 候车。", placed=False)
    ctx = context([data, standalone, unplaced])
    ctx = replace(
        ctx,
        form="screenplay",
        settings=ScreenplayLayoutSettings(),
        speakers={"青石": "青石", "别名": "青石"},
        words={**ctx.words, "speakers": "人物"},
    )
    output = file_output("screenplay")
    plain = output.render(ctx, "txt", ExportOptions())
    assert plain.report.doubtful_lines[0].lines == [2, 10, 13]
    lines = plain.content.decode().splitlines()
    start = lines.index("1　桥头　夜　外")
    assert lines[start + 1] == "人物：舟童、青石"
    assert lines[lines.index("2　桥尾　夜　外") - 2 :][:4] == [
        "场景：",
        "",
        "2　桥尾　夜　外",
        "  人物：旧友、路人　",
    ]
    assert lines[lines.index("3　小屋　日　内") - 1] == ""
    assert lines[lines.index("△ 推门。") - 2 :][:3] == [
        "青石（内心独白）：回来了。",
        "",
        "△ 推门。",
    ]
    assert "△ 风停了。" in lines
    document = output.render(ctx, "docx", ExportOptions())
    with ZipFile(BytesIO(document.content)) as archive:
        root = fromstring(archive.read("word/document.xml"))
    styles = {word_text(p): word_styles(p) for p in root.findall(".//w:body/w:p", W)}
    assert not any(style.startswith("TOC") for style in styles.values())
    assert styles["舟童: 该走了。"] == "Speech"
    assert styles["  人物：旧友、路人　"] == "CastLine"
    assert styles["远处有人喊：等等。"] != "Speech"
    assert styles["场景："] != "Action"
    assert {text for text, style in styles.items() if style == "VoiceOver"} == {
        "青石（低声，OS）：等等。",
        "旁白：灯亮了。",
        "画外音：慢慢来。",
        "青石（内心独白）：回来了。",
    }
