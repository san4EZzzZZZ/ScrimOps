import { useState,type FormEvent } from 'react';
import { api,useData,dateLabel,type Account,type Tournament,type Team } from './api';
import { Hero,Empty,Field,TeamSelect,ServerSelect,Message,FormActions,DataRows,Status,useAction,formData,str,isoDate,localDate } from './components';
import s from './platform.module.css';

type Match=Tournament["matches"][number];
type ReportDetail={state:string;reports:{team_id:string;wins_a:number;wins_b:number;note:string}[];decision_note:string};
function TournamentMatchCard({t,m,user,mine,onUpdate}:{t:Tournament;m:Match;user:Account|null;mine:Team[];onUpdate:()=>void}) {
  const a=useAction(),[showReports,setShowReports]=useState(false);
  const organizer=t.organizer_id===user?.id;
  const acting=mine.filter(x=>x.captain_id===user?.id&&(x.id===m.team_a?.id||x.id===m.team_b?.id));
  const unused=acting.filter(x=>!m.reported_team_ids.includes(x.id));
  const ready=t.status==='active'&&!m.winner_id&&m.team_a&&m.team_b;
  const reports=useData<ReportDetail|null>(showReports?'/tournaments/'+t.id+'/matches/'+m.id+'/reports':null,null);
  async function submit(e:FormEvent<HTMLFormElement>){
    const f=formData(e);if(!user)return;
    if(await a.run(()=>api('/tournaments/'+t.id+'/matches/'+m.id+'/reports',{method:'POST',csrf:user.csrf,body:{team_id:str(f,'team_id'),wins_for:Number(f.get('for')),wins_against:Number(f.get('against')),note:str(f,'note')}}),'Отчёт отправлен')){onUpdate();reports.refresh();}
  }
  async function score(e:FormEvent<HTMLFormElement>){
    const f=formData(e);if(!user)return;
    if(await a.run(()=>api('/tournaments/'+t.id+'/matches/'+m.id+'/score',{method:'POST',csrf:user.csrf,body:{score_a:Number(f.get('a')),score_b:Number(f.get('b')),reason:str(f,'reason')}}),'Счёт утверждён')){onUpdate();reports.refresh();}
  }
  return <article className={s.match}>
    <div className={s.matchLine+(m.winner_id&&m.winner_id===m.team_a?.id?' '+s.winner:'')}><span>{m.team_a?.name||'Ожидание'}</span><b>{m.score_a??'—'}</b></div>
    <div className={s.matchLine+(m.winner_id&&m.winner_id===m.team_b?.id?' '+s.winner:'')}><span>{m.team_b?.name||'Ожидание'}</span><b>{m.score_b??'—'}</b></div>
    {m.team_a&&m.team_b&&<div style={{marginTop:8}}><Status value={m.report_state}/></div>}
    <Message error={a.error} success={a.success}/>
    {ready&&unused.length>0&&<details style={{marginTop:12}}><summary>Отчёт капитана</summary><form className={s.fields} onSubmit={submit}>
      <Field label="Моя команда"><TeamSelect teams={unused}/></Field>
      <div className={s.formGrid}><Field label="Наши победы"><input name="for" type="number" min={0} max={Math.floor(t.best_of/2)+1} required/></Field><Field label="Победы соперника"><input name="against" type="number" min={0} max={Math.floor(t.best_of/2)+1} required/></Field></div>
      <Field label="Комментарий"><textarea name="note" maxLength={1000}/></Field><FormActions busy={a.busy} submit="Передать отчёт"/>
    </form></details>}
    {user&&(organizer||acting.length>0)&&m.reported_team_ids.length>0&&<button type="button" className={s.link} onClick={()=>setShowReports(v=>!v)}>{showReports?'Скрыть отчёты':'Проверить отчёты'}</button>}
    {showReports&&<><Message error={reports.error}/>{reports.loading?<p className={s.note}>Загрузка…</p>:reports.data?.reports.map(r=><p key={r.team_id} className={s.note}>{[m.team_a,m.team_b].find(x=>x?.id===r.team_id)?.name}: {r.wins_a} : {r.wins_b}{r.note?' · '+r.note:''}</p>)}</>}
    {ready&&organizer&&<form className={s.fields} onSubmit={score} style={{marginTop:12}}>
      <div className={s.scoreForm}><input type="number" name="a" aria-label={m.team_a!.name+' побед'} min={0} max={Math.floor(t.best_of/2)+1} required/><span>:</span><input type="number" name="b" aria-label={m.team_b!.name+' побед'} min={0} max={Math.floor(t.best_of/2)+1} required/></div>
      <Field label="Причина ручного решения" note={m.report_state==='disputed'?'Счёт оспаривается. Обоснуйте решение.':'При расхождении или отсутствии отчётов причина обязательна.'}><input name="reason" maxLength={1000} placeholder="Комментарий организатора"/></Field>
      <button className={s.secondary} disabled={a.busy}>Утвердить</button>
    </form>}
  </article>;
}

function Bracket({t,user,mine,onUpdate}:{t:Tournament;user:Account|null;mine:Team[];onUpdate:()=>void}) {
  const a=useAction();const isOrganizer=t.organizer_id===user?.id;
  const eligible=mine.filter(x=>x.captain_id===user?.id&&x.platform===t.platform&&!t.entries.some(e=>e.id===x.id&&['pending','admitted'].includes(e.status))&&(t.demo_mode||x.roster.length===5));
  const rounds=[...new Set(t.matches.map(m=>m.round))];
  async function enter(e:FormEvent<HTMLFormElement>){const f=formData(e);if(!user)return;if(await a.run(()=>api('/tournaments/'+t.id+'/entries',{method:'POST',csrf:user.csrf,body:{team_id:str(f,'team_id')}}),'Заявка отправлена'))onUpdate()}
  async function decide(teamId:string,approve:boolean){if(!user)return;if(await a.run(()=>api('/tournaments/'+t.id+'/entries/'+teamId+'/decision',{method:'POST',csrf:user.csrf,body:{approve}}),approve?'Команда допущена':'Заявка отклонена'))onUpdate()}
  async function withdraw(teamId:string){if(!user||!window.confirm('Отозвать заявку команды?'))return;if(await a.run(()=>api('/tournaments/'+t.id+'/entries/'+teamId+'/withdraw',{method:'POST',csrf:user.csrf}),'Заявка отозвана'))onUpdate()}
  async function start(){if(!user)return;if(await a.run(()=>api('/tournaments/'+t.id+'/start',{method:'POST',csrf:user.csrf}),'Сетка сформирована'))onUpdate()}
  return <section className={s.panel+' '+s.section}>
    <div className={s.formTitle}><h2>{t.name}</h2><Status value={t.status}/></div><p className={s.note}>{t.description||'Учебный турнир ScrimOps.'}</p>
    <dl className={s.meta}><div><dt>Дата старта</dt><dd>{dateLabel(t.starts_at)}</dd></div><div><dt>Команды</dt><dd>{t.admitted_count} / {t.capacity}</dd></div><div><dt>Формат</dt><dd>BO{t.best_of}, выбывание</dd></div></dl>
    <Message error={a.error} success={a.success}/>
    {t.demo_mode&&<p className={s.note}>Учебный режим: неполные составы допустимы. В обычном режиме требуются пять игроков на всех позициях, без пересечений состава.</p>}
    {t.status==='registration'&&<div className={s.section}><h2>Заявки и допуск</h2>
      <DataRows nameColumn="Команда" columns={['Состав','Статус']} empty="Пока нет заявок." rows={t.entries.map(e=>({id:e.id,name:e.name,values:[e.roster_count+' / 5',<Status value={e.status}/>],action:
        isOrganizer&&['pending','admitted'].includes(e.status)?<div className={s.actions}>
          {e.status==='pending'&&<button className={s.btn} disabled={a.busy||t.admitted_count>=t.capacity} onClick={()=>decide(e.id,true)}>Допустить</button>}
          <button className={s.secondary} disabled={a.busy} onClick={()=>decide(e.id,false)}>Отклонить</button></div>:
        mine.some(m=>m.id===e.id&&m.captain_id===user?.id)&&['pending','admitted'].includes(e.status)?<button className={s.secondary} disabled={a.busy} onClick={()=>withdraw(e.id)}>Отозвать</button>:undefined}))}/>
    {user&&eligible.length>0&&<form className={s.fields+' '+s.section} onSubmit={enter}><Field label="Заявка команды"><TeamSelect teams={eligible}/></Field><FormActions busy={a.busy} submit="Подать заявку"/></form>}
    {user&&!t.demo_mode&&mine.some(x=>x.captain_id===user.id&&x.platform===t.platform&&x.roster.length!==5)&&<p className={s.note}>Чтобы подать заявку в обычном режиме, укомплектуй команду из пяти игроков.</p>}
    {!user&&<a className={s.btn} href="#login">Войти, чтобы участвовать</a>}
    {isOrganizer&&<div className={s.section}><button className={s.btn} disabled={a.busy||t.admitted_count!==t.capacity} onClick={start}>Сформировать сетку</button>{t.admitted_count!==t.capacity&&<p className={s.note}>Сетка доступна после допуска всех команд.</p>}</div>}</div>}
    {rounds.length>0&&<div className={s.section}><h2>Турнирная сетка</h2><p className={s.note}>Организатор вносит подтверждённый вручную счёт. Победитель автоматически переходит в следующую пару.</p>
      <div className={s.bracket}>{rounds.map((round,i)=><section className={s.round} key={round}><h3>{i===rounds.length-1?'Финал':i===rounds.length-2?'Полуфинал':'Раунд '+round}</h3>{t.matches.filter(m=>m.round===round).map(m=><TournamentMatchCard key={m.id} t={t} m={m} user={user} mine={mine} onUpdate={onUpdate}/>)}
      </section>)}</div>
    </div>}
  </section>;
}
export function TournamentsPage({user}:{user:Account|null}) {
  const data=useData<Tournament[]>('/tournaments',[],12000),mine=useData<Team[]>(user?'/teams/me':null,[]);const a=useAction();
  const [creating,setCreating]=useState(false),[selected,setSelected]=useState(''),[platform,setPlatform]=useState(''),[status,setStatus]=useState(''),[myOnly,setMyOnly]=useState(false);
  const sel=data.data.find(t=>t.id===selected);
  const filtered=data.data.filter(t=>(!platform||t.platform===platform)&&(!status||t.status===status)&&(!myOnly||t.organizer_id===user?.id||mine.data.some(x=>t.entries.some(e=>e.id===x.id))));
  async function create(e:FormEvent<HTMLFormElement>){const f=formData(e);if(!user)return;const ok=await a.run(async()=>{const t=await api<Tournament>('/tournaments',{method:'POST',csrf:user.csrf,body:{name:str(f,'name'),platform:str(f,'platform'),description:str(f,'description'),starts_at:isoDate(str(f,'starts_at')),capacity:Number(f.get('capacity')),best_of:Number(f.get('best_of'))}});setSelected(t.id)},'Турнир создан');if(ok){setCreating(false);data.refresh()}}
  return <><Hero crumb="Турниры" title="Турниры" description="League of Legends · турниры на выбывание" action={user?<button className={s.secondary} onClick={()=>setCreating(v=>!v)}>Организация</button>:<a className={s.secondary} href="#login">Организация</a>}/>
    <div className={s.filterTabs}><button className={!myOnly?s.btn:s.secondary} onClick={()=>setMyOnly(false)}>Все турниры</button>{user&&<button className={myOnly?s.btn:s.secondary} onClick={()=>setMyOnly(true)}>Мои турниры</button>}</div>
    <Message error={data.error||a.error} success={a.success}/>
    {creating&&user&&<form className={s.panel+' '+s.formPanel+' '+s.fields} onSubmit={create}><h2>Создание турнира</h2><div className={s.formGrid}><div className={s.wide}><Field label="Название"><input name="name" required minLength={3} maxLength={64} placeholder="Winter Cup"/></Field></div><Field label="Сервер"><ServerSelect/></Field><Field label="Дата старта (местная)"><input name="starts_at" type="datetime-local" defaultValue={localDate(1440)} required/></Field><Field label="Количество команд"><select name="capacity" defaultValue="4"><option>2</option><option>4</option><option>8</option></select></Field><Field label="Серия"><select name="best_of" defaultValue="1"><option>1</option><option>3</option><option>5</option></select></Field><div className={s.wide}><Field label="Описание"><textarea name="description" maxLength={500} placeholder="Учебный турнир. Счёт утверждает организатор."/></Field></div></div><FormActions busy={a.busy} submit="Создать турнир" onCancel={()=>setCreating(false)}/></form>}
    <div className={s.catalog+" "+s.tournamentCatalog}><section className={s.catalogList}>{data.loading?<Empty>Загрузка турниров…</Empty>:<DataRows nameColumn="Турнир" columns={['Старт','Команды','Статус']} empty="Пока нет подходящих турниров." rows={filtered.map(t=>({id:t.id,name:t.name,values:[dateLabel(t.starts_at),t.admitted_count+' / '+t.capacity,<Status value={t.status}/>],action:<button className={s.secondary} onClick={()=>setSelected(t.id)}>Открыть</button>}))}/>}</section>
      <aside className={s.filters}><h2>Фильтры</h2><div className={s.fields}><Field label="Регион игры"><ServerSelect all value={platform} onChange={setPlatform}/></Field><Field label="Статус"><select value={status} onChange={e=>setStatus(e.target.value)}><option value="">Все</option><option value="registration">Идёт набор</option><option value="active">Идут матчи</option><option value="completed">Завершён</option></select></Field><button className={s.secondary} onClick={()=>{setPlatform('');setStatus('')}}>Сбросить</button></div></aside></div>
    {sel&&<Bracket t={sel} user={user} mine={mine.data} onUpdate={data.refresh} key={sel.id}/>}
  </>;
}
