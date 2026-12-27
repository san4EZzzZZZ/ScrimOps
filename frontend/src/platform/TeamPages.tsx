import { useState, type FormEvent } from 'react';
import { api, useData, POSITIONS, TEAM_ROLES, canRecruit, type Account, type Team, type Listing, type Invitation, type Position } from './api';
import { Hero, Tabs, Empty, Field, ServerSelect, PositionSelect, TeamSelect, Message, FormActions, DataRows, Status, useAction, formData, str } from './components';
import s from './platform.module.css';

const catalogTabs=[{id:'players',title:'Игроки'},{id:'teams',title:'Команды'}];
const role=(p:Position)=>POSITIONS[p]||p;
const open=(team:Team)=>team.open_positions.map(role).join(', ')||'Состав полный';

function TeamDetail({team,user,manage=false,onRefresh}:{team:Team;user?:Account|null;manage?:boolean;onRefresh?:()=>void}) {
  const a=useAction();
  const joined=team.roster.some(r=>r.user.id===user?.id);
  const isCaptain=team.captain_id===user?.id;
  async function apply(e:FormEvent<HTMLFormElement>){const f=formData(e);if(!user)return;await a.run(()=>api('/teams/'+team.id+'/applications',{method:'POST',csrf:user.csrf,body:{position:str(f,'position'),note:str(f,'note')}}),'Заявка отправлена')}
  async function remove(id:string){if(!user||!window.confirm('Исключить участника из команды?'))return;if(await a.run(()=>api('/teams/'+team.id+'/members/'+id,{method:'DELETE',csrf:user.csrf}),'Участник исключён'))onRefresh?.()}
  async function assign(id:string,role:string){if(!user)return;if(await a.run(()=>api('/teams/'+team.id+'/members/'+id+'/role',{method:'PATCH',csrf:user.csrf,body:{role}}),'Роль обновлена'))onRefresh?.()}
  async function leave(){if(!user||!window.confirm('Покинуть команду?'))return;if(await a.run(()=>api('/teams/'+team.id+'/leave',{method:'POST',csrf:user.csrf}),'Ты покинул команду'))onRefresh?.()}
  return <section className={s.rowDetails}><h3>{team.name}</h3><p className={s.note}>{team.description||'Описание пока не добавлено.'}</p><Message error={a.error} success={a.success}/>
    <DataRows nameColumn="Игрок" columns={['Позиция','Роль']} rows={team.roster.map(r=>({id:r.user.id,name:r.user.handle,values:[role(r.position),TEAM_ROLES[r.role]||r.role],action:manage&&isCaptain&&r.role!=='captain'?<div className={s.actions}><select className={s.control} aria-label={'Роль '+r.user.handle} value={r.role} disabled={a.busy} onChange={e=>assign(r.user.id,e.target.value)}><option value='member'>Игрок</option><option value='manager'>Менеджер</option><option value='coach'>Тренер</option></select><button className={s.danger} disabled={a.busy} onClick={()=>remove(r.user.id)}>Исключить</button></div>:undefined}))}/>
    <p className={s.note}>Свободные позиции: {open(team)}</p>
    {manage && joined && <a className={s.link} href="#team-training" onClick={()=>sessionStorage.setItem('scrimops-team-training',team.id)}>Тренерская команды →</a>}
    {manage && joined && !isCaptain && <button className={s.danger} disabled={a.busy} onClick={leave}>Покинуть команду</button>}
    {!manage&&!joined&&team.open_positions.length>0&&(user?<form className={s.fields} onSubmit={apply}><Field label="Открытая позиция"><PositionSelect positions={team.open_positions}/></Field><Field label="Сообщение капитану"><textarea name="note" maxLength={500}/></Field><FormActions busy={a.busy} submit="Подать заявку"/></form>:<a className={s.btn} href="#login">Войти, чтобы подать заявку</a>)}
  </section>;
}
export function CatalogPage({kind,user}:{kind:'players'|'teams';user:Account|null}) {
  const [platform,setPlatform]=useState(''),[position,setPosition]=useState(''),[query,setQuery]=useState(''),[selected,setSelected]=useState('');
  const params=new URLSearchParams();if(platform)params.set('platform',platform);if(position)params.set('position',position);
  const playerState=useData<Listing[]>(kind==='players'?'/listings?'+params:null,[]);
  const teamState=useData<Team[]>(kind==='teams'?'/teams?'+params:null,[]);
  const mine=useData<Team[]>(user?'/teams/me':null,[]);const a=useAction();
  const captains=mine.data.filter(t=>canRecruit(t,user?.id));
  const selectedPlayer=playerState.data.find(p=>p.id===selected);const selectedTeam=teamState.data.find(t=>t.id===selected);
  const [inviteTeam,setInviteTeam]=useState('');const chosenTeam=captains.find(t=>t.id===inviteTeam);
  async function invite(e:FormEvent<HTMLFormElement>){const f=formData(e);const team=str(f,'team_id');if(!user||!selectedPlayer)return;
    await a.run(()=>api('/teams/'+team+'/invitations',{method:'POST',csrf:user.csrf,body:{user_id:selectedPlayer.id,position:str(f,'position')}}),'Приглашение отправлено');}
  const data=kind==='players'?playerState:teamState;
  return <>
    <Hero crumb="Каталог" title={kind==='players'?'Найти игрока':'Найти команду'} description={kind==='players'?'Анкеты игроков с позициями и доступностью.':'Команды с открытыми позициями.'}
      action={<a className={s.btn} href={user?(kind==='players'?'#my-listing':'#my-teams'):'#login'}>{kind==='players'?'Моя анкета':'Мои команды'}</a>}/>
    <Tabs active={kind} items={catalogTabs}/>
    <div className={s.catalog}>
      <div className={s.catalogList}>
        <div className={s.catalogSearch}><Field label={kind==='players'?'Имя игрока':'Название команды'}><input value={query} onChange={e=>setQuery(e.target.value)} placeholder={kind==='players'?'Например, Raven':'Например, Night Howl'}/></Field></div>
        <Message error={data.error||a.error} success={a.success}/>
        {data.loading?<Empty>Загрузка каталога…</Empty>:kind==='players'?<DataRows nameColumn="Игрок" columns={['Позиция','Регион','Ранг','Доступность']} empty="Нет опубликованных анкет. Создай свою первую анкету." rows={playerState.data.filter(p=>(p.handle+' '+p.riot_id).toLowerCase().includes(query.toLowerCase())).map(p=>({id:p.id,name:p.handle,values:[role(p.position),p.platform.toUpperCase(),p.rank||'—',p.availability||'—'],action:<button className={s.secondary} onClick={()=>{setSelected(p.id);setInviteTeam('');a.clear()}}>Анкета</button>}))}/>:<DataRows nameColumn="Команда" columns={['Открытые позиции','Регион','Состав']} empty="Пока не найдены команды. Можно создать свою." rows={teamState.data.filter(t=>t.name.toLowerCase().includes(query.toLowerCase())).map(t=>({id:t.id,name:t.name,values:[open(t),t.platform.toUpperCase(),t.roster.length+' / 5'],action:<button className={s.secondary} onClick={()=>setSelected(t.id)}>Открыть</button>}))}/>}
        {kind==='teams'&&selectedTeam&&<TeamDetail team={selectedTeam} user={user}/>}
        {kind==='players'&&selectedPlayer&&<section className={s.rowDetails}><div className={s.formTitle}><h2>Анкета · {selectedPlayer.handle}</h2><button className={s.secondary} onClick={()=>setSelected('')}>Закрыть</button></div><p className={s.note}>{selectedPlayer.riot_id?selectedPlayer.riot_id+' · указан вручную':'Riot ID не указан'}</p><p className={s.note}>{selectedPlayer.description||'Описание пока не добавлено.'}</p>
          {user&&selectedPlayer.id!==user.id?captains.length>0?<form className={s.fields} onSubmit={invite}><Field label="Команда"><TeamSelect teams={captains} value={inviteTeam} onChange={setInviteTeam}/></Field>
            {chosenTeam&&chosenTeam.open_positions.length>0?<><Field label="Позиция"><PositionSelect positions={chosenTeam.open_positions}/></Field><FormActions busy={a.busy} submit="Пригласить в команду"/></>:<p className={s.note}>{chosenTeam?'Нет свободных позиций':'Выберите состав'}</p>}</form>:<a className={s.link} href="#my-teams">Нужны права капитана или менеджера, чтобы приглашать игроков →</a>:!user?<a className={s.btn} href="#login">Войти, чтобы пригласить</a>:null}
        </section>}
      </div>
      <aside className={s.filters}><h2>Фильтры</h2><div className={s.fields}>
        <Field label="Открытая позиция"><PositionSelect all value={position} onChange={setPosition}/></Field>
        <Field label="Регион"><ServerSelect all value={platform} onChange={setPlatform}/></Field>
        <button className={s.secondary} type="button" onClick={()=>{setPlatform('');setPosition('');setQuery('');setSelected('')}}>Сбросить</button>
      </div></aside>
    </div>
  </>;
}
export function MyTeamsPage({user}:{user:Account}) {
  const state=useData<Team[]>('/teams/me',[],12000);const a=useAction();
  const [creating,setCreating]=useState(false);
  async function create(e:FormEvent<HTMLFormElement>){const f=formData(e);const ok=await a.run(()=>api('/teams',{method:'POST',csrf:user.csrf,body:{name:str(f,'name'),platform:str(f,'platform'),position:str(f,'position'),description:str(f,'description')}}),'Команда создана');if(ok){setCreating(false);state.refresh()}}
  return <><Hero crumb="Команды" title="Мои команды" description="Управляй составом и открытыми позициями." action={<button className={s.btn} onClick={()=>setCreating(v=>!v)}>{creating?'Закрыть':'Создать команду'}</button>}/>
    <Tabs active="my-teams" items={[{id:'teams',title:'Каталог'},{id:'my-teams',title:'Мои команды'},{id:'invitations',title:'Приглашения'},{id:'applications',title:'Заявки'}]}/>
    <Message error={state.error||a.error} success={a.success}/>
    {creating&&<form className={s.panel+' '+s.formPanel+' '+s.fields} onSubmit={create}><h2>Создание команды</h2><div className={s.formGrid}>
      <div className={s.wide}><Field label="Название"><input name="name" required minLength={2} maxLength={40} placeholder="Night Howl"/></Field></div>
      <Field label="Сервер"><ServerSelect/></Field><Field label="Твоя позиция"><PositionSelect/></Field>
      <div className={s.wide}><Field label="Описание"><textarea name="description" maxLength={500} placeholder="О команде и тренировках"/></Field></div></div>
      <FormActions busy={a.busy} submit="Создать команду" onCancel={()=>setCreating(false)}/>
    </form>}
    {state.loading?<Empty>Загружаем составы…</Empty>:state.data.length===0?<Empty>У тебя пока нет команды.<button className={s.btn} onClick={()=>setCreating(true)}>Создать</button></Empty>:<div className={s.teamsGrid}>{state.data.map(t=><TeamDetail team={t} key={t.id} user={user} manage onRefresh={state.refresh}/>)}</div>}
    <section className={s.section}><a className={s.link} href="#players">Найти игроков для свободных позиций →</a></section>
  </>;
}
export function InvitationsPage({user}:{user:Account}) {
  const inv=useData<Invitation[]>('/invitations',[],10000);const a=useAction();const [mode,setMode]=useState<'all'|'incoming'|'sent'>('all');
  async function answer(id:string,accept:boolean){if(await a.run(()=>api('/invitations/'+id+'/answer',{method:'POST',csrf:user.csrf,body:{accept}}),accept?'Ты в команде':'Приглашение отклонено'))inv.refresh()}
  const rows=inv.data.filter(i=>mode==='all'||(mode==='incoming'?i.user.id===user.id:i.user.id!==user.id));
  return <><Hero crumb="Команды / События" title="Приглашения" description="Принимай приглашения в состав и следи за ответами."/><Tabs active="invitations" items={[{id:'teams',title:'Каталог'},{id:'my-teams',title:'Мои команды'},{id:'invitations',title:'Приглашения'},{id:'applications',title:'Заявки'}]}/>
    <div className={s.filterTabs}>{([['all','Все'],['incoming','Входящие'],['sent','Отправленные']] as const).map(([id,label])=><button className={mode===id?s.btn:s.secondary} key={id} onClick={()=>setMode(id)}>{label}</button>)}</div>
    <Message error={inv.error||a.error} success={a.success}/>
    {inv.loading?<Empty>Загрузка…</Empty>:<DataRows nameColumn="Команда" columns={['Игрок','Позиция','Статус']} rows={rows.map(i=>({id:i.id,name:i.team_name,values:[i.user.handle,role(i.position),<Status value={i.status}/>],action:i.status==='pending'&&i.user.id===user.id?<div className={s.actions}><button className={s.btn} disabled={a.busy} onClick={()=>answer(i.id,true)}>Принять</button><button className={s.secondary} disabled={a.busy} onClick={()=>answer(i.id,false)}>Отклонить</button></div>:undefined}))} empty="Приглашений пока нет."/>}
  </>;
}

type Application = Invitation & {note:string};
export function ApplicationsPage({user}:{user:Account}) {
  const apps=useData<Application[]>('/applications',[],10000);
  const a=useAction();
  async function answer(id:string,accept:boolean){if(await a.run(()=>api('/applications/'+id+'/answer',{method:'POST',csrf:user.csrf,body:{accept}}),accept?'Заявка принята':'Заявка отклонена'))apps.refresh()}
  return <><Hero crumb="Команды / Заявки" title="Заявки в команду" description="Заявки игроков и решения капитанов."/><Tabs active="applications" items={[{id:'teams',title:'Каталог'},{id:'my-teams',title:'Мои команды'},{id:'invitations',title:'Приглашения'},{id:'applications',title:'Заявки'}]}/>
    <Message error={apps.error||a.error} success={a.success}/>
    {apps.loading?<Empty>Загружаем заявки…</Empty>:<DataRows nameColumn="Команда" columns={['Игрок','Позиция','Сообщение','Статус']} empty="Пока нет заявок." rows={apps.data.map(i=>({id:i.id,name:i.team_name,values:[i.user.handle,role(i.position),i.note||'—',<Status value={i.status}/>],action:i.status==='pending'&&i.user.id!==user.id?<div className={s.actions}><button className={s.btn} disabled={a.busy} onClick={()=>answer(i.id,true)}>Принять</button><button className={s.secondary} disabled={a.busy} onClick={()=>answer(i.id,false)}>Отклонить</button></div>:undefined}))}/>}
  </>;
}
