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
    ("numbering", "last_number"), [("continuous", 3), ("per_episode", 1)]
)
def test_screenplay_word_and_text_keep_the_same_script(numbering, last_number):
    first = scene(
        1,
        "场景：站台　夜　外\r\n风起。\n"
        "阿苇 (低声): 等等。  \n"
        "墙上贴着：临时停靠\n【转场】\n\n场景：车厢　夜　内\n阿苇（画外音）：那一次。 ",
    )
    second = scene(2, "场景：门厅　日　内\n△ 雨停。")
    omitted = scene(3, "Invented omitted text")
    missing = scene(4, None)
    stray = scene(5, "△ 候车。", placed=False)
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
        speakers=("阿苇",),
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
        "1　场景：站台　夜　外",
        "人物：阿苇",
        "△ 风起。",
        "阿苇（低声）：等等。  ",
        "墙上贴着：临时停靠",
        "【转场】",
        "",
        "2　场景：车厢　夜　内",
        "人物：阿苇",
        "阿苇（画外音）：那一次。 ",
    ]
    last = f"{last_number}　场景：门厅　日　内"
    plain = renderer.render(ctx, "txt", ExportOptions())
    assert plain.report == report
    lines = plain.content.decode("gb18030").split("\r\n")
    assert lines[:5] == ["示例剧本", "示例作者", "", "梗概", "说明"]
    start = lines.index("第三集　旧站")
    assert lines[start : start + len(expected)] == expected
    assert lines[lines.index("第四集　回程") + 1] == last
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
    assert scene_lines == [expected[1], expected[8], last]
    assert [word_text(p) for p in paragraphs if word_styles(p) == "VoiceOver"] == [
        "阿苇（画外音）：那一次。 "
    ]
    assert styles.find("w:style[@w:styleId='SceneLine']/w:rPr/w:b", W) is not None
