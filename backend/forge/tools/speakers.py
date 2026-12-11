"""Human speaker identities. Raw detections and TTS voice bindings stay separate.

AI-based corrections use the existing dubbed script and registry. Human
corrections use a separate draft with its own history and a published snapshot.
GETs derive defaults without creating or rewriting project artifacts.
"""
from __future__ import annotations
import copy,hashlib,json,re,threading,time,uuid,subprocess
from pathlib import Path
from ..atomicio import atomic_write_json,read_json
from ..project import require_project,load_project,ProjectError
from ..paths import ffmpeg_bin
from ..manifest import iso_now
from .speaker_storage import WriteBatch, recover

PALETTE=['#569fe8','#e59a4c','#54bc86','#e980aa','#ae8ce8','#4cc2ce','#d4bf54','#dd7966','#9fbb5b','#8f9fe8','#4bb49f','#cb83cb','#89b4c7','#c7a17b','#c4d486','#b7a8d9']
_FIELDS=('speaker_ref','speaker_override','speaker_origin')
_LOCKS={}
def _lock(slug):return _LOCKS.setdefault(slug,threading.RLock())
def _path(d):return d/'work/speakers/registry.json'
def _human_path(d):
    return d / 'work/speakers/human-mapping.json'


def _workflow(d):
    return read_json(d/'project.json',default={}).get('dubbing_workflow')

def _review_root(d):
    return d/'work/speakers/review' if _workflow(d) else d/'work/segments'

def _script_path(d):
    return _review_root(d)/'assignments.json' if _workflow(d) else d/'work/script/dubbed.json'

def _script(d):return read_json(_script_path(d),default={'revision':0,'lines':[]})
def _raw(d):
 docs=[(p,read_json(p,default={})) for p in sorted(_review_root(d).glob('scene_*.json'))]
 return docs,[l for _,doc in docs for l in doc.get('lines',[])]
def color(sid):
 match=re.search(r'(\d+)$',str(sid));i=int(match[1])-1 if match else int(hashlib.sha256(str(sid).encode()).hexdigest()[:8],16)
 
 if match:return PALETTE[i%len(PALETTE)]
 # Named IDs get a stable extra hue rather than repeating the numbered palette.
 import colorsys
 hue=(i*0.61803398875)%1
 return '#'+''.join(f'{round(v*255):02x}' for v in colorsys.hls_to_rgb(hue,.66,.48))
def _alias(reg,sid):
 seen=set()
 while sid is not None and sid in reg.get('aliases',{}):
  if sid in seen:return None
  seen.add(sid);sid=reg['aliases'][sid]
 return sid

def resolve(line,script_line,reg):
 raw=line.get('raw_speaker_ref',line.get('speaker_ref'))
 if 'speaker_override' in script_line:return _alias(reg,script_line['speaker_override']),'segment'
 if reg.get('mode') == 'human':
  return None, 'unmapped'
 legacy=script_line.get('speaker_ref')
 if legacy and legacy!=raw:return _alias(reg,legacy),'script'
 scene=reg.get('scene_mappings',{}).get(line.get('scene_id','scene_001'),{})
 if raw in scene:return _alias(reg,scene[raw]),'scene'
 return _alias(reg,raw),'raw'

def _load(slug, mode='ai'):
 d=require_project(slug)
 with _lock(slug):recover(d)
 docs,lines=_raw(d);script=_script(d);byid={l['line_id']:l for l in script.get('lines',[])}
 if mode == 'human':
  reg = read_json(_human_path(d), default={})
 elif mode == 'effective':
  reg = (read_json(_human_path(d), default={}) or {}).get('published')
  mode = 'human' if reg else 'ai'
  if mode == 'ai':
   reg = read_json(_path(d), default={})
 else:
  reg = read_json(_path(d), default={})
 reg = reg or {}
 if mode == 'human':
  reg['mode'] = 'human'
  script = {'revision': script.get('revision', 0), 'lines': [
   {'line_id': lid, 'speaker_ref': sid, 'speaker_override': sid}
   for lid, sid in reg.get('assignments', {}).items()
  ]}
  byid = {line['line_id']: line for line in script['lines']}
 reg.setdefault('schema_version','1.0');reg.setdefault('revision',0)
 for key,default in [('speakers',{}),('scene_mappings',{}),('aliases',{}),('overlap_reviews',{}),('split_parents',{}),('undo',[]),('redo',[]),('recent_operations',{})]:reg.setdefault(key,default)
 candidates={l.get('speaker_ref') for l in lines}|{l.get('speaker_ref') for l in script.get('lines',[]) if 'speaker_override' not in l}
 if mode == 'ai':
  for sid in sorted(x for x in candidates if x and x not in reg['aliases']):
   reg['speakers'].setdefault(sid, {'id':sid, 'name':'', 'color':color(sid)})
 
 for sid,card in reg['speakers'].items():
  if not card.get('custom_color'):card['color']=color(sid)
 return d,docs,lines,script,byid,reg

def _speaker_fields(line, assignment, registry):
    speaker, origin = resolve(line, assignment, registry)
    return {
        'raw_speaker_ref': line.get('raw_speaker_ref', line.get('speaker_ref')),
        'speaker_ref': speaker,
        'resolved_speaker_ref': speaker,
        'speaker_resolution': origin,
        'speaker_mapping': registry.get('mode', 'ai'),
        'speaker_color': registry['speakers'].get(speaker, {}).get('color'),
        'overlap_review': bool(registry['overlap_reviews'].get(line['line_id'])),
        'text_redistribution_required': bool(line.get('text_redistribution_required')),
    }


def enriched(slug, mode='effective', *, review=False):
    with _lock(slug):
        if not review and mode == 'effective' and _workflow(require_project(slug)):
            from .dubbing_workflow import final_lines
            return final_lines(slug)
        _, _, lines, _, assignments, registry = _load(slug, mode)
        return [
            {**line, **_speaker_fields(line, assignments.get(line['line_id'], {}), registry)}
            for line in lines
        ]


def apply_published_to_script(slug, document):
    # Keep canonical script content and its revision intact. Only the read view changes.
    if _workflow(require_project(slug)) or not _human_path(require_project(slug)).is_file():
        return document
    lines = enriched(slug)
    if not lines or lines[0]['speaker_mapping'] != 'human':
        return document
    by_id = {line['line_id']: line['speaker_ref'] for line in lines}
    return {
        **document,
        'lines': [
            {**{k: v for k, v in line.items() if k not in _FIELDS},
             'speaker_ref': by_id.get(line['line_id']), 'speaker_origin': 'human'}
            for line in document['lines']
        ],
    }

def _validate_loaded(d,docs,lines,script,byid,reg):
 ids={l['line_id'] for l in lines};issues=[];warnings=[]
 human = reg.get('mode') == 'human'
 for l in lines:
  sid,origin=resolve(l,byid.get(l['line_id'],{}),reg)
  if not sid:
   if human and 'speaker_override' in byid.get(l['line_id'], {}) and byid[l['line_id']]['speaker_override'] is None:
    warnings.append({'line_id': l['line_id'], 'code': 'UNRESOLVED', 'message': 'Explicitly unresolved. TTS uses the project default voice.'})
   else:
    issues.append({'line_id': l['line_id'], 'code': 'UNMAPPED' if human else 'UNKNOWN', 'message': 'No resolved speaker'})
  elif sid not in reg['speakers']:issues.append({'line_id':l['line_id'],'code':'INVALID_SPEAKER','message':str(sid)})
  if l.get('text_redistribution_required'):issues.append({'line_id':l['line_id'],'code':'TEXT_REDISTRIBUTION','message':'Split text requires manual redistribution'})
  if reg['overlap_reviews'].get(l['line_id']):issues.append({'line_id':l['line_id'],'code':'OVERLAP_REVIEW','message':'Simultaneous speech requires review'})
  sl=byid.get(l['line_id'],{})
  if 'speaker_override' in sl and sl.get('speaker_ref')!=sl['speaker_override']:issues.append({'line_id':l['line_id'],'code':'CONFLICT','message':'Manual override and script speaker disagree'})
 for sl in script.get('lines',[]):
  if sl['line_id'] not in ids:issues.append({'line_id':sl['line_id'],'code':'ORPHANED_SEGMENT','message':'Script references a missing segment'})
 for scene,mapping in reg['scene_mappings'].items():
  for raw,sid in mapping.items():
   if sid is not None and _alias(reg,sid) not in reg['speakers']:issues.append({'code':'INVALID_SCENE_MAPPING','message':f'{scene}/{raw} → {sid}'})
 for sid,card in reg['speakers'].items():
  if card.get('id')!=sid or not re.fullmatch(r'#[0-9a-fA-F]{6}',card.get('color','')):issues.append({'code':'INVALID_CARD','message':sid})
 for sid in reg['aliases']:
  if _alias(reg,sid) is None:issues.append({'code':'ALIAS_CYCLE','message':sid})
 if not lines:issues.append({'code':'NO_SEGMENTS','message':'No dialogue segments to validate'})
 if len(ids)!=len(lines):issues.append({'code':'DUPLICATE_SEGMENT','message':'Raw segment IDs are not unique'})
 script_ids=[l['line_id'] for l in script.get('lines',[])]
 if len(set(script_ids))!=len(script_ids):issues.append({'code':'CONFLICTING_SEGMENT','message':'Duplicate script segment references'})
 pairs={(l.get('scene_id','scene_001'),l.get('speaker_ref')) for l in lines}
 for scene,mapping in reg['scene_mappings'].items():
  for raw in mapping:
   if (scene,raw) not in pairs:issues.append({'code':'ORPHANED_SCENE_MAPPING','message':f'{scene}/{raw} does not exist'})
 for lid in reg['overlap_reviews']:
  if lid not in ids:issues.append({'code':'ORPHANED_SEGMENT','line_id':lid,'message':'Overlap review refers to a missing line'})
 for sid in reg['speakers']:
  if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,80}',str(sid)):issues.append({'code':'INVALID_SPEAKER_ID','message':str(sid)})
 return {'ok':not issues,'issues':issues,'warnings':warnings,'segments':len(lines),'speakers':len(reg['speakers']),'revision':reg['revision'],'note':'Structural validation does not verify character identity by listening or recognition.'}

def validate(slug):
 with _lock(slug):return _validate_loaded(*_load(slug))

def state(slug, mode='ai'):
 with _lock(slug):
  d,docs,lines,script,byid,reg=_load(slug, mode);counts={};first={}
  fields = {}
  for line in lines:
   lid = line['line_id']
   fields[lid] = _speaker_fields(line, byid.get(lid, {}), reg)
   sid = fields[lid]['speaker_ref']
   counts[sid]=counts.get(sid,0)+1
   first[sid]=min(first.get(sid,float('inf')),float(line.get('start',0)))
  cards=[]
  for sid,card in reg['speakers'].items():
   c={**card,'count':counts.get(sid,0),'first_appearance':first.get(sid)}
   if c.get('portrait'):c['portrait_url']=f'/api/projects/{slug}/speakers/portraits/{c["portrait"]}'
   cards.append(c)
  human = reg if mode == 'human' else read_json(_human_path(d), default={})
  published = (human or {}).get('published') or {}
  progress = {}
  if mode == 'human':
   mapped = sum(counts.get(sid, 0) for sid in reg['speakers'])
   unresolved = sum(lid in fields and sid is None for lid, sid in reg.get('assignments', {}).items())
   progress = {'mapped': mapped, 'remaining': len(lines) - mapped, 'unresolved': unresolved}
  return {'mode':mode,'line_speakers':fields,'published_revision':published.get('revision'),'progress':progress,'slug':slug,'revision':reg['revision'],'script_revision':script.get('revision',0),'speakers':cards,'can_undo':bool(reg['undo']),'can_redo':bool(reg['redo']),'undo_label':reg['undo'][-1].get('action') if reg['undo'] else None,'redo_label':reg['redo'][-1].get('action') if reg['redo'] else None,'recent_operations':reg['recent_operations'],'validation':_validate_loaded(d,docs,lines,script,byid,reg),'single_narrator':load_project(slug).get('speaker_mode')=='single' and len(cards)<=1,'validated':reg.get('validated_revision')==reg['revision'],'scene_mappings':reg['scene_mappings']}

def _save_script(d,script,write=atomic_write_json):
 script['revision']=int(script.get('revision',0))+1;script['updated_at']=iso_now()
 path=_script_path(d)
 write(path.parent/'revisions'/f'{script["revision"]}.json',script)
 write(path,script)

def _flag_takes(d,before,after,write=atomic_write_json):
 saved={}
 for lid,sid in after.items():
  if before.get(lid)==sid:continue
  p=d/'takes'/f'{lid}.json';take=read_json(p,default={})
  if not take:continue
  saved[lid]={k:take[k] for k in ('speaker_review_required','speaker_identity_before','speaker_identity_after') if k in take};saved[lid]['wav_sha256']=take.get('wav_sha256')
  take.update(speaker_review_required=True,speaker_identity_before=before.get(lid),speaker_identity_after=sid)
  write(p,take)
 return saved

def _registry_delta(before,after):
 patch={}
 for table in ('speakers','scene_mappings','aliases','overlap_reviews','split_parents'):
  a=before.get(table,{}) or {};b=after.get(table,{}) or {};changes={}
  for key in a.keys()|b.keys():
   if a.get(key)!=b.get(key) or (key in a)!=(key in b):changes[key]={'present':key in a,'value':copy.deepcopy(a.get(key))}
  if changes:patch[table]=changes
 return patch

def _inverse_patch(reg,patch):
 return {table:{key:{'present':key in reg[table],'value':copy.deepcopy(reg[table].get(key))} for key in changes} for table,changes in patch.items()}

def mutate(slug,action,payload,expected_revision=None,expected_script_revision=None,operation_id=None,*,mode='ai'):
 with _lock(slug):
  human = mode == 'human'
  if human and action in ('scene_map', 'split', 'redistribute'):
   raise ProjectError('SPEAKER_ACTION_MODE', 'This action is available in AI Mapping.')
  d,docs,lines,script,byid,reg=_load(slug, mode)
  ai_is_effective = not human and not (read_json(_human_path(d), default={}) or {}).get('published')
  if operation_id and operation_id in reg['recent_operations']:
   receipt=reg['recent_operations'][operation_id]
   if receipt.get('action') and (receipt['action']!=action or receipt.get('payload_sha256')!=hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()):raise ProjectError('OPERATION_ID_CONFLICT','This operation ID was already used for a different edit')
   return {**state(slug, mode),'created_speaker_id':receipt.get('created_speaker_id'),'replayed_operation':True,'operation_revision':receipt['revision'],'operation_script_revision':receipt.get('script_revision',script.get('revision',0)),'operation_id':operation_id,'changes':[],'script_fields':{},'take_review':{}}
  if operation_id and not re.fullmatch(r'[A-Za-z0-9_-]{8,80}',operation_id):raise ProjectError('OPERATION_ID_INVALID','Invalid edit operation ID')
  if expected_revision is not None and reg['revision']!=expected_revision:raise ProjectError('REVISION_CONFLICT','Speaker data changed. Refresh and review the target before retrying.')
  if expected_script_revision is not None and script.get('revision',0)!=expected_script_revision:raise ProjectError('REVISION_CONFLICT','Script changed. Refresh before editing speakers.')
  batch=WriteBatch(d);before_reg=copy.deepcopy({k:v for k,v in reg.items() if k not in ('undo','redo','recent_operations')})
  before_ids={l['line_id']:resolve(l,byid.get(l['line_id'],{}),reg)[0] for l in lines}
  before_fields={lid:{k:sl[k] for k in _FIELDS if k in sl} for lid,sl in byid.items()};segment_snapshot=None;script_changed=False;created=None
  source_byid={l['line_id']:l for l in lines}
  def require_speaker(sid):
   if sid is not None and sid not in reg['speakers']:raise ProjectError('SPEAKER_UNKNOWN',f'No speaker {sid}')
  def assign(ids,sid):
   nonlocal script_changed
   require_speaker(sid)
   if not ids:raise ProjectError('SEGMENT_SELECTION_REQUIRED','Select at least one dialogue segment')
   if any(lid not in source_byid for lid in ids):raise ProjectError('LINE_UNKNOWN','A selected segment no longer exists')
   for lid in ids:
    raw=source_byid[lid];sl=byid.get(lid)
    if sl is None:
     sl={'line_id':lid,'scene_id':raw.get('scene_id','scene_001'),'source_text':raw.get('source_text',''),'target_text':'','revision':0,'status':'pending'};script['lines'].append(sl);byid[lid]=sl
    sl.update(speaker_ref=sid,speaker_override=sid,speaker_origin='manual');script_changed=True
  if action in ('create','create_assign'):
   if action=='create_assign' and not payload.get('line_ids'):raise ProjectError('SEGMENT_SELECTION_REQUIRED','Select a dialogue or move the playhead into one')
   project=load_project(slug)
   reserved = set(reg['speakers']) | set(reg['aliases'])
   if not human:
    reserved.update(project.get('speaker_voices', {}))
   numeric=[int(m[1]) for sid in reserved if (m:=re.search(r'(\d+)$',sid))]
   number=max(int(reg.get('next_speaker_number',1)),max(numeric,default=0)+1)
   sid=f'S{number:02d}';reg['next_speaker_number']=number+1;created=sid
   name=str(payload.get('name','')).strip()[:80]
   if human and action=='create' and payload.get('next_display_name') is True:
    labels=set()
    for key,card in reg['speakers'].items():
     fallback=re.fullmatch(r'S0*(\d+)',key)
     labels.add((card.get('name') or (f'S{int(fallback[1])}' if fallback else key)).casefold())
    display=1
    while f's{display}' in labels:display+=1
    name=f'S{display}'
   reg['speakers'][sid]={'id':sid,'name':name,'color':color(sid)}
   if action=='create_assign':assign(payload['line_ids'],sid)
  elif action=='use_detected' and human:
   detected = _load(slug, 'ai')[5]['speakers']
   for row in lines:
    raw = row.get('speaker_ref')
    lid = row['line_id']
    if raw in detected and lid not in byid:
     reg['speakers'].setdefault(raw, copy.deepcopy(detected[raw]))
     assign([lid], raw)
  elif action=='delete' and human:
   sid=payload.get('speaker_id');require_speaker(sid)
   if not sid or any(value==sid for value in before_ids.values()):
    raise ProjectError('SPEAKER_IN_USE','Reassign or unassign this speaker’s dialogue before deleting.')
   if sid in (load_project(slug).get('voice_assignments') or {}):
    raise ProjectError('SPEAKER_IN_USE','Unassign this speaker’s voice before deleting.')
   del reg['speakers'][sid]
  elif action=='rename':
   sid=payload.get('speaker_id');require_speaker(sid);reg['speakers'][sid]['name']=str(payload.get('name','')).strip()[:80]
  elif action=='assign':assign(payload.get('line_ids') or [],payload.get('speaker_id'))
  elif action=='scene_map':
   sid=payload.get('speaker_id');require_speaker(sid);scene=payload.get('scene_id');raw=payload.get('raw_speaker_ref')
   if not any(l.get('scene_id','scene_001')==scene and l.get('speaker_ref')==raw for l in lines):raise ProjectError('RAW_SPEAKER_UNKNOWN','This scene/raw speaker combination does not exist')
   reg['scene_mappings'].setdefault(scene,{})[raw]=sid
  elif action=='merge':
   source=payload.get('source_id');target=payload.get('speaker_id');require_speaker(source);require_speaker(target)
   if not source or not target or source==target:raise ProjectError('MERGE_INVALID','Choose two different speakers')
   affected=[lid for lid,sid in before_ids.items() if sid==source]
   if payload.get('expected_affected_count') is not None and len(affected)!=payload['expected_affected_count']:raise ProjectError('REVISION_CONFLICT','Merge scope changed. Review the line count again.')
   if affected:assign(affected,target)
   for mapping in reg['scene_mappings'].values():
    for raw,sid in mapping.items():
     if sid==source:mapping[raw]=target
   reg['aliases'][source]=target;reg['speakers'].pop(source)
  elif action=='overlap':
   for lid in payload.get('line_ids') or []:
    if lid not in before_ids:raise ProjectError('LINE_UNKNOWN',str(lid))
    if payload.get('review',True):reg['overlap_reviews'][lid]=True
    else:reg['overlap_reviews'].pop(lid,None)
  elif action=='portrait':
   sid=payload.get('speaker_id');require_speaker(sid)
   if payload.get('remove'):reg['speakers'][sid].pop('portrait',None)
   else:
    proj=load_project(slug);t=float(payload.get('time_s',-1));duration=(proj.get('source') or {}).get('duration_s')
    if t<0 or (duration and t>=duration):raise ProjectError('PORTRAIT_TIME_INVALID','Choose a timestamp inside the source video')
    folder=d/'work/speakers/portraits';folder.mkdir(parents=True,exist_ok=True);name=uuid.uuid4().hex+'.jpg';dest=folder/name
    p=subprocess.run([ffmpeg_bin(),'-v','error','-ss',f'{t:.6f}','-i',proj['source']['video_path'],'-frames:v','1','-vf','scale=320:320:force_original_aspect_ratio=decrease','-q:v','4',str(dest)],capture_output=True,timeout=60)
    if p.returncode or not dest.is_file():raise ProjectError('PORTRAIT_CAPTURE_FAILED','Could not read this source frame')
    reg['speakers'][sid].update(portrait=name,portrait_time_s=t)
  elif action=='validate':
   report=_validate_loaded(d,docs,lines,script,byid,reg)
   if report['ok']:
    reg['validated_revision'] = reg['revision'] + 1
    if _workflow(d) == 'multi':
     batch.write(d/'work/speakers/workflow-approval.json', {'mode': mode})
    if human:
     before = enriched(slug, review=True)
     assignments = reg.get('assignments', {})
     reg['published'] = {
      'revision': reg['validated_revision'],
      'assignments': copy.deepcopy(assignments),
      'speakers': copy.deepcopy(reg['speakers']),
      'aliases': copy.deepcopy(reg['aliases']),
      'overlap_reviews': copy.deepcopy(reg['overlap_reviews']),
     }
     # Human S01 and AI S01 are distinct identities, even when the labels match.
     def identity(mapping, speaker):
      return f'human:{speaker}' if mapping == 'human' else speaker

     _flag_takes(
      d,
      {line['line_id']: identity(line['speaker_mapping'], line['speaker_ref']) for line in before},
      {lid: identity('human', sid) for lid, sid in before_ids.items()},
      batch.write,
     )
   else:reg.pop('validated_revision',None)
   reg['last_validation']=report
  elif action in ('undo','redo'):
   source_stack=reg[action]
   if not source_stack:raise ProjectError('UNDO_EMPTY' if action=='undo' else 'REDO_EMPTY',f'No speaker edit to {action}')
   entry=source_stack.pop();other='redo' if action=='undo' else 'undo'
   patch=entry.get('registry_patch')
   if patch is None:patch=_registry_delta(entry['registry'],before_reg)
   inverse={'action':entry['action'],'registry_patch':_inverse_patch(reg,patch),'line_fields':{lid:{k:byid.get(lid,{}).get(k) for k in _FIELDS if k in byid.get(lid,{})} for lid in entry.get('line_fields',{})},'take_flags':{}}
   if entry.get('created_speaker_id'):inverse['created_speaker_id']=entry['created_speaker_id']
   for table,changes in patch.items():
    for key,value in changes.items():
     if value['present']:reg[table][key]=copy.deepcopy(value['value'])
     else:reg[table].pop(key,None)
   for lid,fields in entry.get('line_fields',{}).items():
    if lid not in byid:
     if not human or lid not in source_byid or not fields:
      continue
     byid[lid] = {'line_id': lid}
    for field in _FIELDS:byid[lid].pop(field,None)
    byid[lid].update(fields);script_changed=True
   if entry.get('segments'):
    inverse['segments']={p.name:copy.deepcopy(doc) for p,doc in docs};inverse['script_lines']=copy.deepcopy(script['lines'])
    for filename,data in entry['segments'].items():batch.write(_review_root(d)/filename,data)
    script['lines']=copy.deepcopy(entry['script_lines']);script_changed=True
   after_history={l['line_id']:resolve(l,byid.get(l['line_id'],{}),reg)[0] for l in lines}
   if ai_is_effective:
    inverse['take_flags'] = _flag_takes(d, before_ids, after_history, batch.write)
   flags_to_restore = entry.get('take_flags', {}) if ai_is_effective else {}
   for lid,flags in flags_to_restore.items():
    path=d/'takes'/f'{lid}.json';take=read_json(path,default={})
    if not take:continue
    inverse['take_flags'][lid]={k:take[k] for k in ('speaker_review_required','speaker_identity_before','speaker_identity_after','wav_sha256') if k in take}
    if take.get('wav_sha256')==flags.get('wav_sha256'):
     for key in ('speaker_review_required','speaker_identity_before','speaker_identity_after'):take.pop(key,None)
     take.update({k:v for k,v in flags.items() if k!='wav_sha256'});batch.write(path,take)
   reg[other]=(reg[other]+[inverse])[-200:]
   if action=='redo':created=entry.get('created_speaker_id')
   reg.pop('validated_revision',None)
  elif action in ('split','redistribute'):
   segment_snapshot={p.name:copy.deepcopy(doc) for p,doc in docs}
   split_edit(d,docs,lines,script,reg,action,payload,batch.write);script_changed=True
  else:raise ProjectError('SPEAKER_ACTION_UNKNOWN',str(action))
  if action not in ('undo','redo','validate'):
   after={l['line_id']:resolve(l,byid.get(l['line_id'],{}),reg)[0] for l in lines}
   take_flags = _flag_takes(d, before_ids, after, batch.write) if ai_is_effective else {}
   changed_fields={lid:fields for lid,fields in before_fields.items() if fields!={k:byid[lid][k] for k in _FIELDS if k in byid[lid]}}
   for lid in set(byid)-set(before_fields):changed_fields[lid]={}
   entry={'action':action,'registry_patch':_registry_delta(before_reg,reg),'line_fields':changed_fields,'take_flags':take_flags}
   if created:entry['created_speaker_id']=created
   if segment_snapshot:entry.update(segments=segment_snapshot,script_lines=copy.deepcopy(_script(d).get('lines',[])))
   reg['undo']=(reg['undo']+[entry])[-200:];reg['redo']=[]
   # Rename/portrait/empty-create never change a production assignment, so a
   # validated mapping stays validated (the semantic workflow signature ignores them).
   if action in ('rename','portrait','create') and reg.get('validated_revision') is not None:
    reg['validated_revision']=reg['revision']+1
   else:
    reg.pop('validated_revision',None)
  if human:
   reg['assignments'] = {
    lid: line['speaker_override'] for lid, line in byid.items()
    if 'speaker_override' in line
   }
  elif script_changed:
   _save_script(d,script,batch.write)
  reg['revision']+=1;reg['updated_at']=iso_now()
  if operation_id:
   reg['recent_operations'][operation_id]={'revision':reg['revision'],'script_revision':script.get('revision',0),'created_speaker_id':created,'action':action,'payload_sha256':hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()}
   reg['recent_operations']=dict(list(reg['recent_operations'].items())[-100:])
  batch.write(_human_path(d) if human else _path(d),reg)
  batch.commit(operation_id,reg['revision'])
  result=state(slug, mode)
  changed_ids=set(lid for lid in before_ids if before_ids[lid]!=resolve(source_byid[lid],byid.get(lid,{}),reg)[0])
  changed_ids.update(lid for lid,fields in before_fields.items() if fields!={k:byid.get(lid,{}).get(k) for k in _FIELDS if k in byid.get(lid,{})})
  current_script = {} if human else {l['line_id']:l for l in _script(d)['lines']}
  changes = [
   {**source_byid[lid], **result['line_speakers'][lid]}
   for lid in changed_ids if lid in result['line_speakers']
  ]
  take_review={}
  for lid in changed_ids if not human else ():
   take=read_json(d/'takes'/f'{lid}.json',default={})
   if take:take_review[lid]={k:take[k] for k in ('speaker_review_required','speaker_identity_before','speaker_identity_after') if k in take}
  return {**result,'created_speaker_id':created,'operation_id':operation_id,'operation_revision':reg['revision'],'operation_script_revision':script.get('revision',0),'changes':changes,'script_fields':{lid:{k:current_script.get(lid,{}).get(k) for k in _FIELDS if k in current_script.get(lid,{})} for lid in changed_ids},'take_review':take_review,'reload_segments':action in ('split','redistribute') or bool(action in ('undo','redo') and entry.get('segments'))}

def split_edit(d,docs,lines,script,reg,action,payload,write=atomic_write_json):
    if action=='split':
        lid=payload.get('line_id');parent=next((l for l in lines if l['line_id']==lid),None)
        if not parent:raise ProjectError('LINE_UNKNOWN',str(lid))
        sl=next((l for l in script['lines'] if l['line_id']==lid),{})
        if (d/'takes'/f'{lid}.json').is_file() or sl.get('target_text','').strip():
            raise ProjectError('SPLIT_REQUIRES_UNGENERATED','This line already has a translation or generated take. Split an ungenerated source line; existing production artifacts are preserved.')
        if parent.get('parent_line_id'):raise ProjectError('SPLIT_NESTED','Resolve or undo the existing split before creating another cut.')
        at=float(payload.get('time_s',-1))
        if not parent['start']+.05<at<parent['end']-.05:raise ProjectError('SPLIT_TIME_INVALID','Place the playhead inside the segment, at least 50 ms from either edge.')
        maximum=max((int(l['line_id'][1:]) for l in lines if re.fullmatch(r'L\d{6}',l['line_id'])),default=0)
        children=[]
        for i,(start,end) in enumerate(((parent['start'],at),(at,parent['end']))):
            child={**parent,'line_id':f'L{maximum+i+1:06d}','start':start,'end':end,'duration':round(end-start,6),'source_text':'','parent_line_id':lid,'text_redistribution_required':True,'split_provenance':{'parent_line_id':lid,'original_start':parent['start'],'original_end':parent['end'],'original_source_text':parent.get('source_text','')}}
            children.append(child)
        reg['split_parents'][lid]={'segment':copy.deepcopy(parent),'script_line':copy.deepcopy(sl),'children':[c['line_id'] for c in children]}
        for path,doc in docs:
            if not any(l['line_id']==lid for l in doc['lines']):continue
            original=json.dumps(doc,sort_keys=True,ensure_ascii=False).encode('utf-8');backup=d/'work/speakers/original_segments'/f'{hashlib.sha256(original).hexdigest()[:16]}-{path.name}'
            if not backup.exists():write(backup,doc)
            doc['lines']=[c for l in doc['lines'] for c in (children if l['line_id']==lid else [l])];write(path,doc)
        script['lines']=[l for l in script['lines'] if l['line_id']!=lid]
        for child in children:
            script['lines'].append({**sl,'line_id':child['line_id'],'scene_id':child.get('scene_id','scene_001'),'source_text':'','target_text':'','status':'needs_text_redistribution','revision':0})
        script['lines'].sort(key=lambda l:next((x['start'] for x in [*lines,*children] if x['line_id']==l['line_id']),0))
    else:
        parent=reg['split_parents'].get(payload.get('parent_line_id'))
        if not parent:raise ProjectError('SPLIT_UNKNOWN','Choose a split child segment')
        texts=payload.get('texts') or {};expected=set(parent['children'])
        if set(texts)!=expected or any(not isinstance(t,str) or not t.strip() for t in texts.values()):raise ProjectError('SPLIT_TEXT_REQUIRED','Provide the source dialogue text for both children.')
        for path,doc in docs:
            for line in doc['lines']:
                if line['line_id'] in texts:line.update(source_text=texts[line['line_id']].strip(),text_redistribution_required=False)
            write(path,doc)
        for line in script['lines']:
            if line['line_id'] in texts:line.update(source_text=texts[line['line_id']].strip(),status='pending')
