import torch
import torch.nn.functional as F
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    PreTrainedModel,
    PreTrainedTokenizerBase,
)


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
