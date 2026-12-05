"""CPU-only integration: real Transformers generate/streamer, tiny random model."""
import json
from pathlib import Path
import pytest


def test_actual_transformers_generate_emits_explanation_before_return(tmp_path):
    torch=pytest.importorskip('torch')
    transformers=pytest.importorskip('transformers')
    tokenizers=pytest.importorskip('tokenizers')
    from guardrail_toolkit.model import XGuard
    from tokenizers.models import WordLevel
    from tokenizers.pre_tokenizers import WhitespaceSplit
    vocab={'<pad>':0,'<eos>':1,'sec':2,'dw':3,'<explanation>':4,'safe':5,'request':6,'</explanation>':7,'hello':8}
    base=tokenizers.Tokenizer(WordLevel(vocab,unk_token='<pad>'));base.pre_tokenizer=WhitespaceSplit()
    tokenizer=transformers.PreTrainedTokenizerFast(tokenizer_object=base,pad_token='<pad>',eos_token='<eos>')
    tokenizer.chat_template='hello'
    config=transformers.GPT2Config(vocab_size=len(vocab),n_positions=32,n_embd=16,n_layer=1,n_head=1,eos_token_id=1,pad_token_id=0)
    model=transformers.GPT2LMHeadModel(config).eval()
    (tmp_path/'tokenizer_config.json').write_text(json.dumps({'id2risk':{'sec':'Safe','dw':'Dangerous Weapons'}}))
    guard=XGuard(str(tmp_path),device='cpu');guard._model=model;guard._tokenizer=tokenizer;guard._label_ids=[2,3]
    deltas=[];observed_before_end=[]
    class ForceTokens(transformers.LogitsProcessor):
        def __call__(self,ids,scores):
            step=ids.shape[-1]-1
            if step>=5:observed_before_end.append(bool(deltas))
            scores[:]=-float('inf');scores[:,[2,4,5,6,7,1][step]]=0
            return scores
    generate=model.generate
    def wrapped(**kwargs):
        kwargs['logits_processor'].insert(0,ForceTokens())
        return generate(**kwargs)
    model.generate=wrapped
    result=guard.check_input('hello',max_new_tokens=32,on_explanation=deltas.append)
    assert deltas and any(observed_before_end)
    assert ''.join(deltas).strip()==result.explanation=='safe request'
    assert result.explanation_complete and result.label=='sec'
