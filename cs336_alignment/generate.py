import json
from pathlib import Path
from typing import Literal

import tyro
from pydantic import BaseModel, ConfigDict, Field

from cs336_alignment.drgrpo_grader import (
    Reward,
    question_only_reward_fn,
    r1_zero_reward_fn,
)
from cs336_alignment.utils import (
    PROMPT_TYPE,
    QPLACE_HOLDER,
    GSM8K_Item,
    load_gsm8k,
    load_templates,
)
from cs336_alignment.vllm_utils import VLLMCompletion, VLLMServer


class ExperimentConfig(BaseModel):
    """Experiment configuration."""

    model_config = ConfigDict(extra="forbid")

    gpu_idx: int = Field(default=1, ge=0, le=7)
    gpu_memory_utilization: float = Field(default=0.8, gt=0, le=1)

    model_id: str = "allenai/OLMo-2-0425-1B"
    port: int = Field(default=8000, ge=1, le=65535)
    seed: int = 42

    sample_num: int = Field(default=1, gt=0)
    batch_size: int = Field(default=16, gt=0)
    temperature: float = Field(default=1.0, ge=0)
    max_tokens: int = Field(default=512, gt=0)

    split: Literal["train", "test"] = "test"
    output_dir: Path = Path("outputs/base_model/gsm8k")


def save_config(config: ExperimentConfig) -> None:
    config.output_dir.mkdir(parents=True, exist_ok=True)

    config_path = config.output_dir / "config.json"
    config_path.write_text(
        config.model_dump_json(indent=2),
        encoding="utf-8",
    )

    print(f"[config] Saved configuration to {config_path}")


def save_completions(
    prompt_type: PROMPT_TYPE,
    completions: list[VLLMCompletion],
    gsm8k: list[GSM8K_Item],
    output_dir: Path,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{prompt_type}.jsonl"

    with output_path.open("w", encoding="utf-8") as f:
        for completion, item in zip(completions, gsm8k):
            record = {
                "question": item.question,
                "answer": item.answer,
                "ground_truth": item.short_answer,
                "response": completion.text,
                "token_ids": completion.token_ids,
                "finish_reason": completion.finish_reason,
            }
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    print(f"[save] Saved {len(completions)} completions to {output_path}")


def server_setup(config: ExperimentConfig) -> VLLMServer:
    server = VLLMServer(
        model_id=config.model_id,
        gpu=config.gpu_idx,
        gpu_memory_utilization=config.gpu_memory_utilization,
        port=config.port,
        seed=config.seed,
    )
    server.start()

    print("[server] Successfully started server.")
    return server


def generate(
    server: VLLMServer,
    config: ExperimentConfig,
    type: PROMPT_TYPE,
    prompts: list[str],
) -> list[VLLMCompletion]:
    sampling_params = {
        "temperature": config.temperature,
        "max_tokens": config.max_tokens,
        "n": config.sample_num,
        "seed": config.seed,
    }
    if type.startswith("r1"):
        sampling_params |= {
            "stop": ["</answer>"],
            "include_stop_str_in_output": True,
        }

    return server.generate_completions(
        prompts=prompts,
        sampling_params=sampling_params,
        batch_size=config.batch_size,
    )


def grade(type: PROMPT_TYPE, response: str, ground_truth: str) -> Reward:
    if type == "r1_zero":
        return r1_zero_reward_fn(response, ground_truth)
    if type == "r1_zero_fewshot":
        return r1_zero_reward_fn(response, ground_truth)
    if type == "question_only":
        return question_only_reward_fn(response, ground_truth)


def _get_rwd_category(rwd: Reward) -> Literal[0, 1, 2]:
    if rwd.reward > 0.0:  # overall reward is 1.0
        return 0
    if rwd.format_reward > 0.0:  # format is correct
        return 1
    return 2


def main(config: ExperimentConfig):
    save_config(config)

    server = server_setup(config)
    templates = load_templates()
    gsm8k = load_gsm8k(config.split)

    counter: dict[PROMPT_TYPE, list[int]] = {}

    for prompt_type, temp in templates.items():
        counter[prompt_type] = [0, 0, 0]
        prompts = [temp.replace(QPLACE_HOLDER, item.question) for item in gsm8k]

        answers = generate(server, config, prompt_type, prompts)

        save_completions(
            prompt_type,
            answers,
            gsm8k,
            config.output_dir,
        )

        for ans, item in zip(answers, gsm8k):
            rwd = grade(prompt_type, ans.text, item.short_answer)
            counter[prompt_type][_get_rwd_category(rwd)] += 1

    print(counter)
    print(f"Total questions: {len(gsm8k)}")


if __name__ == "__main__":
    config = tyro.cli(ExperimentConfig)
    main(config)
