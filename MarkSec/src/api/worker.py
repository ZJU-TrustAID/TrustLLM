"""One request per process; stdout is reserved for one NDJSON response."""

from __future__ import annotations

import json
import os
import sys
import traceback
from contextlib import redirect_stdout


def main():
    protocol = sys.stdout
    streaming = False
    def emit(event):
        protocol.write(json.dumps(event, ensure_ascii=False) + '\n')
        protocol.flush()
    try:
        request = json.loads(sys.stdin.readline())
        streaming = request.get('operation') == 'run_stream'
        with redirect_stdout(sys.stderr):
            from .engine import Settings, ToolkitEngine

            settings = Settings(**request['settings'])
            engine = ToolkitEngine(settings)
            operation = request['operation']
            if operation not in ('run', 'detect', 'run_stream'):
                raise ValueError('Unsupported operation.')
            result = (engine.run(**request['params'], on_event=emit) if streaming
                      else getattr(engine, operation)(**request['params']))
        response = {'ok': True, 'result': result}
    except ValueError as exc:
        response = {'ok': False, 'error_type': 'validation', 'error': str(exc)}
    except Exception as exc:
        traceback.print_exc(file=sys.stderr)
        response = {'ok': False, 'error_type': 'execution', 'error': str(exc)}
    if streaming:
        response = ({'type': 'result', 'result': response['result']} if response['ok'] else
                    {'type': 'error', 'error': response['error'] if response['error_type'] == 'validation'
                     else ('Model execution failed. Check the model configuration or server logs.' if os.environ.get('TRUSTLLM_LANG') == 'en' else '模型运行失败，请检查模型配置或服务日志。')})
    emit(response)


if __name__ == '__main__':
    main()
