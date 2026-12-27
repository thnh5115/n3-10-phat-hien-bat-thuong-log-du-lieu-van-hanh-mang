"""Read-only component/quality status; never accepts a filesystem path from HTTP."""
from fastapi import APIRouter, HTTPException
from poc.ingestion.w08_fixture import load_fixture


def router_for(derived, pipeline_root=None, reader=None):
    router=APIRouter(prefix='/api/schedule/v1')

    @router.get('/pipeline')
    def pipeline():
        try:
            from .pipeline_status import read_status
            return read_status(pipeline_root,reader)
        except Exception:raise HTTPException(503,detail='Live pipeline receipt unavailable') from None

    @router.get('/status')
    def status():
        components={}
        for name in ('registered','controls','lab'):
            if name=='controls' and not derived.controls:
                components[name]={'status':'disabled'}
                continue
            try:
                run,_,_,binding,mode=derived.context(name)
                components[name]={'status':'ready','run_id':run,'source_binding':binding,'data_mode':mode}
            except Exception: components[name]={'status':'unavailable'}
        source=load_fixture()
        quality=[]
        for stream in ('log','metric'):
            for row in source[stream]:
                reasons=[]
                if row['event_time'] is None:reasons.append('timezone-unknown (replay quarantine)')
                if stream=='metric' and row['value'] is None:reasons.append('missing-value (not scoreable)')
                if reasons:quality.append({'record_id':row['record_id'],'stream':stream,'reasons':reasons,'evidence_ref':row['evidence_ref']})
        return {'contract_version':'schedule-status-v1','data_mode':'SYNTHETIC','components':components,
                'quality':quality,'counts':{'input':53,'scored':52,'missing':1,'replay_eligible':52,'quarantined':1},
                'live_pipeline':'Use verified CLI receipt; console ACK remains LOCAL_SQLITE'}

    @router.get('/record/{dataset}/{reference}')
    def record(dataset:str,reference:str):
        if dataset=='controls' and not derived.controls:raise HTTPException(403,detail='Control dataset disabled')
        try:
            run,rows,items,binding,mode=derived.context(dataset)
            ids={reference}
            for item in items:
                if reference==item['unit_id']:ids.add(item['record_id'])
            for stream in rows.values():
                for row in stream:
                    if row['record_id'] in ids:
                        return {'dataset':dataset,'run_id':run,'source_binding':binding,'data_mode':mode,'record':row}
        except Exception:raise HTTPException(503,detail='Record source unavailable') from None
        raise HTTPException(404,detail='Not found')
    return router
