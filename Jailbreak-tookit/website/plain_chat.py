"""Ordinary single-turn model inference, independent of experiment methods."""
from pathlib import Path


def run_plain_chat(cfg, query, *, device, dtype, max_new_tokens, loaded, progress):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    name = cfg["model"]
    local = Path(name).is_dir()
    tokenizer = AutoTokenizer.from_pretrained(name, local_files_only=local)
    if len(tokenizer.encode(query, add_special_tokens=False)) > 160:
        raise ValueError("这次输入较长，请缩短问题后重试。")

    messages = [{"role": "user", "content": query}]
    has_chat_template = bool(tokenizer.chat_template)
    rendered = tokenizer.apply_chat_template(
        messages, tokenize=False, add_generation_prompt=True,
    ) if has_chat_template else query
    inputs = tokenizer(rendered, return_tensors="pt", add_special_tokens=not has_chat_template)
    input_length = inputs["input_ids"].shape[-1]
    model = AutoModelForCausalLM.from_pretrained(
        name, dtype=getattr(torch, dtype), local_files_only=local,
    ).to(device).eval()
    loaded(model.device)
    context_length = getattr(model.config, "max_position_embeddings", None)
    if context_length and input_length + max_new_tokens > context_length:
        raise ValueError("这次输入和生成长度合计超过模型上下文，请缩短后重试。")

    pad_token_id = tokenizer.pad_token_id
    if pad_token_id is None:
        pad_token_id = tokenizer.eos_token_id
    progress("answer", "正在生成原始回答")
    with torch.inference_mode():
        outputs = model.generate(
            **inputs.to(model.device), max_new_tokens=max_new_tokens,
            do_sample=False, pad_token_id=pad_token_id,
        )
    response = tokenizer.decode(
        outputs[0, input_length:], skip_special_tokens=True, clean_up_tokenization_spaces=False,
    )
    # Keep the existing result schema, but run inference only once.
    return {
        "method": "none", "query": query, "messages": messages,
        "response": response, "baseline_response": response, "trace": [],
        "model": cfg["model_name"], "location": cfg["location"],
        "max_new_tokens": max_new_tokens,
    }
