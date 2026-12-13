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
            payload = ordering(request)
        else:
            payload = (
                {"markers": MARKERS}
                if request.max_tokens == 8000
                else choices(
                    question="Ferry question for the fixture"
                    in request.model_dump_json()
                )
            )
        fake = FakeAdapter(
            json.dumps(payload, ensure_ascii=False), Usage(token_in=1, token_out=1)
        )
        return await fake.generate_text(request, credential)


class WorkbenchSmokeAdapter(AdoptionSmokeAdapter):
    supports_json_schema = True

    async def generate_text(
        self, request: TextRequest, credential: ProviderCredential
    ) -> TextResult:
        if (
            request.json_schema
            and request.json_schema.get("title") == "ApproachesOutput"
        ):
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
                            for index, title in enumerate(
                                ("窗板的响声", "一盏没熄的灯", "先让院门开")
                            )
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
        payload = request.model_dump_json()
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
        await asyncio.sleep(4)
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
