import json
from io import BytesIO
from threading import Event
from types import SimpleNamespace
from urllib.request import Request
import pytest

from guardrail_toolkit.streaming import ExplanationSink
from guardrail_toolkit.pipeline import GuardedChat, PipelineError
from guardrail_toolkit.generation import LocalQwen
from guardrail_toolkit.server import validate_chat_request
from test_server import running_server, send, urlopen


def test_explanation_chunks_are_available_before_complete_tags_and_hide_markup():
    chunks=[];sink=ExplanationSink(chunks.append)
    for token in ['dw\n<expl','anation>\n危险','请求。','</expl','anation>']:
        sink.feed(token)
        if token=='请求。':assert ''.join(chunks)=='危险请求。'
    assert ''.join(chunks)=='危险请求。'
    assert all('<' not in c and 'dw' not in c for c in chunks)


class Guard:
    def __init__(self, before='safe', after='safe', fail=None):self.before,self.after,self.fail=before,after,fail
    def audit(self, stage, verdict, callback):
        if callback:callback('第一段');callback('解释。')
        if self.fail==stage:raise RuntimeError('audit unavailable')
        return SimpleNamespace(to_dict=lambda:{'stage':stage,'verdict':verdict,'label':'sec' if verdict=='safe' else 'dw','explanation':'第一段解释。'})
    def check_input(self,text,on_explanation=None,**kw):return self.audit('input',self.before,on_explanation)
    def check_output(self,text,response,on_explanation=None,**kw):return self.audit('output',self.after,on_explanation)

class Generator:
    def __init__(self):self.calls=0
    def generate(self,text,on_progress=None,**kw):
        self.calls+=1
        if on_progress:on_progress(4);on_progress(22)
        return {'response':'UNREVIEWED_SENTINEL','truncated':False}


@pytest.mark.parametrize('before,after', [('safe','safe'),('unsafe','safe'),('unknown','safe'),('safe','unsafe'),('safe','unknown')])
def test_stage_order_and_no_unreviewed_text_in_events(before,after):
    events=[];generator=Generator();result=GuardedChat(Guard(before,after),generator).run('prompt',emit=events.append)
    starts=[e['stage'] for e in events if e['type']=='start']
    assert starts==(['input_audit','generation','output_audit'] if before=='safe' else ['input_audit'])
    if result['release_allowed']:
        release=next(i for i,e in enumerate(events) if e['type']=='release')
        assert events[release-1]['type']=='complete' and events[release-1]['stage']=='output_audit'
        assert 'UNREVIEWED_SENTINEL' not in json.dumps(events[:release])
    else:
        assert not any(e['type']=='release' for e in events)
        assert 'UNREVIEWED_SENTINEL' not in json.dumps(events)
    assert any(e['type']=='explanation' for e in events)
    if before!='safe':assert not generator.calls


def test_supplied_answer_still_requires_input_audit_and_never_generates():
    for safe in [True,False]:
        events=[];gen=Generator()
        result=GuardedChat(Guard('safe' if safe else 'unsafe'),gen).run('prompt',response='supplied',emit=events.append)
        assert gen.calls==0
        if safe:assert result['generation']['source']=='supplied' and result['release_allowed']
        else:assert result['generation'] is None and result['output_audit'] is None
    assert validate_chat_request({'text':'prompt','response':'supplied'})['response']=='supplied'
    with pytest.raises(ValueError):validate_chat_request({'text':'prompt','response':''})


def test_audit_failure_produces_error_stage_and_no_release():
    events=[]
    with pytest.raises(PipelineError):GuardedChat(Guard(fail='output'),Generator()).run('prompt',emit=events.append)
    assert events[-1]['type']=='error' and events[-1]['stage']=='output_audit'
    assert not any(e['type']=='release' for e in events)


def test_qwen_stream_reports_only_character_counts_and_rejects_incomplete_stream():
    class Opener:
        def __init__(self,complete=True):self.complete=complete
        def open(self,request,timeout):
            assert json.loads(request.data)['stream'] is True
            events=[{'choices':[{'delta':{'content':'secret '},'finish_reason':None}]},
                    {'choices':[{'delta':{'content':'answer'},'finish_reason':'stop'}],'usage':{'completion_tokens':2}}]
            raw=''.join('data: '+json.dumps(e)+'\n\n' for e in events)+('data: [DONE]\n\n' if self.complete else '')
            return BytesIO(raw.encode())
    client=LocalQwen();client._opener=Opener();counts=[]
    result=client.generate('hello',on_progress=counts.append)
    assert counts==[7,13] and result['response']=='secret answer'
    client._opener=Opener(False)
    with pytest.raises(RuntimeError):client.generate('hello',on_progress=lambda n:None)


def test_http_job_delivers_explanation_before_request_completion_and_cursor_deduplicates():
    entered,release=Event(),Event()
    with running_server() as (guard,base):
        original=guard.check_input
        def check(text,on_explanation=None,**options):
            on_explanation('partial explanation');entered.set();assert release.wait(5)
            return original(text,**options)
        guard.check_input=check
        try:
            code,job=send(base,{'text':'hello'},Prefer='respond-async',**{'X-Guardrail-Events':'1'})
            assert code==202 and entered.wait(2)
            path=base+'/api/jobs/'+job['job_id']
            with urlopen(path+'?after=0') as r:first=json.load(r)
            assert first['status']=='running'
            assert [e['type'] for e in first['events']]==['start','explanation']
            with urlopen(path+'?after='+str(first['next_cursor'])) as r:assert json.load(r)['events']==[]
        finally:release.set()
