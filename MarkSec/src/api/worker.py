"""Loop over requests in one worker; stdout is reserved for protocol messages."""

from __future__ import annotations

import gc
import json
import os
import random
import sys
import traceback
from contextlib import redirect_stdout

from dotenv import load_dotenv
from src.model_paths import use_default_hf_endpoint
from .i18n import message as translate_message

load_dotenv()
use_default_hf_endpoint()


def _fingerprint(settings, language):
    return (*tuple(getattr(settings, key) for key in (
        'model_id', 'model_revision', 'device', 'dtype', 'local_files_only',
    )), language)


class WarmMismatchError(RuntimeError):
    pass


def _begin_request(params, settings):
    seed = int(params.get('seed', settings.seed))
    random.seed(seed)
    try:
        import numpy as np
        import torch
        np.random.seed(seed)
        torch.manual_seed(seed)
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(seed)
    except Exception:
        # A failed optional reseed is reported by the model operation itself if relevant.
        pass


def _end_request():
    gc.collect()
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


def main():
    protocol = sys.stdout
    engine = None
    engine_fingerprint = None

    def emit(event):
        protocol.write(json.dumps(event, ensure_ascii=False) + '\n')
        protocol.flush()

    for raw in sys.stdin:
        if not raw.strip():
            continue
        streaming = False
        language = os.environ.get('TRUSTLLM_LANG', 'zh')
        response = None
        try:
            request = json.loads(raw)
            if not isinstance(request, dict):
                raise ValueError('Invalid worker request.')
            language = request.get('language') if request.get('language') in ('zh', 'en') else language
            os.environ['TRUSTLLM_LANG'] = language
            streaming = request.get('operation') == 'run_stream'
            with redirect_stdout(sys.stderr):
                from .engine import Settings, ToolkitEngine
                from src.util.env import resolve_model_path

                settings = Settings(**request['settings'])
                fingerprint = _fingerprint(settings, language)
                if engine is None:
                    if streaming:
                        emit({'type': 'status', 'phase': 'locating_model'})

                    def report_progress(stage, **info):
                        if not streaming:
                            return
                        if stage == 'download':
                            emit({'type': 'status', 'phase': 'downloading_model',
                                  'received': info.get('received', 0), 'total': info.get('total')})

                    resolved_model_id = resolve_model_path(
                        settings.model_id, revision=settings.model_revision,
                        log=lambda line: print(line, file=sys.stderr, flush=True),
                        progress=report_progress,
                    )
                    if streaming:
                        emit({'type': 'status', 'phase': 'model_ready'})
                    engine = ToolkitEngine(settings)
                    engine.resolved_model_id = resolved_model_id
                    engine_fingerprint = fingerprint
                elif fingerprint != engine_fingerprint:
                    raise WarmMismatchError(translate_message(language, 'error.warm_mismatch'))
                else:
                    # Seed and non-weight settings can change between requests.
                    engine.settings = settings
                operation = request['operation']
                if operation not in ('run', 'detect', 'run_stream', 'attack'):
                    raise ValueError('Unsupported operation.')
                params = request.get('params') or {}
                _begin_request(params, settings)
                result = (engine.run(**params, on_event=emit) if streaming
                          else getattr(engine, operation)(**params))
            response = {'ok': True, 'result': result}
        except ValueError as exc:
            response = {'ok': False, 'error_type': 'validation', 'error': str(exc)}
        except WarmMismatchError as exc:
            response = {'ok': False, 'error_type': 'execution', 'error_code': 'warm_mismatch', 'error': str(exc)}
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            response = {'ok': False, 'error_type': 'execution', 'error': str(exc)}

        if streaming:
            if response['ok']:
                emit({'type': 'result', 'result': response['result']})
            else:
                passthrough = (
                    response['error_type'] == 'validation'
                    or response.get('error_code') == 'warm_mismatch'
                )
                message = response['error'] if passthrough else (
                    'Model execution failed. Check the model configuration or server logs.'
                    if language == 'en' else '模型运行失败，请检查模型配置或服务日志。'
                )
                emit({'type': 'error', 'code': response.get('error_code'), 'error': message})
        else:
            emit(response)
        _end_request()


if __name__ == '__main__':
    main()
