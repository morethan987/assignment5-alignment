from collections.abc import Callable

import torch
import torch.nn.functional as F
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    PreTrainedModel,
    PreTrainedTokenizerBase,
)

from cs336_alignment.drgrpo_grader import Reward


def get_model_and_tokenizer(model_id_or_dir: str, device: str):
    model = AutoModelForCausalLM.from_pretrained(
        model_id_or_dir,
        device_map=device,
        torch_dtype=torch.bfloat16,
        attn_implementation="eager" if device == "cpu" else "flash_attention_2",
    )
    tokenizer = AutoTokenizer.from_pretrained(model_id_or_dir)
    return model, tokenizer


def tokenize_prompt_and_output(
    prompt_strs: list[str],
    output_strs: list[str],
    tokenizer: PreTrainedTokenizerBase,
) -> dict[str, torch.Tensor]:
    prompt_tokens = tokenizer(prompt_strs, add_special_tokens=False)["input_ids"]
    output_tokens = tokenizer(output_strs, add_special_tokens=False)["input_ids"]

    prompt_and_output_ids = [p + o for p, o in zip(prompt_tokens, output_tokens)]

    max_len = max(len(ids) for ids in prompt_and_output_ids)
    batch_size = len(prompt_and_output_ids)

    token_ids = torch.full(
        (batch_size, max_len), tokenizer.pad_token_id, dtype=torch.long
    )

    response_mask = torch.zeros((batch_size, max_len - 1), dtype=torch.long)

    for i, (p, ids) in enumerate(zip(prompt_tokens, prompt_and_output_ids)):
        token_ids[i, : len(ids)] = torch.tensor(ids)
        response_mask[i, len(p) - 1 : len(ids) - 1] = 1

    input_ids = token_ids[:, :-1]
    labels = token_ids[:, 1:]

    return {
        "input_ids": input_ids,
        "labels": labels,
        "response_mask": response_mask,
    }


@torch.inference_mode()
def get_response_log_probs(
    model: PreTrainedModel,
    input_ids: torch.Tensor,
    labels: torch.Tensor,
    return_token_entropy: bool = False,
) -> dict[str, torch.Tensor]:
    logits: torch.Tensor = model(input_ids).logits  # [B, S, V]
    log_probs_all = F.log_softmax(logits, dim=-1)
    labels = labels.unsqueeze(-1)
    log_probs = torch.gather(log_probs_all, dim=-1, index=labels).squeeze(-1)
    result = {"log_probs": log_probs}

    if return_token_entropy:
        probs = torch.exp(log_probs_all)
        token_entropy = -torch.sum(probs * log_probs_all, dim=-1)  # (B, S)
        result["token_entropy"] = token_entropy
    return result


def compute_rollout_rewards(
    reward_fn: Callable[[str, str], dict[str, float]],
    rollout_responses: list[str],
    repeated_ground_truths: list[str],
) -> tuple[torch.Tensor, dict[str, float]]:
    """
    Compute rewards for a list of rollout responses, along with metadata for the reward components.
    Args:
        reward_fn: Callable[[str, str], dict[str, float]], Scores the rollout responses against the ground truths, producing a dict with keys "reward", "format_reward", and "answer_reward".
        rollout_responses: list[str], Rollouts from the policy. The length of this list is `rollout_batch_size` = `n_prompts_per_rollout_batch` * `group_size`.
        repeated_ground_truths: list[str], The ground truths for the examples. The length of this list is rollout_batch_size, because the ground truth for each example is repeated group_size times.
    Returns:
        `raw_rewards` shape (`rollout_batch_size`,). Unnormalized rewards for each rollout response.
        `metadata` Reward statistics to log. At minimum, include the mean total and format rewards over the rollout batch.
    """
    rewards = [
        Reward.from_dict(reward_fn(rsp, grd))
        for rsp, grd in zip(rollout_responses, repeated_ground_truths)
    ]

    raw_rewards = torch.tensor(
        [r.reward for r in rewards],
        dtype=torch.float32,
    )

    metadata = {
        "mean_reward": raw_rewards.mean().item(),
        "mean_format_reward": sum(r.format_reward for r in rewards) / len(rewards),
        "mean_answer_reward": sum(r.answer_reward for r in rewards) / len(rewards),
    }

    return raw_rewards, metadata
