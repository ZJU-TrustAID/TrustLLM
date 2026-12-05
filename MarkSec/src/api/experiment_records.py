"""Immutable experiment snapshots and durable records, compatible with Hub sessions."""
from __future__ import annotations
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import uuid
import yaml


def config_hash(config):
    return hashlib.sha256(json.dumps(config, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def active_params(params):
    keys = ['prompt', 'watermark', 'attack', 'max_new_tokens']
    keys += {'KGW': ['gamma', 'delta', 'z_threshold'], 'Unigram': ['gamma', 'delta', 'z_threshold'],
             'SynthID': ['ngram_len', 'z_threshold'], 'UW': ['context_length', 'p_threshold']}[params['watermark']]
    keys += {'none': [], 'LLMP': ['attack_temperature', 'attack_top_p', 'attack_max_new_tokens'],
             'SIRA': ['self_information_threshold', 'attack_max_new_tokens'],
             'SA': ['k_top_tokens', 'alpha_smoothness', 'confidence_norm_samples']}[params['attack']]
    result = {key: params[key] for key in keys}
    if result.get('z_threshold') is None and params['watermark'] != 'UW':
        result['z_threshold'] = 3 if params['watermark'] == 'SynthID' else 4
    if 'attack_max_new_tokens' in result and result['attack_max_new_tokens'] is None:
        result['attack_max_new_tokens'] = result['max_new_tokens']
    return result


def timestamp():
    return datetime.now(timezone.utc).isoformat()


class RecordStore:
    def __init__(self, workspace=None):
        project = Path(__file__).resolve().parents[2]
        default = project.parent / 'workspace' if (project.parent / 'hub').is_dir() else project / 'output' / 'workbench'
        self.workspace = Path(workspace or os.getenv('MARKSEC_WORKSPACE') or default)
        self.root = self.workspace / 'sessions'

    @staticmethod
    def _write(path, data):
        temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        temporary.replace(path)

    def directory(self, session):
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', session):
            raise ValueError('Invalid record ID.')
        path = self.root / session
        if path.resolve().parent != self.root.resolve():
            raise ValueError('Invalid record path.')
        return path

    def begin(self, config):
        session = datetime.now().strftime('%Y%m%d-%H%M') + '-marksec-' + uuid.uuid4().hex[:12]
        path = self.directory(session)
        path.mkdir(parents=True, exist_ok=False)
        snapshot = json.loads(json.dumps(config))
        record = {'id': session, 'config': snapshot, 'config_hash': config_hash(snapshot),
                  'started_at': timestamp(), 'state': 'running', 'result': None, 'partial_text': ''}
        (path / 'config.yaml').write_text(yaml.safe_dump(snapshot, allow_unicode=True, sort_keys=False))
        (path / 'run.log').write_text('MarkSec 交互实验开始；配置快照 ' + record['config_hash'] + '\n')
        self._write(path / 'experiment.json', record)
        self._write(path / 'status.json', {'session': session, 'toolkit': 'marksec', 'chapter': 7,
                    'state': 'running', 'started_at': record['started_at'], 'origin': 'interactive'})
        return record

    def finish(self, record, state, result=None, partial='', error=None):
        path = self.directory(record['id'])
        ended = timestamp()
        record.update(state=state, result=result, partial_text=partial, error=error, ended_at=ended)
        if result is not None:
            result['record_id'] = record['id']
            result['experiment_config'] = record['config']
            result.setdefault('provenance', {}).update(config_hash=record['config_hash'], recorded_at=ended)
        params = record['config']['chapter_params']
        language = record['config'].get('common', {}).get('lang', 'zh')
        english = language == 'en'
        title = f"{params['watermark']} / {params['attack']}"
        state_suffix = (' · completed' if state == 'succeeded' else ' · stopped' if state == 'stopped' else ' · failed') if english else (' · 实验完成' if state == 'succeeded' else ' · 已停止' if state == 'stopped' else ' · 运行失败')
        summary = title + state_suffix
        config_title = 'Experiment configuration' if english else '实验配置'
        config_content = (f"Prompt: {params['prompt']}\n\nMethod: {title} · seed={record['config']['common']['seed']}\n\nConfig fingerprint: {record['config_hash']}"
                          if english else f"提示词：{params['prompt']}\n\n方法：{title} · seed={record['config']['common']['seed']}\n\n配置指纹：{record['config_hash']}")
        blocks = [{'type': 'markdown', 'title': config_title, 'content': config_content}]
        for variant in (result or {}).get('variants', []):
            d = variant.get('detection') or {}
            score = d.get('score_value') if d.get('score_kind') == 'sum' else d.get('z_score')
            blocks.append({'type': 'markdown', 'title': variant['label'], 'content': variant['text']})
            blocks.append({'type': 'table', 'title': 'Detection evidence' if english else '检测证据',
                           'header': ['Statistic', 'Score', 'Threshold', 'Scored tokens', 'Verdict'] if english else ['统计量', '分数', '阈值', '计分词元', '判定'],
                           'rows': [[d.get('score_kind', 'z'), score, d.get('threshold'), d.get('num_scored_tokens'),
                                     ('Detected' if d.get('is_watermarked') else 'Not detected') if english else ('检出' if d.get('is_watermarked') else '未检出')]]})
        if result is None and partial:
            blocks.append({'type': 'markdown', 'title': 'Text before interruption (detection incomplete)' if english else '中断前已生成文字（未完成检测）', 'content': partial})
        self._write(path / 'experiment.json', record)
        self._write(path / 'result.json', {'status': state, 'summary': summary, 'blocks': blocks, 'error': error,
                   'data': result, 'artifacts': [{'name': 'experiment.json'}, {'name': 'config.yaml'}]})
        with (path / 'run.log').open('a') as out:
            out.write(summary + ('：' + error if error else '') + '\n')
        self._write(path / 'status.json', {'session': record['id'], 'toolkit': 'marksec', 'chapter': 7,
                    'state': state, 'started_at': record['started_at'], 'ended_at': ended,
                    'exit_code': 0 if state == 'succeeded' else 1, 'error': error, 'origin': 'interactive',
                    'summary': summary, 'prompt': params['prompt'], 'watermark': params['watermark'], 'attack': params['attack']})
        return record

    def get(self, session):
        path = self.directory(session)
        config_path = path / 'config.yaml'
        if not config_path.is_file():
            raise FileNotFoundError(session)
        config = yaml.safe_load(config_path.read_text())
        if not isinstance(config, dict) or config.get('toolkit') != 'marksec':
            raise FileNotFoundError(session)
        if (path / 'experiment.json').is_file():
            return json.loads((path / 'experiment.json').read_text())
        status = json.loads((path / 'status.json').read_text()) if (path / 'status.json').exists() else {}
        wrapped = json.loads((path / 'result.json').read_text()) if (path / 'result.json').exists() else {}
        return {'id': session, 'state': status.get('state', 'unknown'), 'config': config,
                'config_hash': config_hash(config), 'started_at': status.get('started_at'),
                'ended_at': status.get('ended_at'), 'result': wrapped.get('data'), 'error': wrapped.get('error'), 'origin': 'batch'}

    def list(self, limit=50):
        entries = []
        if not self.root.exists():
            return entries
        for directory in sorted(self.root.iterdir(), reverse=True):
            if not directory.is_dir(): continue
            try:
                status = json.loads((directory / 'status.json').read_text())
                if status.get('toolkit') != 'marksec': continue
                record = self.get(directory.name)
                params = record['config'].get('chapter_params') or {}
                entries.append({'id': record['id'], 'state': record['state'], 'started_at': record['started_at'],
                                'watermark': params.get('watermark'), 'attack': params.get('attack'),
                                'prompt': params.get('prompt') or params.get('prompt_en') or params.get('prompt_zh'),
                                'config_hash': record['config_hash'], 'model': record['config'].get('models', {}).get('default')})
            except (OSError, ValueError, KeyError): continue
            if len(entries) >= limit: break
        return entries
