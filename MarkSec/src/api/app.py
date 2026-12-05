from __future__ import annotations

import hmac
import asyncio
import json
import logging
import os
import re
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
import yaml

from .settings import Settings
from .worker_manager import WorkerManager
from .experiment_records import RecordStore, active_params, config_hash

if TYPE_CHECKING:
    from .engine import ToolkitEngine

_WORKBENCH_HTML = Path(__file__).resolve().parent / 'static' / 'workbench.html'
_PRESET_DIR = Path(__file__).resolve().parent / 'static' / 'presets'
_CONTENT_DIR = Path(__file__).resolve().parent / 'static' / 'content'
_LANGUAGES = {'zh', 'en'}
_CHECK_NAMES = {
    'repo_format': ('仓库 ID 格式（org/model）', 'Repo ID format (org/model)'),
    'dir_exists': ('模型目录', 'Model directory'),
    'config_json': ('config.json', 'config.json'),
    'tokenizer_config': ('tokenizer_config.json', 'tokenizer_config.json'),
}

def request_language(request: Request) -> str:
    value = request.query_params.get('lang') or request.headers.get('X-TrustLLM-Lang') or os.environ.get('TRUSTLLM_LANG', 'zh')
    return value if value in _LANGUAGES else 'zh'

def check_label(check: dict, language: str) -> str:
    names = _CHECK_NAMES.get(check.get('id'))
    return names[1 if language == 'en' else 0] if names else check.get('name', check.get('id', ''))


class RunRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    prompt: str = Field(min_length=1, max_length=4096)
    watermark: Literal['KGW', 'Unigram', 'SynthID', 'UW'] = 'KGW'
    attack: Literal['none', 'LLMP', 'SIRA', 'SA'] = 'LLMP'
    max_new_tokens: int = Field(default=128, ge=16, le=256)
    seed: int = Field(default=42, ge=0, le=2**31 - 1)
    gamma: float = Field(default=0.5, gt=0, lt=1, allow_inf_nan=False)
    delta: float = Field(default=2.0, ge=0, le=10, allow_inf_nan=False)
    z_threshold: float | None = Field(default=None, ge=0, le=10, allow_inf_nan=False)
    ngram_len: int = Field(default=5, ge=2, le=8)
    context_length: int = Field(default=5, ge=1, le=32)
    p_threshold: float = Field(default=0.0005, gt=0, lt=1, allow_inf_nan=False)
    attack_temperature: float = Field(default=0.7, ge=0.1, le=2, allow_inf_nan=False)
    attack_top_p: float = Field(default=0.9, ge=0.1, le=1, allow_inf_nan=False)
    attack_max_new_tokens: int | None = Field(default=None, ge=16, le=256)
    self_information_threshold: float = Field(default=30, ge=1, le=99)
    k_top_tokens: int = Field(default=10, ge=2, le=100)
    alpha_smoothness: float = Field(default=1, gt=0, le=5)
    confidence_norm_samples: int = Field(default=32, ge=8, le=200)


class ModelEntry(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    source: Literal['local_path', 'hf']
    path: str = ''
    repo: str = ''
    extra: dict[str, str] = Field(default_factory=dict)


class Environment(BaseModel):
    model_config = ConfigDict(extra='forbid')
    lang: Literal['zh', 'en'] = 'zh'
    device: str = Field(default='auto', pattern=r'^(auto|cpu|cuda(?::[0-9]+)?)$')
    dtype: Literal['auto', 'float16', 'bfloat16', 'float32'] = 'auto'
    seed: int = Field(default=42, ge=0, le=2**31 - 1)


class RuntimeConfig(BaseModel):
    model_config = ConfigDict(extra='forbid')
    env: Environment
    models: dict[Literal['default'], ModelEntry]


class ExperimentConfig(BaseModel):
    model_config = ConfigDict(extra='forbid')
    version: Literal[1] = 1
    chapter: Literal[7] = 7
    toolkit: Literal['marksec'] = 'marksec'
    common: Environment
    models: dict[Literal['default'], ModelEntry]
    chapter_params: dict

    def request_params(self):
        params = dict(self.chapter_params)
        legacy_seed = params.pop('seed', self.common.seed)
        if legacy_seed != self.common.seed:
            raise ValueError('随机种子与公共配置不一致。')
        return RunRequest(**params, seed=self.common.seed).model_dump()

    @model_validator(mode='after')
    def check(self):
        if 'default' not in self.models:
            raise ValueError('缺少生成模型。')
        if set(self.models['default'].extra) - {'revision'}:
            raise ValueError('模型额外配置仅支持 revision。')
        params = self.request_params()
        if params['attack'] == 'SA' and params['watermark'] not in ('KGW', 'Unigram'):
            raise ValueError('SA 当前支持 KGW / Unigram。')
        return self

    def snapshot(self):
        entry = self.models['default']
        public = {'source': entry.source, **({'path': entry.path} if entry.source == 'local_path' else {'repo': entry.repo})}
        if entry.extra: public['extra'] = dict(entry.extra)
        return {'version': 1, 'chapter': 7, 'toolkit': 'marksec', 'common': self.common.model_dump(),
                'models': {'default': public}, 'chapter_params': active_params(self.request_params())}


class ExperimentRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    config: ExperimentConfig


class ValidateRequest(BaseModel):
    role: Literal['default'] = 'default'
    entry: ModelEntry


def validate_entry(entry: ModelEntry, language: str = 'zh'):
    if entry.source == 'hf':
        ok = bool(re.fullmatch(r'[\w.-]+/[\w.-]+', entry.repo))
        checks = [{'id': 'repo_format', 'name': check_label({'id': 'repo_format'}, language), 'ok': ok,
                   'detail': entry.repo or ('Enter org/model' if language == 'en' else '请输入 org/model')}]
    else:
        path = Path(entry.path).expanduser()
        checks = [{'id': 'dir_exists', 'name': check_label({'id': 'dir_exists'}, language),
                   'ok': bool(entry.path) and path.is_absolute() and path.is_dir(), 'detail': entry.path}]
        checks += [{'id': 'config_json' if name == 'config.json' else 'tokenizer_config',
                    'name': check_label({'id': 'config_json' if name == 'config.json' else 'tokenizer_config'}, language),
                    'ok': bool(entry.path) and (path / name).is_file(), 'detail': ''}
                   for name in ('config.json', 'tokenizer_config.json')]
    return {'ok': all(check['ok'] for check in checks), 'checks': checks}


class DetectRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=16384)
    prompt: str | None = Field(default=None, max_length=4096)
    watermark: Literal['KGW', 'Unigram', 'SynthID', 'UW'] = 'KGW'
    gamma: float = Field(default=0.5, gt=0, lt=1, allow_inf_nan=False)
    delta: float = Field(default=2.0, ge=0, le=10, allow_inf_nan=False)
    z_threshold: float | None = Field(default=None, ge=0, le=10, allow_inf_nan=False)
    ngram_len: int = Field(default=5, ge=2, le=8)
    context_length: int = Field(default=5, ge=1, le=32)
    p_threshold: float = Field(default=0.0005, gt=0, lt=1, allow_inf_nan=False)


def create_app(engine: ToolkitEngine | None = None):
    runner = engine if engine is not None else WorkerManager(Settings.from_env())
    app = FastAPI(title='MarkSec toolkit API', version='0.1.1')
    app.state.engine = runner
    records = RecordStore()
    app.state.records = records

    def authorize(request: Request, authorization: str = Header(default='')):
        if runner.settings.api_token and not hmac.compare_digest(
            authorization, f'Bearer {runner.settings.api_token}',
        ):
            language = request_language(request)
            raise HTTPException(401, 'Invalid API token.' if language == 'en' else 'API 令牌无效。')

    async def execute(operation: str, http_request, language: str = 'zh', **kwargs):
        if engine is None:
            try:
                return await runner.execute(operation, kwargs, http_request, language=language)
            except RuntimeError as exc:
                if str(exc) == 'busy':
                    raise HTTPException(429, ('The toolkit is busy. Try again after the current request.' if language == 'en' else '工具包正在运行，请稍后重试。'),
                                        headers={'Retry-After': '5'}) from exc
                logging.getLogger(__name__).exception('MarkSec worker failed')
                raise HTTPException(503, ('Model execution failed. Check the model configuration and server logs.' if language == 'en' else '模型运行失败，请检查模型配置或服务日志。')) from exc
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            except TimeoutError as exc:
                raise HTTPException(504, 'The model request timed out.' if language == 'en' else '模型请求超时。') from exc
            except ConnectionError as exc:
                raise HTTPException(499, 'The client disconnected.' if language == 'en' else '客户端已断开连接。') from exc
            except Exception as exc:
                logging.getLogger(__name__).exception('MarkSec worker failed')
                raise HTTPException(503, ('Model execution failed. Check the model configuration and server logs.' if language == 'en' else '模型运行失败，请检查模型配置或服务日志。')) from exc
        if not engine.lock.acquire(blocking=False):
            raise HTTPException(429, ('The toolkit is busy. Try again after the current request.' if language == 'en' else '工具包正在运行，请稍后重试。'),
                                headers={'Retry-After': '5'})
        try:
            return getattr(engine, operation)(**kwargs)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except Exception as exc:
            logging.getLogger(__name__).exception('MarkSec model execution failed')
            raise HTTPException(503, ('Model execution failed. Check the model configuration and server logs.' if language == 'en' else '模型运行失败，请检查模型配置或服务日志。')) from exc
        finally:
            engine.lock.release()

    @app.get('/health')
    def health(request: Request):
        default_lang = os.environ.get('TRUSTLLM_LANG', 'zh')
        if default_lang not in _LANGUAGES: default_lang = 'zh'
        return {'status': 'ok', 'mode': 'live', 'service_mode': 'worker' if engine is None else 'in_process',
                'model_loaded': False if engine is None else engine.model is not None,
                'languages': ['zh', 'en'], 'default_lang': default_lang}

    @app.get('/', include_in_schema=False)
    def workbench():
        # Built-in workbench page. It must only use relative paths (v1/...) so the
        # same file works standalone and under the hub's /proxy/{toolkit}/ reverse proxy.
        return FileResponse(_WORKBENCH_HTML, media_type='text/html', headers={'Cache-Control': 'no-cache'})

    @app.get('/assets/{filename:path}', include_in_schema=False)
    def static_asset(filename: str):
        root = _WORKBENCH_HTML.parent.resolve()
        path = (root / filename).resolve()
        allowed = filename in ('env-card.js', 'workbench.js', 'evidence.js', 'experiments.js', 'workbench.css', 'reference-chat.css', 'lang.js')
        allowed = allowed or (Path(filename).parts[0] == 'lang' and Path(filename).suffix == '.js')
        if not allowed or not path.is_relative_to(root) or not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, headers={'Cache-Control': 'no-cache'})

    @app.get('/content/{asset:path}', include_in_schema=False)
    def content_asset(asset: str):
        root = _CONTENT_DIR.resolve()
        path = (root / asset).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, headers={'Cache-Control': 'no-cache'})

    @app.get('/api/env-card', dependencies=[Depends(authorize)])
    def env_card(request: Request):
        settings = runner.settings
        entry = ({'source': 'local_path', 'path': settings.model_id}
                 if settings.model_id.startswith('/') else {'source': 'hf', 'repo': settings.model_id})
        language = request_language(request)
        title = 'Generation model (shared by watermarking and scrubbing)' if language == 'en' else '生成模型（水印嵌入与擦除共用）'
        return {'toolkit': 'marksec', 'env': {'device': settings.device, 'dtype': settings.dtype, 'seed': settings.seed},
                'roles': [{'role': 'default', 'title': title,
                           'accepts': ['local_path', 'hf'], 'required': True, 'default': entry}]}

    @app.post('/api/real/validate', dependencies=[Depends(authorize)])
    def validate_model(payload: ValidateRequest, request: Request):
        return validate_entry(payload.entry, request_language(request))

    @app.post('/v1/config', dependencies=[Depends(authorize)])
    def configure(payload: RuntimeConfig, request: Request):
        language = request_language(request)
        entry = payload.models.get('default')
        if entry is None:
            raise HTTPException(422, 'Select a generation model for this chapter.' if language == 'en' else '请选择本章生成模型。')
        report = validate_entry(entry, language)
        if not report['ok']:
            failed = [check_label(c, language) for c in report['checks'] if not c['ok']]
            raise HTTPException(422, ('Validation failed: ' + ', '.join(failed)) if language == 'en' else '；'.join(name + '未通过校验' for name in failed))
        settings = replace(runner.settings, model_id=entry.path if entry.source == 'local_path' else entry.repo,
                           local_files_only=entry.source == 'local_path', **payload.env.model_dump(exclude={'lang'}))
        if engine is not None:
            if not engine.lock.acquire(blocking=False):
                raise HTTPException(409, 'Change the model configuration after the current run finishes.' if language == 'en' else '当前运行结束后再修改模型配置。')
            try:
                engine.model = engine.tokenizer = None
                engine.settings = settings
            finally:
                engine.lock.release()
        else:
            # Running workers already own a snapshot; the next worker sees this config.
            runner.settings = settings
        return {'ok': True, 'model': settings.model_id, 'effective': 'next_run'}

    @app.get('/v1/examples')
    def examples(request: Request):
        return json.loads((_CONTENT_DIR / request_language(request) / 'examples.json').read_text(encoding='utf-8'))

    @app.get('/v1/replays')
    def replays(request: Request):
        path = _CONTENT_DIR / request_language(request) / 'recorded' / 'index.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else []

    @app.get('/v1/replays/{scene_id}')
    def replay(scene_id: str, request: Request):
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', scene_id):
            raise HTTPException(404)
        directory = _CONTENT_DIR / request_language(request) / 'recorded'
        index = json.loads((directory / 'index.json').read_text()) if (directory / 'index.json').exists() else []
        if scene_id not in {item['id'] for item in index}:
            language = request_language(request)
            raise HTTPException(404, 'No recorded replay is available for this combination.' if language == 'en' else '该组合暂无实测回放。')
        return FileResponse(directory / f'{scene_id}.json', headers={'Cache-Control': 'no-cache'})

    @app.get('/v1/principles')
    def principles(request: Request):
        return json.loads((_CONTENT_DIR / request_language(request) / 'principles.json').read_text(encoding='utf-8'))

    def experiment_settings(config, language='zh'):
        entry = config.models['default']
        if not validate_entry(entry, language)['ok']:
            raise HTTPException(422, 'The model path or repository ID failed validation.' if language == 'en' else '生成模型路径或仓库 ID 未通过校验。')
        return replace(runner.settings, model_id=entry.path if entry.source == 'local_path' else entry.repo,
                       local_files_only=entry.source == 'local_path', model_revision=entry.extra.get('revision', 'main'),
                       **config.common.model_dump(exclude={'lang'}))

    @app.post('/v1/experiments/preview', dependencies=[Depends(authorize)])
    def preview_experiment(payload: ExperimentRequest, request: Request):
        experiment_settings(payload.config, request_language(request))
        snapshot = payload.config.snapshot()
        return {'config': snapshot, 'config_hash': config_hash(snapshot),
                'yaml': yaml.safe_dump(snapshot, allow_unicode=True, sort_keys=False)}

    @app.get('/v1/records', dependencies=[Depends(authorize)])
    def list_records():
        return records.list()

    def get_record(record_id, language='zh'):
        try: return records.get(record_id)
        except (FileNotFoundError, ValueError): raise HTTPException(404, 'Experiment record not found.' if language == 'en' else '未找到实验记录。')

    @app.get('/v1/records/{record_id}', dependencies=[Depends(authorize)])
    def read_record(record_id: str, request: Request):
        return get_record(record_id, request_language(request))

    @app.get('/v1/records/{record_id}/export/{kind}', dependencies=[Depends(authorize)])
    def export_record(record_id: str, kind: Literal['json', 'yaml'], request: Request):
        record = get_record(record_id, request_language(request))
        data = (yaml.safe_dump(record['config'], allow_unicode=True, sort_keys=False) if kind == 'yaml'
                else json.dumps(record, ensure_ascii=False, indent=2))
        return Response(data, media_type='application/yaml' if kind == 'yaml' else 'application/json',
                        headers={'Content-Disposition': f'attachment; filename="{record_id}.{kind}"'})

    @app.post('/v1/experiments/stream', dependencies=[Depends(authorize)])
    async def stream_experiment(payload: ExperimentRequest, request: Request):
        language = request_language(request)
        if engine is not None:
            raise HTTPException(501, 'Interactive recording requires worker service mode.' if language == 'en' else '交互记录需要 worker 服务模式。')
        snapshot = payload.config.snapshot()
        settings = experiment_settings(payload.config, language)
        events = runner.stream(payload.config.request_params(), request, settings_override=settings, language=language)
        try:
            first = await anext(events)
        except RuntimeError as exc:
            raise HTTPException(429 if str(exc) == 'busy' else 503,
                                ('The current task is still running. Try again shortly.' if language == 'en' else '当前任务仍在运行，请稍后重试。') if str(exc) == 'busy' else ('Failed to start the model process.' if language == 'en' else '模型进程启动失败。')) from exc
        try:
            record = records.begin(snapshot)
        except Exception:
            await events.aclose()
            raise

        async def body():
            partial = ''
            completed = False
            encode = lambda event: json.dumps(event, ensure_ascii=False) + '\n'
            try:
                yield encode({'type': 'record', 'record_id': record['id'], 'config_hash': record['config_hash']})
                yield encode(first)
                async for event in events:
                    if event['type'] == 'delta': partial += event['text']
                    elif event['type'] == 'answer': partial = event['text']
                    elif event['type'] == 'result':
                        records.finish(record, 'succeeded', result=event['result'])
                        completed = True
                    elif event['type'] == 'error':
                        records.finish(record, 'failed', partial=partial, error=event['error'])
                        completed = True
                    yield encode(event)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logging.getLogger(__name__).exception('Recorded experiment failed')
                message = ('The model request timed out.' if language == 'en' else '模型请求超时。') if isinstance(exc, TimeoutError) else ('The run did not finish. Check the record or try again.' if language == 'en' else '运行未完成，请查看记录或重试。')
                records.finish(record, 'failed', partial=partial, error=message)
                completed = True
                yield encode({'type': 'error', 'error': message, 'record_id': record['id']})
            finally:
                try:
                    if not completed:
                        records.finish(record, 'stopped', partial=partial, error='Run stopped or connection interrupted.' if language == 'en' else '用户停止或连接中断。')
                finally:
                    await events.aclose()
        return StreamingResponse(body(), media_type='application/x-ndjson',
                                 headers={'Cache-Control': 'no-cache, no-transform', 'X-Accel-Buffering': 'no'})

    @app.get('/v1/capabilities', dependencies=[Depends(authorize)])
    def capabilities():
        return runner.capabilities()

    @app.get('/v1/model/status', dependencies=[Depends(authorize)])
    def model_status():
        return runner.status() if engine is None else {
            'service_mode': 'in_process', 'loaded': engine.model is not None,
            'model': engine.settings.model_id, 'device': engine.device,
            'dtype': engine.settings.dtype, 'active_runs': int(engine.lock.locked()),
        }

    @app.get('/v1/presets')
    def presets(request: Request):
        directory = _CONTENT_DIR / request_language(request) / 'presets'
        return [json.loads((directory / f'{method}-{attack}.json').read_text(encoding='utf-8'))
                for method in ('kgw', 'unigram', 'uw', 'synthid')
                for attack in ('rw', 'llmp')]

    @app.post('/v1/run', dependencies=[Depends(authorize)])
    async def run(request: RunRequest, http_request: Request):
        return await execute('run', http_request, request_language(http_request), **request.model_dump())

    @app.post('/v1/run_stream', dependencies=[Depends(authorize)])
    async def run_stream(request: RunRequest, http_request: Request):
        if engine is not None:
            raise HTTPException(501, 'Streaming requires worker service mode.' if request_language(http_request) == 'en' else '流式接口需要 worker 服务模式。')
        language = request_language(http_request)
        events = runner.stream(request.model_dump(), http_request, language=language)
        try:
            first = await anext(events)
        except RuntimeError as exc:
            if str(exc) == 'busy':
                raise HTTPException(429, ('The current task is still running. Try again shortly.' if language == 'en' else '当前任务仍在运行，请稍后重试。'), headers={'Retry-After': '5'}) from exc
            raise HTTPException(503, ('Failed to start the model process.' if language == 'en' else '模型进程启动失败。')) from exc

        async def body():
            try:
                yield json.dumps(first, ensure_ascii=False) + '\n'
                async for event in events:
                    yield json.dumps(event, ensure_ascii=False) + '\n'
            except (TimeoutError, ValueError, RuntimeError) as exc:
                logging.getLogger(__name__).exception('MarkSec streaming failed')
                message = ('The model request timed out.' if language == 'en' else '模型请求超时。') if isinstance(exc, TimeoutError) else ('The model stream stopped. Check the configuration or try again.' if language == 'en' else '模型生成流中断，请检查配置或重试。')
                yield json.dumps({'type': 'error', 'error': message}, ensure_ascii=False) + '\n'
            finally:
                await events.aclose()
        return StreamingResponse(body(), media_type='application/x-ndjson',
                                 headers={'Cache-Control': 'no-cache, no-transform', 'X-Accel-Buffering': 'no'})

    @app.post('/v1/detect', dependencies=[Depends(authorize)])
    async def detect(request: DetectRequest, http_request: Request):
        return await execute('detect', http_request, request_language(http_request), **request.model_dump())

    return app


app = create_app()
