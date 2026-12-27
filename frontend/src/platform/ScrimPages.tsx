import { useState,type FormEvent } from 'react';
import { api,useData,dateLabel,canSchedule,type Account,type Team,type Scrim } from './api';
import { Hero,Empty,Field,TeamSelect,Tabs,Message,FormActions,DataRows,Status,useAction,formData,str,localDate,isoDate } from './components';
import s from './platform.module.css';
import { ConfirmAction,type Confirmation } from './TeamPages';
import { DisputePanel } from './DisputePanel';

function ScrimDetail({scrim,user,mine,onUpdate}:{scrim:Scrim;user:Account;mine:Team[];onUpdate:()=>void}) {
  const a=useAction();const [showCounter,setShowCounter]=useState(false),[showScore,setShowScore]=useState(false),[confirm,setConfirm]=useState<Confirmation|null>(null),[openingDispute,setOpeningDispute]=useState(false);
  const allowed=mine.filter(t=>canSchedule(t,user.id)&&(t.id===scrim.team_a.id||t.id===scrim.team_b.id));
  const acting=allowed.length===1?allowed[0]:undefined;
  const scoreTeam=mine.find(t=>t.captain_id===user.id&&(t.id===scrim.team_a.id||t.id===scrim.team_b.id));
  const myId=acting?.id;
  const path='/scrims/'+scrim.id;
  const replied=myId!==scrim.proposed_by;
  const pending=scrim.status==='pending';
  const reportable=Boolean(scoreTeam)&&['confirmed','reported'].includes(scrim.status)&&Date.now()/1000>=scrim.starts_at&&!scrim.reports.some(r=>r.team_id===scoreTeam?.id);
  async function send(subpath:string,body:Record<string,unknown>,message:string,actorId=myId){
    if(!actorId)return;const ok=await a.run(()=>api(path+subpath,{method:'POST',csrf:user.csrf,body:{team_id:actorId,expected_version:scrim.version,...body}}),message);
    if(ok){setShowCounter(false);setShowScore(false)}onUpdate()}
  async function counter(e:FormEvent<HTMLFormElement>){const f=formData(e);try{await send('/counter',{starts_at:isoDate(str(f,'starts_at')),duration_minutes:Number(f.get('duration_minutes'))},'Предложение отправлено')}catch{}}
  async function report(e:FormEvent<HTMLFormElement>){const f=formData(e);await send('/reports',{wins_for:Number(f.get('wins_for')),wins_against:Number(f.get('wins_against')),note:str(f,'note')},'Счёт отправлен',scoreTeam?.id)}
  async function openCase(e:FormEvent<HTMLFormElement>){const f=formData(e);if(!scoreTeam)return;const ok=await a.run(()=>api(path+'/dispute/open',{method:'POST',csrf:user.csrf,body:{team_id:scoreTeam.id,expected_version:scrim.version,note:str(f,'note'),url:str(f,'url')}}),'Спор открыт');if(ok)setOpeningDispute(false);onUpdate()}
  const canOpen=Boolean(scoreTeam)&&['confirmed','reported'].includes(scrim.status)&&Date.now()/1000>=scrim.starts_at+scrim.duration_minutes*60;
  return <section className={s.panel+' '+s.section}>
    <div className={s.formTitle}><h2>{scrim.team_a.name} · {scrim.team_b.name}</h2><Status value={scrim.status}/></div><Message error={a.error} success={a.success}/>
    <dl className={s.meta}><div><dt>Дата и время</dt><dd>{dateLabel(scrim.starts_at)}</dd></div><div><dt>Серия</dt><dd>BO{scrim.best_of}</dd></div><div><dt>Длительность</dt><dd>{scrim.duration_minutes} мин</dd></div></dl>
    {scrim.reschedule&&<div className={s.success}><strong>Перенос на согласовании</strong><p>Предложено: {dateLabel(scrim.reschedule.starts_at)} · {scrim.reschedule.duration_minutes} мин. Прежняя бронь остаётся в силе до согласия.</p></div>}
    {scrim.score_a!=null&&<h2>{scrim.score_a} : {scrim.score_b}</h2>}{scrim.resolution&&<div className={s.success}>Решение оператора: {scrim.resolution.reason}</div>}
    {scrim.proposals.length>1&&<details><summary>История предложений ({scrim.proposals.length})</summary>{scrim.proposals.map(p=><p className={s.note} key={p.version}>{p.team_id===scrim.team_a.id?scrim.team_a.name:scrim.team_b.name}: {dateLabel(p.starts_at)}, {p.duration_minutes} мин.</p>)}</details>}
    {scrim.reports.length>0&&<div className={s.section}><h2>Отчёты капитанов</h2>{scrim.reports.map(r=><p key={r.team_id} className={s.note}>{r.team_id===scrim.team_a.id?scrim.team_a.name:scrim.team_b.name}: {r.wins_a} : {r.wins_b}{r.note?' · '+r.note:''}</p>)}</div>}
    {scrim.status==='disputed'&&<p className={s.error}>Встреча на рассмотрении. Итог не засчитан; требуется ручное решение.</p>}
    {scoreTeam&&(scrim.status==='disputed'||scrim.resolution)&&<DisputePanel id={scrim.id} user={user} teamId={scoreTeam.id}/>}
    {canOpen&&<><button className={s.secondary} onClick={()=>setOpeningDispute(v=>!v)}>{openingDispute?'Закрыть':'Открыть спор'}</button>{openingDispute&&<form className={s.fields+' '+s.section} onSubmit={openCase}><Field label="Причина спора"><textarea name="note" required maxLength={2000}/></Field><Field label="Ссылка на материал"><input name="url" type="url" maxLength={500}/></Field><FormActions busy={a.busy} submit="Передать спор оператору" onCancel={()=>setOpeningDispute(false)}/></form>}</>}
    {acting&&<div className={s.actions}>
      {pending&&replied&&<><button className={s.btn} disabled={a.busy} onClick={()=>send('/reply',{action:'accept'},'Встреча подтверждена')}>Подтвердить</button><button className={s.secondary} onClick={()=>setShowCounter(v=>!v)}>Другое время</button><button className={s.danger} disabled={a.busy} onClick={()=>setConfirm({title:'Отклонить предложение?',description:'Встреча не будет добавлена в подтверждённое расписание.',submit:'Отклонить скрим',run:()=>send('/reply',{action:'decline'},'Предложение отклонено')})}>Отклонить</button></>}
      {scrim.status==='confirmed'&&Date.now()/1000<scrim.starts_at&&(!scrim.reschedule||scrim.reschedule.team_id!==myId)&&<button className={s.secondary} onClick={()=>setShowCounter(v=>!v)}>Предложить перенос</button>}
      {scrim.status==='confirmed'&&scrim.reschedule&&scrim.reschedule.team_id!==myId&&<><button className={s.btn} disabled={a.busy} onClick={()=>send('/reply',{action:'accept'},'Перенос подтверждён')}>Принять перенос</button><button className={s.secondary} disabled={a.busy} onClick={()=>setConfirm({title:'Отклонить перенос?',description:'Прежнее согласованное время останется в расписании.',submit:'Отклонить перенос',run:()=>send('/reply',{action:'decline'},'Прежнее время сохранено')})}>Отклонить перенос</button></>}
      {(pending&&!replied||scrim.status==='confirmed')&&<button className={s.danger} disabled={a.busy} onClick={()=>setConfirm({title:'Отменить встречу?',description:'Соперник получит уведомление, встреча будет снята с расписания.',submit:'Отменить скрим',run:()=>send('/reply',{action:'cancel'},'Встреча отменена')})}>Отменить</button>}
    </div>}
    {reportable&&<button className={s.btn} onClick={()=>setShowScore(v=>!v)}>Указать счёт</button>}
    {acting&&scrim.status==='confirmed'&&!reportable&&Date.now()/1000<scrim.starts_at&&<p className={s.note}>Счёт можно отправить после начала встречи.</p>}
    {showCounter&&<form className={s.fields+' '+s.section} onSubmit={counter}><div className={s.formGrid}><Field label="Новое время (местное)"><input name="starts_at" type="datetime-local" defaultValue={localDate()} required/></Field><Field label="Минут"><input name="duration_minutes" type="number" min={30} max={480} defaultValue={scrim.duration_minutes} required/></Field></div><FormActions busy={a.busy} submit="Предложить время"/></form>}
    {showScore&&<form className={s.fields+' '+s.section} onSubmit={report}><div className={s.formGrid}><Field label="Побед нашей команды"><input name="wins_for" type="number" min={0} max={Math.floor(scrim.best_of/2)+1} required/></Field><Field label="Побед соперника"><input name="wins_against" type="number" min={0} max={Math.floor(scrim.best_of/2)+1} required/></Field><div className={s.wide}><Field label="Комментарий"><textarea name="note" maxLength={1000}/></Field></div></div><FormActions busy={a.busy} submit="Отправить счёт"/></form>}
    <ConfirmAction value={confirm} busy={a.busy} close={()=>setConfirm(null)}/>
  </section>;
}
export function ScrimsPage({user}:{user:Account}) {
  const data=useData<Scrim[]>('/scrims',[],10000),mine=useData<Team[]>('/teams/me',[]),all=useData<Team[]>('/teams',[]);const a=useAction();
  const [creating,setCreating]=useState(false),[teamId,setTeamId]=useState(''),[selected,setSelected]=useState(()=>{const id=sessionStorage.getItem('scrimops-selected-scrim')||'';sessionStorage.removeItem('scrimops-selected-scrim');return id}),[filter,setFilter]=useState<'all'|'active'|'history'>('all');
  const captains=mine.data.filter(t=>canSchedule(t,user.id)), team=captains.find(t=>t.id===teamId);
  const opponents=all.data.filter(t=>team&&t.platform===team.platform&&t.id!==team.id&&!canSchedule(t,user.id));
  async function propose(e:FormEvent<HTMLFormElement>){const f=formData(e);const ok=await a.run(()=>api('/scrims',{method:'POST',csrf:user.csrf,body:{team_id:teamId,opponent_id:str(f,'opponent_id'),starts_at:isoDate(str(f,'starts_at')),duration_minutes:Number(f.get('duration_minutes')),best_of:Number(f.get('best_of'))}}),'Предложение отправлено');if(ok){setCreating(false);data.refresh()}}
  const filtered=data.data.filter(x=>filter==='all'||(filter==='active'?['pending','confirmed','reported'].includes(x.status):!['pending','confirmed','reported'].includes(x.status)));
  const sItem=data.data.find(x=>x.id===selected);
  return <><Hero crumb="Скримы" title="Мои скримы" description="Согласовывай тренировки и подтверждай результаты с соперником." action={captains.length>0?<button className={s.btn} onClick={()=>setCreating(v=>!v)}>Предложить скрим</button>:<a className={s.btn} href="#my-teams">Мои команды</a>}/>
    <Tabs active="scrims" items={[{id:'scrim-search',title:'Поиск скрима'},{id:'scrims',title:'Мои скримы'},{id:'practice-queue',title:'Очередь'},{id:'calendar',title:'Календарь'}]}/>
    <div className={s.filterTabs}>{([['all','Все'],['active','Предстоящие'],['history','История']] as const).map(([id,name])=><button key={id} onClick={()=>setFilter(id)} className={filter===id?s.btn:s.secondary}>{name}</button>)}</div><Message error={data.error||mine.error||a.error} success={a.success}/>
    {creating&&<form className={s.panel+' '+s.formPanel+' '+s.fields} onSubmit={propose}><h2>Предложение тренировки</h2>
      <div className={s.formGrid}><Field label="Моя команда"><TeamSelect teams={captains} value={teamId} onChange={setTeamId}/></Field><Field label="Соперник"><TeamSelect key={teamId} teams={opponents} name="opponent_id" placeholder={opponents.length?'Выбери соперника':'Нет команд на этом сервере'}/></Field>
        <Field label="Дата и время" note="В твоём часовом поясе"><input type="datetime-local" name="starts_at" defaultValue={localDate()} required/></Field><Field label="Длительность, мин"><input type="number" name="duration_minutes" defaultValue={90} min={30} max={480} required/></Field>
        <Field label="Формат"><select name="best_of" defaultValue="3"><option>1</option><option>3</option><option>5</option></select></Field></div>
      <FormActions busy={a.busy||!team||opponents.length===0} submit="Отправить предложение" onCancel={()=>setCreating(false)}/>
    </form>}
    {data.loading?<Empty>Загрузка встреч…</Empty>:<DataRows nameColumn="Встреча" columns={['Дата','Серия','Статус','Счёт']} empty="Нет скримов. Создай команду и предложи сопернику тренировку." rows={filtered.map(x=>({id:x.id,name:x.team_a.name+' · '+x.team_b.name,values:[dateLabel(x.starts_at),'BO'+x.best_of,<Status value={x.status}/>,x.score_a==null?'—':x.score_a+' : '+x.score_b],action:<button className={s.secondary} onClick={()=>setSelected(x.id)}>Открыть</button>}))}/>}
    {sItem&&<ScrimDetail key={sItem.id} scrim={sItem} user={user} mine={mine.data} onUpdate={data.refresh}/>}
  </>;
}
