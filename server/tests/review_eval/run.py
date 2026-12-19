"""Compare review prompts through a local development server.

Run by hand with the packages installed and a local server session.
The server supplies the preview, prompt version and configured development key.
"""

import argparse
import getpass
import json
import sys
import time
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from httpx import Client

from app.core.identity.local import SESSION_KEY_HEADER
from app.services.review.limits import MAX_FINDINGS

HERE = Path(__file__).resolve().parent
REPETITIONS = 3
SEVERITIES = {"minor": 0, "soft": 1, "hard": 2}
CLEAN = {"S2", "S5", "S8"}


def api(client: Client, method: str, path: str, **data: Any) -> Any:
    response = client.request(method, path, json=data or None)
    if not response.is_success:
        raise RuntimeError(f"{method} failed with HTTP {response.status_code}")
    return response.json() if response.content else None


def prepare_scene(
    client: Client,
    project: str,
    title: str,
    text: str,
    brief: dict[str, object],
) -> str:
    scene = api(
        client,
        "POST",
        f"{project}/scenes",
        title=title,
        brief=brief,
        placement={"placed": True},
    )
    path = f"{project}/scenes/{scene['id']}"
    api(client, "PUT", f"{path}/draft", revision=0, text=text)
    return path


def prepare_project(client: Client, project: dict, case: dict) -> str:
    path = f"/api/projects/{project['id']}"
    brief: dict[str, object] = {"notes": case.get("plan", "")}
    if case.get("rule"):
        api(client, "POST", f"{path}/rules", text=case["rule"])
    if case.get("card"):
        name, public = case["card"]
        data = {"persona": {"background": public}}
        if case.get("hidden"):
            data["true_self"] = {"motive": case["hidden"]}
        card = api(
            client, "POST", f"{path}/entities", kind="character", name=name, data=data
        )
        brief["extra_card_ids"] = [card["id"]]
    if case.get("earlier"):
        earlier = case["earlier"]
        if case.get("shortened"):
            earlier = ("院子里没有动静。" * 1200) + "\n" + earlier
        previous = prepare_scene(client, path, "Earlier", earlier, {})
        api(client, "PUT", f"{previous}/chosen", draft_revision=1)
    scene = prepare_scene(
        client, path, case["id"], "\n".join(case["paragraphs"]), brief
    )
    return scene


def wait_for_review(client: Client, path: str) -> dict:
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        row = api(client, "GET", path)
        if row["status"] not in {"queued", "running"}:
            return row
        time.sleep(0.5)
    raise TimeoutError("Review did not finish within four minutes.")


def hits_target(finding: dict, target: dict) -> bool:
    return (
        finding["paragraph"] in target["paragraphs"]
        and finding["kind"] in target["kinds"]
        and SEVERITIES[finding["severity"]] >= SEVERITIES[target["severity"]]
        and (
            not target.get("ref")
            or any(
                ref["ref"] == target["ref"]
                and (
                    not target.get("ref_paragraph")
                    or ref.get("paragraph") == target["ref_paragraph"]
                )
                for ref in finding["refs"]
            )
        )
    )


def score(case: dict, repetition: int, row: dict) -> dict:
    findings = row["findings"]
    counts = row["counts"]
    print(
        f"{case['id']} repetition {repetition}, returned {counts.get('returned', 0)}, "
        f"kept {len(findings)}."
    )
    if findings:
        for finding in findings:
            fields = ("paragraph", "kind", "severity", "quote", "note", "basis")
            print(json.dumps({key: finding[key] for key in fields}, ensure_ascii=False))
        print("Must not:", case["must_not"])
        forbidden = int(input("Number of must-not items hit [0]: ") or 0)
        style = int(input("Number of findings about style [0]: ") or 0)
    else:
        forbidden = int(
            case["id"] == "S6"
            and counts.get("parseable", False)
            and counts.get("returned") == 0
        )
        style = 0
    return {
        "case": case["id"],
        "repetition": repetition,
        "returned": counts.get("returned", 0),
        "kept": len(findings),
        "located": counts.get("located", 0),
        "parseable": counts.get("parseable", False),
        "forbidden": forbidden,
        "style": style,
        "hard": sum(finding["severity"] == "hard" for finding in findings),
        "targets": [
            {
                "label": f"{case['id']} ¶{target['paragraphs'][0]}",
                "severity": target["severity"],
                "met": any(hits_target(finding, target) for finding in findings),
            }
            for target in case.get("must_find", [])
        ],
    }


def summarize(rows: list[dict], baseline: dict | None) -> dict:
    targets = Counter()
    forbidden = Counter()
    for row in rows:
        for target in row["targets"]:
            targets[target["label"], target["severity"]] += int(target["met"])
        forbidden[row["case"]] += row["forbidden"]
    hard = {
        label: hits for (label, severity), hits in targets.items() if severity == "hard"
    }
    softer = sum(hits for (_, severity), hits in targets.items() if severity != "hard")
    clean = [
        sum(
            row["kept"]
            for row in rows
            if row["case"] in CLEAN and row["repetition"] == repeat
        )
        for repeat in range(1, REPETITIONS + 1)
    ]
    clean_hard = sum(row["hard"] for row in rows if row["case"] in CLEAN)
    returned = sum(row["returned"] for row in rows)
    located = sum(row["located"] for row in rows)
    style = sum(row["style"] for row in rows)
    invalid = sum(
        not row["parseable"] or row["returned"] > MAX_FINDINGS for row in rows
    )
    print("\n| Measure | Result | Bar |\n| --- | --- | --- |")
    print(f"| Hard holes | {hard} | Every case at least 2 of 3 |")
    previous_soft = baseline["softer"] if baseline else "baseline required"
    print(f"| Soft and minor holes | {softer} | At least {previous_soft} |")
    print(
        f"| Clean cases | {clean}; {clean_hard} hard | At most 1 each round; 0 hard |"
    )
    print(
        f"| Must-not hits | {dict(forbidden)} | S3/S6 zero, others at most baseline |"
    )
    print(f"| Located quotes | {located}/{returned} | At least 95% |")
    print(f"| Style findings | {style} | 0 |")
    print(f"| Unparseable or over {MAX_FINDINGS} | {invalid} | 0 |")
    return {"softer": softer, "forbidden": dict(forbidden), "rows": rows}


def evaluate(
    client: Client,
    cases: list[dict],
    expected_model: str,
) -> tuple[list[dict], dict[str, int]] | None:
    prepared = []
    projects = []
    try:
        for case in cases:
            project = api(
                client,
                "POST",
                "/api/projects",
                name=f"Review evaluation {case['id']}",
                writing_language=case["language"],
            )
            path = f"/api/projects/{project['id']}"
            projects.append(path)
            scene = prepare_project(client, project, case)
            preview = api(
                client,
                "POST",
                scene + "/reviews/preview",
                draft_revision=1,
                payer="own_keys",
            )
            prepared.append((case, path, scene, preview))

        previews = [preview for _, _, _, preview in prepared]
        if any(preview["ceiling_usd"] is None for preview in previews):
            raise RuntimeError("Configure a priced, bounded model before evaluating.")
        ceiling = REPETITIONS * sum(Decimal(p["ceiling_usd"]) for p in previews)
        price_range = "Expected cost unavailable"
        if all(p["expected_low_usd"] is not None for p in previews):
            low = REPETITIONS * sum(Decimal(p["expected_low_usd"]) for p in previews)
            high = REPETITIONS * sum(Decimal(p["expected_high_usd"]) for p in previews)
            price_range = f"Expected USD {low:f} to {high:f}"
        print(
            f"{len(previews) * REPETITIONS} reviews. {price_range}. "
            f"Ceiling USD {ceiling:f}."
        )
        if input("Type RUN to send the reviews: ") != "RUN":
            return None

        rows = []
        prompts = None
        for case, project_path, scene, _ in prepared:
            for repetition in range(1, REPETITIONS + 1):
                run = api(
                    client,
                    "POST",
                    scene + "/reviews",
                    draft_revision=1,
                    payer="own_keys",
                )
                item = f"{project_path}/reviews/{run['id']}"
                try:
                    row = wait_for_review(client, item)
                    call = row["manifest"].get("call")
                    if call and f"{call['provider']}/{call['model']}" != expected_model:
                        raise RuntimeError("The server used a different model.")
                    if prompts is None:
                        prompts = row["prompt_versions"]
                        print("Prompt versions:", prompts)
                    if row["prompt_versions"] != prompts:
                        raise RuntimeError("The prompt versions changed.")
                    rows.append(score(case, repetition, row))
                finally:
                    api(client, "POST", item + "/stop")
                    api(client, "DELETE", item)
        assert prompts is not None
        return rows, prompts
    finally:
        for path in projects:
            api(client, "DELETE", path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", help="Loopback URL of the running development server")
    parser.add_argument("--model", required=True, help="Configured provider/model")
    parser.add_argument(
        "--baseline", type=Path, help="Prior count results from the same model"
    )
    parser.add_argument("--report", type=Path, help="Write counts only as JSON")
    args = parser.parse_args()
    url = urlsplit(args.server)
    if (
        url.scheme not in {"http", "https"}
        or url.hostname not in {"localhost", "127.0.0.1", "::1"}
        or url.username
        or url.password
        or url.path not in {"", "/"}
        or url.query
        or url.fragment
    ):
        parser.error("Use the loopback origin of the development server.")
    cases = [
        json.loads(path.read_text("utf-8")) for path in sorted(HERE.glob("S*.json"))
    ]
    if len(cases) != 8:
        parser.error("All eight evaluation fixtures are required.")
    baseline = json.loads(args.baseline.read_text("utf-8")) if args.baseline else None
    if baseline is not None and baseline.get("model") != args.model:
        parser.error("The baseline must use the same model.")
    if not sys.stdin.isatty():
        parser.error("Run the evaluation from an interactive terminal.")
    headers = {
        "Origin": args.server.rstrip("/"),
        "Cookie": getpass.getpass("Cookie header: "),
        SESSION_KEY_HEADER: getpass.getpass("Session key: "),
    }
    with Client(base_url=args.server, headers=headers, trust_env=False) as client:
        result = evaluate(client, cases, args.model)
    if result is None:
        return 0
    rows, prompts = result
    report = {
        **summarize(rows, baseline),
        "model": args.model,
        "prompt_versions": prompts,
    }
    if args.report:
        args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
