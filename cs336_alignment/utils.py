import json
from dataclasses import dataclass
from enum import Enum
from typing import Literal

PROMPT_TYPE = Literal["r1_zero", "r1_zero_fewshot", "question_only"]

files: dict[PROMPT_TYPE, str] = {
    "r1_zero": "cs336_alignment/prompts/r1_zero.prompt",
    "r1_zero_fewshot": "cs336_alignment/prompts/r1_zero_three_shot_gsm8k.prompt",
    "question_only": "cs336_alignment/prompts/question_only.prompt",
}

QPLACE_HOLDER = "{question}"


class GSM8K_Path(str, Enum):
    Train = "data/gsm8k/train.jsonl"
    Test = "data/gsm8k/test.jsonl"


def load_templates() -> dict[PROMPT_TYPE, str]:
    templates: dict[PROMPT_TYPE, str] = {}

    for type, file in files.items():
        with open(file) as f:
            templates[type] = f.read()
    return templates


@dataclass
class GSM8K_Item:
    question: str
    answer: str
    short_answer: str


def load_gsm8k(mode: Literal["train", "test"]) -> list[GSM8K_Item]:
    items = []
    path = GSM8K_Path.Train if mode == "train" else GSM8K_Path.Test
    with open(path) as f:
        for line in f:
            data = json.loads(line)
            answer = data["answer"]

            items.append(
                GSM8K_Item(
                    question=data["question"],
                    answer=answer,
                    short_answer=answer.split("####")[-1].strip(),
                )
            )

    return items
