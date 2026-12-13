import json

from app.ai.providers.fake import FakeAdapter
from app.ai.types import ProviderCredential, TextRequest, TextResult, Usage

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


async def fixture_result(
    request: TextRequest, credential: ProviderCredential, payload: dict[str, object]
) -> TextResult:
    fake = FakeAdapter(
        json.dumps(payload, ensure_ascii=False), Usage(token_in=1, token_out=1)
    )
    return await fake.generate_text(request, credential)
