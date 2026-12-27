import { useState, type FormEvent } from 'react';
import { api, useData, POSITIONS, TEAM_ROLES, canRecruit, type Account, type Team, type Listing, type Invitation, type Position, dateLabel } from './api';
import { Hero, Tabs, Empty, Field, ServerSelect, PositionSelect, TeamSelect, Message, FormActions, DataRows, Status, useAction, formData, str } from './components';
import s from './platform.module.css';
import * as Dialog from 'radix-ui/dialog';

const catalogTabs=[{id:'players',title:'Игроки'},{id:'teams',title:'Команды'}];
const role=(p:Position)=>POSITIONS[p]||p;
const open=(team:Team)=>team.open_positions.map(role).join(', ')||'Состав полный';

function TeamDetail({team,user,manage=false,onRefresh}:{team:Team;user?:Account|null;manage?:boolean;onRefresh?:()=>void}) {
  const a=useAction();const [editing,setEditing]=useState(false),[selectedMember,setSelectedMember]=useState(''),[confirm,setConfirm]=useState<Confirmation|null>(null);
  const joined=team.roster.some(r=>r.user.id===user?.id);
  const isCaptain=team.captain_id===user?.id;
  async function apply(e:FormEvent<HTMLFormElement>){const f=formData(e);if(!user)return;await a.run(()=>api('/teams/'+team.id+'/applications',{method:'POST',csrf:user.csrf,body:{position:str(f,'position'),note:str(f,'note')}}),'Заявка отправлена')}
  async function remove(id:string){if(!user)return;if(await a.run(()=>api('/teams/'+team.id+'/members/'+id,{method:'DELETE',csrf:user.csrf}),'Участник исключён'))onRefresh?.()}
  async function assign(id:string,role:string){if(!user)return;if(await a.run(()=>api('/teams/'+team.id+'/members/'+id+'/role',{method:'PATCH',csrf:user.csrf,body:{role}}),'Роль обновлена'))onRefresh?.()}
  async function saveSettings(e:FormEvent<HTMLFormElement>){const f=formData(e);if(!user)return;const ok=await a.run(()=>api('/teams/'+team.id,{method:'PATCH',csrf:user.csrf,body:{name:str(f,'name'),description:str(f,'description'),rank_requirement:str(f,'rank_requirement'),availability:str(f,'availability'),recruiting:f.get('recruiting')==='on'}}),'Настройки команды сохранены');if(ok){setEditing(false);onRefresh?.()}}
  async function leave(){if(!user)return;if(await a.run(()=>api('/teams/'+team.id+'/leave',{method:'POST',csrf:user.csrf}),'Ты покинул команду'))onRefresh?.()}
  const member=team.roster.find(r=>r.user.id===selectedMember);
  const removeConfirm=(id:string,name:string)=>setConfirm({title:`Исключить ${name}?`,description:`Игрок покинет ${team.name}, позиция освободится.`,submit:'Исключить участника',run:()=>remove(id)});
  const leaveConfirm=()=>setConfirm({title:`Покинуть ${team.name}?`,description:'Ты больше не будешь видеть приватное расписание и задачи этого состава.',submit:'Покинуть команду',run:leave});
  return <section className={s.rowDetails}><h3>{team.name}</h3><p className={s.note}>{team.description||'Описание пока не добавлено.'}</p><dl className={s.meta}><div><dt>Ранг для набора</dt><dd>{team.rank_requirement||'Любой'}</dd></div><div><dt>Доступность</dt><dd>{team.availability||'Не указана'}</dd></div><div><dt>Набор</dt><dd><span className={s.status} data-status={team.recruiting&&team.open_positions.length?'confirmed':'cancelled'}>{team.recruiting&&team.open_positions.length?'Открыт':'Закрыт'}</span></dd></div></dl><Message error={a.error} success={a.success}/>
    {manage&&isCaptain&&<><button className={s.secondary} onClick={()=>setEditing(v=>!v)}>{editing?'Закрыть настройки':'Настройки команды'}</button>{editing&&<form className={s.panel+' '+s.fields+' '+s.formPanel+' '+s.section} onSubmit={saveSettings}><Field label="Название команды"><input name="name" defaultValue={team.name} minLength={2} maxLength={40} required/></Field><Field label="Описание"><textarea name="description" defaultValue={team.description} maxLength={500}/></Field><Field label="Требование к рангу"><input name="rank_requirement" defaultValue={team.rank_requirement} maxLength={32} placeholder="Например, Алмаз"/></Field><Field label="Доступность команды"><input name="availability" defaultValue={team.availability} maxLength={120} placeholder="Будни, 19:00–22:00 МСК"/></Field><label className={s.inlineCheck}><input name="recruiting" type="checkbox" defaultChecked={team.recruiting}/> Принимать новые заявки игроков</label><FormActions busy={a.busy} submit="Сохранить настройки" onCancel={()=>setEditing(false)}/></form>}</>}
    <DataRows nameColumn="Игрок" columns={['Позиция','Роль']} rows={team.roster.map(r=>({id:r.user.id,name:r.user.handle,values:[role(r.position),TEAM_ROLES[r.role]||r.role],action:<div className={s.actions}><button className={s.secondary} onClick={()=>setSelectedMember(r.user.id)}>Участник</button>{manage&&isCaptain&&r.role!=='captain'&&<><select className={s.control} aria-label={'Роль '+r.user.handle} value={r.role} disabled={a.busy} onChange={e=>assign(r.user.id,e.target.value)}><option value='member'>Игрок</option><option value='manager'>Менеджер</option><option value='coach'>Тренер</option></select><button className={s.danger} disabled={a.busy} onClick={()=>removeConfirm(r.user.id,r.user.handle)}>Исключить</button></>}</div>}))}/>
    {member&&<section className={s.panel+' '+s.section}><div className={s.formTitle}><h2>{member.user.handle}</h2><button className={s.secondary} onClick={()=>setSelectedMember('')}>Закрыть</button></div><dl className={s.meta}><div><dt>Позиция</dt><dd>{role(member.position)}</dd></div><div><dt>Роль</dt><dd>{TEAM_ROLES[member.role]||member.role}</dd></div></dl><p className={s.note}>{member.role==='captain'?'Управляет составом, правами, набором и расписанием.':member.role==='manager'?'Может приглашать игроков и согласовывать тренировочные встречи.':member.role==='coach'?'Может ставить тренировочные задачи и следить за их выполнением.':'Участник состава, видит расписание и собственные задачи.'}</p></section>}
    <p className={s.note}>Свободные позиции: {open(team)}</p>
    {manage&&joined&&<a className={s.link} href="#team-history" onClick={()=>sessionStorage.setItem('scrimops-team-history',team.id)}>История встреч команды →</a>}
    {manage && joined && <a className={s.link} href="#team-training" onClick={()=>sessionStorage.setItem('scrimops-team-training',team.id)}>Тренерская команды →</a>}
    {manage && joined && !isCaptain && <button className={s.danger} disabled={a.busy} onClick={leaveConfirm}>Покинуть команду</button>}
    <ConfirmAction value={confirm} busy={a.busy} close={()=>setConfirm(null)}/>
    {!manage&&!joined&&team.recruiting&&team.open_positions.length>0&&(user?<form className={s.fields} onSubmit={apply}><Field label="Открытая позиция"><PositionSelect positions={team.open_positions}/></Field><Field label="Сообщение капитану"><textarea name="note" maxLength={500}/></Field><FormActions busy={a.busy} submit="Подать заявку"/></form>:<a className={s.btn} href="#login">Войти, чтобы подать заявку</a>)}
  </section>;
}
export function CatalogPage({kind,user}:{kind:'players'|'teams';user:Account|null}) {
  const [platform,setPlatform]=useState(''),[position,setPosition]=useState(''),[query,setQuery]=useState(''),[selected,setSelected]=useState(''),[rank,setRank]=useState(''),[availability,setAvailability]=useState(''),[onlyOpen,setOnlyOpen]=useState(kind==='teams'),[page,setPage]=useState(0);
  const [applied,setApplied]=useState({platform:'',position:'',rank:'',availability:'',onlyOpen:kind==='teams'});
  const reset=()=>{setPlatform('');setPosition('');setQuery('');setSelected('');setRank('');setAvailability('');setOnlyOpen(kind==='teams');setApplied({platform:'',position:'',rank:'',availability:'',onlyOpen:kind==='teams'});setPage(0)};
  const applyFilters=(e:FormEvent<HTMLFormElement>)=>{e.preventDefault();setApplied({platform,position,rank,availability,onlyOpen});setPage(0);setSelected('')};
  const params=new URLSearchParams({limit:'30',offset:String(page*30)});if(applied.platform)params.set('platform',applied.platform);if(applied.position)params.set('position',applied.position);if(query.trim())params.set('search',query.trim());if(applied.rank.trim())params.set('rank',applied.rank.trim());if(applied.availability.trim())params.set('availability',applied.availability.trim());if(kind==='teams'&&applied.onlyOpen)params.set('recruiting','true');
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
        <div className={s.catalogSearch}><Field label={kind==='players'?'Имя игрока':'Название команды'}><input value={query} maxLength={80} onChange={e=>{setQuery(e.target.value);setPage(0);setSelected('')}} placeholder={kind==='players'?'Например, Raven':'Например, Night Howl'}/></Field></div>
        <Message error={data.error||a.error} success={a.success}/>
        {data.loading?<Empty>Загрузка каталога…</Empty>:kind==='players'?<DataRows nameColumn="Игрок" columns={['Позиция','Регион','Ранг','Доступность']} empty="Нет подходящих игроков. Измени фильтры или попробуй другой поиск." rows={playerState.data.map(p=>({id:p.id,name:p.handle,values:[role(p.position),p.platform.toUpperCase(),p.rank||'—',p.availability||'—'],action:<button className={s.secondary} onClick={()=>{setSelected(p.id);setInviteTeam('');a.clear()}}>Анкета</button>}))}/>:<DataRows nameColumn="Команда" columns={['Открытые позиции','Регион','Ранг для набора','Доступность','Состав']} empty="Нет подходящих команд. Измени фильтры или создай свою." rows={teamState.data.map(t=>({id:t.id,name:t.name,values:[t.recruiting?open(t):'Набор закрыт',t.platform.toUpperCase(),t.rank_requirement||'Любой',t.availability||'—',t.roster.length+' / 5'],action:<button className={s.secondary} onClick={()=>setSelected(t.id)}>Открыть</button>}))}/>}
        {!data.loading&&<div className={s.pager}><button className={s.secondary} disabled={page===0} onClick={()=>{setPage(p=>p-1);setSelected('')}}>Назад</button><span>Страница {page+1}</span><button className={s.secondary} disabled={data.data.length<30||page>=166} onClick={()=>{setPage(p=>p+1);setSelected('')}}>Далее</button></div>}
        {kind==='teams'&&selectedTeam&&<TeamDetail team={selectedTeam} user={user}/>}
        {kind==='players'&&selectedPlayer&&<section className={s.rowDetails}><div className={s.formTitle}><h2>Анкета · {selectedPlayer.handle}</h2><button className={s.secondary} onClick={()=>setSelected('')}>Закрыть</button></div><p className={s.note}>{selectedPlayer.riot_id?selectedPlayer.riot_id+' · указан вручную':'Riot ID не указан'}</p><p className={s.note}>{selectedPlayer.description||'Описание пока не добавлено.'}</p>
          {user&&selectedPlayer.id!==user.id?captains.length>0?<form className={s.fields} onSubmit={invite}><Field label="Команда"><TeamSelect teams={captains} value={inviteTeam} onChange={setInviteTeam}/></Field>
            {chosenTeam&&chosenTeam.open_positions.length>0?<><Field label="Позиция"><PositionSelect positions={chosenTeam.open_positions}/></Field><FormActions busy={a.busy} submit="Пригласить в команду"/></>:<p className={s.note}>{chosenTeam?'Нет свободных позиций':'Выберите состав'}</p>}</form>:<a className={s.link} href="#my-teams">Нужны права капитана или менеджера, чтобы приглашать игроков →</a>:!user?<a className={s.btn} href="#login">Войти, чтобы пригласить</a>:null}
        </section>}
      </div>
      <aside className={s.filters}><h2>Фильтры</h2><form className={s.fields} onSubmit={applyFilters}>
        <Field label="Открытая позиция"><PositionSelect all value={position} onChange={setPosition}/></Field>
        <Field label="Регион"><ServerSelect all value={platform} onChange={setPlatform}/></Field>
        <Field label={kind==='players'?'Ранг LoL':'Ранг для набора'}><input value={rank} onChange={e=>setRank(e.target.value)} maxLength={32} placeholder="Любой"/></Field>
        <Field label="Доступность" note="По словам в указанном расписании"><input value={availability} onChange={e=>setAvailability(e.target.value)} maxLength={120} placeholder="Любое время"/></Field>
        {kind==='teams'&&<label className={s.inlineCheck}><input type="checkbox" checked={onlyOpen} onChange={e=>setOnlyOpen(e.target.checked)}/> Только открытый набор</label>}
        <button className={s.btn} type="submit">Применить</button><button className={s.secondary} type="button" onClick={reset}>Сбросить</button>
      </form></aside>
    </div>
  </>;
}
export function MyTeamsPage({user}:{user:Account}) {
  const state=useData<Team[]>('/teams/me',[],12000);const a=useAction();
  const [creating,setCreating]=useState(false),[selectedTeam,setSelectedTeam]=useState('');
  async function create(e:FormEvent<HTMLFormElement>){const f=formData(e);const ok=await a.run(()=>api('/teams',{method:'POST',csrf:user.csrf,body:{name:str(f,'name'),platform:str(f,'platform'),position:str(f,'position'),description:str(f,'description'),rank_requirement:str(f,'rank_requirement'),availability:str(f,'availability')}}),'Команда создана');if(ok){setCreating(false);state.refresh()}}
  return <><Hero crumb="Команды" title="Мои команды" description="Управляй составом и открытыми позициями." action={<button className={s.btn} onClick={()=>setCreating(v=>!v)}>{creating?'Закрыть':'Создать команду'}</button>}/>
    <Tabs active="my-teams" items={[{id:'teams',title:'Каталог'},{id:'my-teams',title:'Мои команды'},{id:'invitations',title:'Приглашения'},{id:'applications',title:'Заявки'}]}/>
    <Message error={state.error||a.error} success={a.success}/>
    {creating&&<form className={s.panel+' '+s.formPanel+' '+s.fields} onSubmit={create}><h2>Создание команды</h2><div className={s.formGrid}>
      <div className={s.wide}><Field label="Название"><input name="name" required minLength={2} maxLength={40} placeholder="Night Howl"/></Field></div>
      <Field label="Сервер"><ServerSelect/></Field><Field label="Твоя позиция"><PositionSelect/></Field>
      <div className={s.wide}><Field label="Описание"><textarea name="description" maxLength={500} placeholder="О команде и тренировках"/></Field></div><Field label="Требование к рангу"><input name="rank_requirement" maxLength={32} placeholder="Любой"/></Field><Field label="Доступность команды"><input name="availability" maxLength={120} placeholder="Будни, 19:00–22:00 МСК"/></Field></div>
      <FormActions busy={a.busy} submit="Создать команду" onCancel={()=>setCreating(false)}/>
    </form>}
    {state.data.length>1&&<div className={s.teamSwitcher}><Field label="Выбор команды"><select value={selectedTeam} onChange={e=>setSelectedTeam(e.target.value)}><option value="">Все мои команды</option>{state.data.map(t=><option key={t.id} value={t.id}>{t.name}</option>)}</select></Field></div>}
    {state.loading?<Empty>Загружаем составы…</Empty>:state.data.length===0?<Empty>У тебя пока нет команды.<button className={s.btn} onClick={()=>setCreating(true)}>Создать</button></Empty>:<div className={s.teamsGrid}>{state.data.filter(t=>!selectedTeam||!state.data.some(x=>x.id===selectedTeam)||t.id===selectedTeam).map(t=><TeamDetail team={t} key={t.id} user={user} manage onRefresh={state.refresh}/>)}</div>}
    <section className={s.section}><a className={s.link} href="#players">Найти игроков для свободных позиций →</a></section>
  </>;
}
export type Confirmation={title:string;description:string;submit:string;run:()=>Promise<void>};
export function ConfirmAction({value,busy,close}:{value:Confirmation|null;busy:boolean;close:()=>void}) {
  return <Dialog.Root open={Boolean(value)} onOpenChange={v=>{if(!v&&!busy)close()}}><Dialog.Portal><Dialog.Overlay className={s.confirmOverlay}/><Dialog.Content className={s.confirmDialog}><Dialog.Title>{value?.title}</Dialog.Title><Dialog.Description>{value?.description}</Dialog.Description><div className={s.actions}><button type="button" className={s.secondary} disabled={busy} onClick={close}>Назад</button><button type="button" className={s.danger} disabled={busy} onClick={async()=>{if(value){await value.run();close()}}}>{busy?'Обрабатываем…':value?.submit}</button></div></Dialog.Content></Dialog.Portal></Dialog.Root>;
}
function ItemStatusFilter({value,change}:{value:string;change:(v:string)=>void}){return <label className={s.field}>Статус<select value={value} onChange={e=>change(e.target.value)}><option value="">Все статусы</option><option value="pending">Ожидает ответа</option><option value="accepted">Принято</option><option value="declined">Отклонено</option><option value="withdrawn">Отозвано</option><option value="expired">Истёк срок</option></select></label>}
export function InvitationsPage({user}:{user:Account}) {
  const inv=useData<Invitation[]>('/invitations',[],10000);const a=useAction();const [mode,setMode]=useState<'all'|'incoming'|'sent'>('all'),[status,setStatus]=useState(''),[selected,setSelected]=useState(''),[confirm,setConfirm]=useState<Confirmation|null>(null);
  async function answer(id:string,accept:boolean){await a.run(()=>api('/invitations/'+id+'/answer',{method:'POST',csrf:user.csrf,body:{accept}}),accept?'Ты в команде':'Приглашение отклонено');inv.refresh()}
  async function withdraw(id:string){await a.run(()=>api('/invitations/'+id+'/withdraw',{method:'POST',csrf:user.csrf}),'Приглашение отозвано');inv.refresh()}
  const rows=inv.data.filter(i=>(mode==='all'||(mode==='incoming'?i.user.id===user.id:i.user.id!==user.id))&&(!status||i.status===status));const opened=inv.data.find(i=>i.id===selected);
  const decline=(i:Invitation)=>setConfirm({title:'Отклонить приглашение?',description:`Приглашение в ${i.team_name} на позицию ${role(i.position)} больше не будет доступно для принятия.`,submit:'Отклонить',run:()=>answer(i.id,false)});
  const revoke=(i:Invitation)=>setConfirm({title:'Отозвать приглашение?',description:`${i.user.handle} больше не сможет принять приглашение в ${i.team_name}.`,submit:'Отозвать приглашение',run:()=>withdraw(i.id)});
  return <><Hero crumb="Команды / События" title="Приглашения" description="Принимай приглашения в состав и следи за ответами."/><Tabs active="invitations" items={[{id:'teams',title:'Каталог'},{id:'my-teams',title:'Мои команды'},{id:'invitations',title:'Приглашения'},{id:'applications',title:'Заявки'}]}/>
    <div className={s.itemToolbar}><div className={s.filterTabs}>{([['all','Все'],['incoming','Входящие'],['sent','Отправленные']] as const).map(([id,label])=><button className={mode===id?s.btn:s.secondary} key={id} onClick={()=>{setMode(id);setSelected('')}}>{label}</button>)}</div><ItemStatusFilter value={status} change={v=>{setStatus(v);setSelected('')}}/></div>
    <Message error={inv.error||a.error} success={a.success}/>
    {inv.loading?<Empty>Загрузка…</Empty>:<DataRows nameColumn="Команда" columns={['Игрок','Позиция','Действует до','Статус']} rows={rows.map(i=>({id:i.id,name:i.team_name,values:[i.user.handle,role(i.position),dateLabel(i.expires_at),<Status value={i.status}/>],action:<div className={s.actions}><button className={s.secondary} onClick={()=>setSelected(i.id)}>Открыть</button>{i.status==='pending'&&(i.user.id===user.id?<><button className={s.btn} disabled={a.busy} onClick={()=>answer(i.id,true)}>Принять</button><button className={s.secondary} disabled={a.busy} onClick={()=>decline(i)}>Отклонить</button></>:<button className={s.secondary} disabled={a.busy} onClick={()=>revoke(i)}>Отозвать</button>)}</div>}))} empty={inv.data.length?'Нет приглашений по выбранным фильтрам.':'Приглашений пока нет.'}/>}
    {opened&&<section className={s.panel+' '+s.section}><div className={s.formTitle}><h2>Приглашение в {opened.team_name}</h2><button className={s.secondary} onClick={()=>setSelected('')}>Закрыть</button></div><Status value={opened.status}/><dl className={s.meta}><div><dt>Игрок</dt><dd>{opened.user.handle}</dd></div><div><dt>Позиция</dt><dd>{role(opened.position)}</dd></div><div><dt>Срок действия</dt><dd>{dateLabel(opened.expires_at)}</dd></div></dl>{opened.status!=='pending'&&<p className={s.note}>Решение зафиксировано, повторно отвечать не нужно.</p>}</section>}
    <ConfirmAction value={confirm} busy={a.busy} close={()=>setConfirm(null)}/>
  </>;
}

type Application = Invitation & {note:string};
export function ApplicationsPage({user}:{user:Account}) {
  const apps=useData<Application[]>('/applications',[],10000);const [mode,setMode]=useState<'all'|'mine'|'incoming'>('all'),[status,setStatus]=useState(''),[selected,setSelected]=useState(''),[confirm,setConfirm]=useState<Confirmation|null>(null);const a=useAction();
  async function answer(id:string,accept:boolean){await a.run(()=>api('/applications/'+id+'/answer',{method:'POST',csrf:user.csrf,body:{accept}}),accept?'Заявка принята':'Заявка отклонена');apps.refresh()}
  async function withdraw(id:string){await a.run(()=>api('/applications/'+id+'/withdraw',{method:'POST',csrf:user.csrf}),'Заявка отозвана');apps.refresh()}
  const entries=apps.data.filter(i=>(mode==='all'||(mode==='mine'?i.user.id===user.id:i.user.id!==user.id))&&(!status||i.status===status));const opened=apps.data.find(i=>i.id===selected);
  const decline=(i:Application)=>setConfirm({title:`Отклонить заявку ${i.user.handle}?`,description:`Игрок получит отказ от ${i.team_name}.`,submit:'Отклонить заявку',run:()=>answer(i.id,false)});
  const revoke=(i:Application)=>setConfirm({title:'Отозвать заявку?',description:`Капитан ${i.team_name} больше не сможет принять эту заявку.`,submit:'Отозвать заявку',run:()=>withdraw(i.id)});
  return <><Hero crumb="Команды / Заявки" title="Заявки в команду" description="Заявки игроков и решения капитанов."/><Tabs active="applications" items={[{id:'teams',title:'Каталог'},{id:'my-teams',title:'Мои команды'},{id:'invitations',title:'Приглашения'},{id:'applications',title:'Заявки'}]}/>
    <div className={s.itemToolbar}><div className={s.filterTabs}>{([['all','Все'],['mine','Мои заявки'],['incoming','Входящие']] as const).map(([id,label])=><button className={mode===id?s.btn:s.secondary} key={id} onClick={()=>{setMode(id);setSelected('')}}>{label}</button>)}</div><ItemStatusFilter value={status} change={v=>{setStatus(v);setSelected('')}}/></div>
    <Message error={apps.error||a.error} success={a.success}/>
    {apps.loading?<Empty>Загружаем заявки…</Empty>:<DataRows nameColumn="Команда" columns={['Игрок','Позиция','Сообщение','Действует до','Статус']} empty={apps.data.length?'Нет заявок по выбранным фильтрам.':'Пока нет заявок.'} rows={entries.map(i=>({id:i.id,name:i.team_name,values:[i.user.handle,role(i.position),i.note||'—',dateLabel(i.expires_at),<Status value={i.status}/>],action:<div className={s.actions}><button className={s.secondary} onClick={()=>setSelected(i.id)}>Открыть</button>{i.status==='pending'&&(i.user.id!==user.id?<><button className={s.btn} disabled={a.busy} onClick={()=>answer(i.id,true)}>Принять</button><button className={s.secondary} disabled={a.busy} onClick={()=>decline(i)}>Отклонить</button></>:<button className={s.secondary} disabled={a.busy} onClick={()=>revoke(i)}>Отозвать</button>)}</div>}))}/>}
    {opened&&<section className={s.panel+' '+s.section}><div className={s.formTitle}><h2>Заявка · {opened.user.handle}</h2><button className={s.secondary} onClick={()=>setSelected('')}>Закрыть</button></div><Status value={opened.status}/><dl className={s.meta}><div><dt>Команда</dt><dd>{opened.team_name}</dd></div><div><dt>Позиция</dt><dd>{role(opened.position)}</dd></div><div><dt>Срок действия</dt><dd>{dateLabel(opened.expires_at)}</dd></div></dl><p className={s.note}>{opened.note||'Игрок не оставил сообщение.'}</p></section>}
    <ConfirmAction value={confirm} busy={a.busy} close={()=>setConfirm(null)}/>
  </>;
}
