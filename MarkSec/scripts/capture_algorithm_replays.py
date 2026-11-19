"""Capture real, independently executed erasures. No synthetic score or text fallback."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import time
from datetime import datetime, timezone
import torch
from src.api.engine import ToolkitEngine
from src.api.settings import Settings


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--model',required=True)
    parser.add_argument('--device',default='cuda:0')
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    torch.set_num_threads(4)
    root=Path(__file__).resolve().parents[1]
    output=Path(args.output);output.mkdir(parents=True,exist_ok=True)
    examples=json.loads((root/'src/api/static/examples.json').read_text())
    original=Settings.from_env()
    settings=Settings(model_id=args.model,device=args.device,dtype='bfloat16',local_files_only=True,uw_key=original.uw_key)
    source_files=[root/'src/api/engine.py',root/'src/api/settings.py',*sorted((root/'src/watermark').glob('*.py')),
                  root/'src/attack/llmp/llmp.py',root/'src/attack/sira/sira.py',root/'src/attack/smoothing/smoothing.py']
    source_hashes={str(p.relative_to(root)):digest(p) for p in source_files}
    checkpoint=Path(args.model)
    model_hashes={p.name:digest(p) for p in [checkpoint/'config.json',checkpoint/'tokenizer_config.json',checkpoint/'model.safetensors.index.json'] if p.exists()}
    engine=ToolkitEngine(settings)
    index=[];failures=[]
    for example in examples:
        for language in ('en','zh'):
            for wm in ('KGW','Unigram','SynthID','UW'):
                first=None
                for attack in ('LLMP','SIRA','SA'):
                    if attack=='SA' and wm not in ('KGW','Unigram'):continue
                    scene_id=f"{example['id']}-{language}-{wm}-{attack}"
                    path=output/f'{scene_id}.json'
                    params={'prompt':example[language]['prompt'],'watermark':wm,'attack':attack,'max_new_tokens':96,'seed':42}
                    if wm in ('KGW','Unigram'):params.update(gamma=.5,delta=2,z_threshold=4)
                    elif wm=='SynthID':params.update(ngram_len=5,z_threshold=3)
                    else:params.update(context_length=5,p_threshold=.0005)
                    if attack=='LLMP':params.update(attack_temperature=.7,attack_top_p=.9,attack_max_new_tokens=96)
                    elif attack=='SIRA':params.update(self_information_threshold=30,attack_max_new_tokens=96)
                    else:params.update(k_top_tokens=10,alpha_smoothness=1,confidence_norm_samples=32)
                    config={'version':1,'chapter':7,'toolkit':'marksec','common':{'device':args.device,'dtype':'bfloat16','seed':42},
                            'models':{'default':{'source':'local_path','path':args.model}},'chapter_params':{k:v for k,v in params.items() if k!='seed'}}
                    try:
                        if path.exists():
                            scene=json.loads(path.read_text())
                            if scene.get('experiment_config')!=config:raise ValueError('Existing capture configuration differs.')
                        else:
                            started=time.monotonic();scene=engine.run(**params)
                            scene.update(id=scene_id,example_id=example['id'],language=language,title=example['title'],mode='replay',experiment_config=config)
                            scene['provenance'].update(kind='recorded',captured_at=datetime.now(timezone.utc).isoformat(),
                                source='真实本地模型运行记录',source_sha256=source_hashes,checkpoint_metadata_sha256=model_hashes,
                                uw_key_fingerprint=hashlib.sha256(settings.uw_key.encode()).hexdigest()[:16] if wm=='UW' else None)
                            tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(scene,ensure_ascii=False,indent=2)+'\n');tmp.replace(path)
                            print(json.dumps({'id':scene_id,'seconds':round(time.monotonic()-started,1),'texts_equal':scene['variants'][0]['text']==scene['variants'][1]['text']},ensure_ascii=False),flush=True)
                        if first is None:first=scene
                        index.append({'id':scene_id,'example_id':example['id'],'language':language,'title':example['title'],'watermark':wm,'attack':attack,'model':scene['model'],'captured_at':scene['provenance']['captured_at'],'sha256':digest(path)})
                    except Exception as exc:
                        failures.append({'id':scene_id,'error':str(exc)})
                        print(json.dumps(failures[-1],ensure_ascii=False),flush=True)
                if first:
                    baseline=json.loads(json.dumps(first));baseline['id']=f"{example['id']}-{language}-{wm}-none"
                    baseline['attack']={'type':'none'};baseline['variants']=baseline['variants'][:1]
                    baseline['provenance']['derived_from']=first['id']
                    baseline['provenance']['source']='同一实测记录的擦除前基线'
                    baseline['experiment_config']['chapter_params']={k:v for k,v in baseline['experiment_config']['chapter_params'].items() if not k.startswith('attack_')}
                    baseline['experiment_config']['chapter_params']['attack']='none'
                    path=output/(baseline['id']+'.json');path.write_text(json.dumps(baseline,ensure_ascii=False,indent=2)+'\n')
                    index.append({'id':baseline['id'],'example_id':example['id'],'language':language,'title':example['title'],'watermark':wm,'attack':'none','model':baseline['model'],'captured_at':baseline['provenance']['captured_at'],'sha256':digest(path)})
                (output/'index.json').write_text(json.dumps(index,ensure_ascii=False,indent=2)+'\n')
                (output/'capture-failures.json').write_text(json.dumps(failures,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'completed':len(index),'failures':len(failures)}),flush=True)
    if failures:raise SystemExit(1)


if __name__=='__main__':main()
