import asyncio
import json
from collections.abc import AsyncGenerator

from app.ai.errors import OutcomeUnknown
from app.ai.providers.fake import FakeAdapter
from app.ai.types import ProviderCredential, TextDelta, TextRequest, TextResult, Usage

MARKERS = [
    {"title": title, "starts_with": start, "level": 1, "state": "rough"}
    for title, start in [
        ("河堤来信", "小满收到一封湿透的信"),
        ("量水尺", "她在旧量水尺上划了一道线"),
        ("渡口灯", "巡夜人把灯移到渡口东侧"),
    ]
]


def choices(*, question: bool = False) -> dict[str, object]:
    items: list[dict[str, object]] = [
        {
            "kind": "option",
            "content": {
                "title": title,
                "flavour": "surprise" if index == 1 else "expected",
                "nodes": [
                    {
                        "title": "系紧的引绳",
                        "body": "雨势变大，小满把引绳绕过石柱，等对岸回应。",
                        "state": "rough",
                        "purpose": None,
                        "entity_names": [],
                    },
                    {
                        "title": "灯光照在绳上",
                        "body": "巡夜人把灯放低，水面露出一段斜着晃动的绳影。",
                        "state": "rough",
                        "purpose": None,
                        "entity_names": [],
                    },
                    {
                        "title": "对岸的回音",
                        "body": None,
                        "state": "open",
                        "purpose": None,
                        "entity_names": [],
                    },
                ],
                "holds_because": "旧渡口没有钟，渡船仍靠灯和引绳辨认水道。",
                "draws_on": ["堤脚的石柱和巡夜人的灯。"],
                "does": ["让小满找到可用的过河办法。"],
                "sets_up": ["下一次涨水时，绳上的刻痕可以留下线索。"],
                "costs": "她必须等到巡夜人走近。",
                "conflicts_with": ["如果前一节已经写明石柱被冲倒，需要另找固定点。"],
            },
        }
        for index, title in enumerate(("等水退", "用引绳过河", "换一处靠岸"))
    ]
    if question:
        items.insert(0, {"kind": "answer", "content": {"text": "可以先听对岸的回音。"}})
    return {"items": items}


def ordering(request: TextRequest) -> dict[str, object]:
    context = json.loads(
        next(
            message.content.split("\n", 1)[1]
            for message in request.messages
            if message.content.startswith("SURROUNDINGS\n")
        )
    )
    first, second, spare = context["here"]
    fixed = context["placed"][0]["id"]
    return {
        "items": [
            {
                "kind": "option",
                "content": {
                    "title": "先收河边的信",
                    "moves": [
                        {
                            "node_id": first["id"],
                            "parent_id": None,
                            "after_id": fixed,
                            "reason": "等渡船靠岸，再拆开信。",
                        },
                        {
                            "node_id": second["id"],
                            "parent_id": None,
                            "after_id": first["id"],
                            "reason": "认出船票后才出门。",
                        },
                        {
                            "gap": "crossing",
                            "parent_id": None,
                            "after_id": second["id"],
                            "title": "是谁拿走了旧船票",
                            "purpose": "给后面的发现留出位置。",
                        },
                    ],
                    "leftover": [{"node_id": spare["id"], "reason": "时间尚未定下。"}],
                    "ideas": [],
                    "holds_because": "潮水退了才有地方停船。",
                    "costs": "要等到下一节才说明票是谁的。",
                },
            }
        ]
    }


class AdoptionSmokeAdapter(FakeAdapter):
    async def generate_text(
        self, request: TextRequest, credential: ProviderCredential
    ) -> TextResult:
        if any(
            "Arrangement smoke fixture" in message.content
            for message in request.messages
        ):
            return await fixture_result(request, credential, ordering(request))
        if any("Cast smoke fixture" in block.content for block in request.messages):
            options = choices()["items"]
            assert isinstance(options, list)
            figures = []
            for name, option in zip(
                ("守钟人", "修表的阿杏", "拾贝人"), options, strict=True
            ):
                content = option["content"]
                for node in content["nodes"]:
                    node["entity_names"] = [name]
                figures.append(
                    {
                        "kind": "option",
                        "content": {
                            **content,
                            "title": name,
                            "name": name,
                            "kind": "character",
                            "who": "替船家修钟",
                            "wants": "把旧铺子留下来",
                            "own_logic": "准时开船就少走一段险路。",
                            "methods": "用剩下的铜片修表",
                            "line": "不拿别人的船票",
                            "not_a_mask": "她也喜欢安静的早晨。",
                            "ties": [
                                {"name": "许师傅", "how": "一起修过渡口的钟。"},
                                {"name": "纸伞客", "how": "托她看过一只表。"},
                            ],
                            "enters_at": None,
                            "scale": "recurring",
                        },
                    }
                )
            return await fixture_result(
                request,
                credential,
                {
                    "items": [
                        {
                            "kind": "answer",
                            "content": {"text": "渡口还少一个识钟的人。"},
                        },
                        *figures,
                    ]
                },
            )
        if any("Finding smoke fixture" in block.content for block in request.messages):
            outline = json.loads(
                next(
                    block.content.split("\n", 1)[1]
                    for block in request.messages
                    if block.content.startswith("OUTLINE\n")
                )
            )
            nodes = [line.strip().split()[0] for line in outline["tree"][:2]]
            return await fixture_result(
                request,
                credential,
                {
                    "items": [
                        {
                            "kind": "finding",
                            "content": {
                                "check": "logic",
                                "severity": "soft",
                                "node_ids": nodes,
                                "problem": "没有交代船为什么在天黑前停航。",
                                "suggestion": "先给船家一个停航的理由。",
                            },
                        }
                    ],
                },
            )
        payload = (
            {"markers": MARKERS}
            if request.max_tokens == 8000
            else choices(
                question="Ferry question for the fixture" in request.model_dump_json()
            )
        )
        return await fixture_result(request, credential, payload)


class WorkbenchSmokeAdapter(AdoptionSmokeAdapter):
    supports_json_schema = True

    async def generate_text(
        self, request: TextRequest, credential: ProviderCredential
    ) -> TextResult:
        for message in request.messages:
            if not message.content.startswith("TEXT UNDER REVIEW\n"):
                continue
            source = json.loads(message.content.split("\n", 1)[1])
            text = "\n".join(line["text"] for line in source["paragraphs"])
            if "等待审稿" in text:
                await asyncio.sleep(30)
            elif "雨夜渡口" in text:
                await asyncio.sleep(3)
            rows = []
            if "雨夜渡口" in text:
                for paragraph, quote, kind, severity, note, basis, refs in (
                    (
                        2,
                        "点亮了最后一支油灯",
                        "contradiction",
                        "hard",
                        "前一场最后一支油灯已经摔碎，这里没有交代另一支灯从哪来。",
                        "上一场渡船上的油灯都碎了。",
                        [{"ref": "E1", "quote": "最后一支油灯落地就碎了"}],
                    ),
                    (
                        3,
                        "直接走向东侧的木箱",
                        "cause",
                        "soft",
                        "她第一次来渡口，可以补一句她怎么认出要找的箱子。",
                        "本场没有交代木箱的标记。",
                        [],
                    ),
                    (
                        3,
                        "取出一把铜钥匙",
                        "motive",
                        "soft",
                        "她拿钥匙的时候还没有说要开哪扇门。",
                        "前面只提到她是来等船的。",
                        [],
                    ),
                    (
                        4,
                        "第三艘船刚好靠岸",
                        "convenience",
                        "minor",
                        "可以交代船为什么偏偏这时候到。",
                        "此前没有约定靠岸的时辰。",
                        [],
                    ),
                    (
                        1,
                        "这一句根本没有写过",
                        "cause",
                        "minor",
                        "这条会因引文对不上而丢弃。",
                        "正文里没有这句话。",
                        [],
                    ),
                ):
                    rows.append(
                        {
                            "paragraph": paragraph,
                            "quote": quote,
                            "kind": kind,
                            "severity": severity,
                            "note": note,
                            "basis": basis,
                            "refs": refs,
                        }
                    )
            return TextResult(
                text="{"
                if "损坏回复" in text
                else json.dumps({"findings": rows}, ensure_ascii=False),
                usage=Usage(token_in=100, token_out=60),
                stop_reason="end",
            )
        if (
            request.json_schema
            and request.json_schema.get("title") == "ApproachesOutput"
        ):
            payload = request.model_dump_json()
            if "拒绝这组写法" in payload:
                return TextResult(
                    text="",
                    usage=Usage(token_in=100, token_out=60),
                    stop_reason="refusal",
                )
            titles = (
                ("先听檐下的响动", "从敲门人写起", "让来客先开口")
                if "给我一组新写法" in payload
                else ("窗板的响声", "一盏没熄的灯", "先让院门开")
            )
            return TextResult(
                text=json.dumps(
                    {
                        "items": [
                            {
                                "kind": "option",
                                "content": {
                                    "title": title,
                                    "flavour": "surprise" if index == 2 else "expected",
                                    "opens_on": "雨滴敲在窗板上。",
                                    "carried_by": "值夜人。",
                                    "ends_on": "天快亮时，院门开了。",
                                    "leaves_out": "昨日的口信。",
                                    "risk": "读者可能以为院子里没人。",
                                },
                            }
                            for index, title in enumerate(titles)
                        ]
                    },
                    ensure_ascii=False,
                ),
                usage=Usage(token_in=100, token_out=60),
                stop_reason="end",
            )
        return await super().generate_text(
            request.model_copy(update={"json_schema": None}), credential
        )

    async def stream_text(
        self, request: TextRequest, credential: ProviderCredential
    ) -> AsyncGenerator[TextDelta | TextResult, None]:
        for message in request.messages:
            _, separator, raw_call = message.content.rpartition("\nCALL INPUT\n")
            if not separator:
                continue
            call = json.loads(raw_call)
            instruction = call.get("INSTRUCTION")
            if instruction == "校样删改":
                text = (
                    "清晨。\n\n船挂了新旗。\n\n甲板。\n\n铃响了。"
                    "\n\n舱门。\n\n潮水退了。\n\n收绳。"
                )
                yield TextDelta(text=text)
                await asyncio.sleep(6)
                yield TextResult(
                    text=text,
                    usage=Usage(token_in=100, token_out=60),
                    stop_reason="end",
                )
                return
            if instruction in {"校样改写", "校样截断"}:
                base = call["BASE TEXT"]
                first, _, last = base.partition("\n\n")
                text = f"绿釉罐滚过了门槛。\n\n{last}\n\n{first}"
                yield TextDelta(text=text)
                yield TextResult(
                    text=text,
                    usage=Usage(token_in=100, token_out=60),
                    stop_reason="max_tokens" if instruction == "校样截断" else "end",
                )
                return
            if instruction == "重复开头再接着写":
                base = call["TEXT SO FAR"]
                text = f"{base}\n\n石阶还湿着，有人把扫帚靠在墙边。"
                yield TextDelta(text=text)
                yield TextResult(
                    text=text,
                    usage=Usage(token_in=100, token_out=60),
                    stop_reason="end",
                )
                return
        payload = request.model_dump_json()
        if "SCREEN STYLE" in payload:
            if "The wind cannot be filmed." in payload:
                text = "===REMARKS===\nThe voice needs a visible action."
                yield TextDelta(text=text)
                yield TextResult(
                    text=text,
                    usage=Usage(token_in=100, token_out=60),
                    stop_reason="end",
                )
                return
            opening = "场景：潮站　傍晚　外\n△ 旗绳轻碰木杆。"
            yield TextDelta(text=opening)
            await asyncio.sleep(2)
            tail = "\n站员（画外音）：船还没来。\n墙上贴着：明早换班。\n【转场】"
            yield TextDelta(text=tail)
            yield TextResult(
                text=opening + tail,
                usage=Usage(token_in=100, token_out=60),
                stop_reason="end",
            )
            return
        if "只留批注" in payload:
            text = "\n===REMARKS===\n这一版只留下写手批注。"
            yield TextDelta(text=text)
            yield TextResult(
                text=text,
                usage=Usage(token_in=100, token_out=60),
                stop_reason="end",
            )
            return
        if "灯下短断" in payload or "灯下长断" in payload:
            opening = "来客在檐下站住，敲了两下。"
            if "灯下长断" in payload:
                opening *= 25
            yield TextDelta(text=opening)
            await asyncio.sleep(2)
            raise OutcomeUnknown()
        unfinished = "一盏没熄的灯" in payload
        opening = (
            "屋角的灯还亮着，雨把窗纸打湿了一半。"
            if unfinished
            else "细雨落在院里，值夜人把灯往里挪了挪。"
        )
        yield TextDelta(text=opening)
        await asyncio.sleep(6 if unfinished else 4)
        paragraphs = [
            "木门的插销不太顺。他用袖子裹住手，一边听门外的动静，一边把它轻轻往上抬。门外有人踩过一张湿纸，脚步声在井边停了下来。",
            "她把竹篮搁在门槛上，见屋里没有凳子，便靠着墙等。灯芯短了，光只够照见半幅窗纸。盆里的雨逐渐满了，两人都没有去倒。",
            "井边的石板浮了一层薄水。她垫着脚避开水洼，走到屋檐下才把信递过去。纸角压着一枚旧纽扣，接信的人认得它，却只问门是不是关紧了。",
        ]
        tail = (
            "\n\n"
            + "\n\n".join(paragraphs * 16)
            + "\n===REMARKS===\n纽扣的来历由写手补出。"
        )
        yield TextDelta(text=tail)
        yield TextResult(
            text=opening + tail,
            stop_reason="max_tokens" if unfinished else "end",
            usage=None if unfinished else Usage(token_in=100, token_out=60),
        )


async def fixture_result(
    request: TextRequest, credential: ProviderCredential, payload: dict[str, object]
) -> TextResult:
    fake = FakeAdapter(
        json.dumps(payload, ensure_ascii=False), Usage(token_in=1, token_out=1)
    )
    return await fake.generate_text(request, credential)
