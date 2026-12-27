import { useState, useEffect, useRef, type FormEvent } from 'react';
import { useForm } from 'react-hook-form';
import { z } from 'zod';
import { zodResolver } from '@hookform/resolvers/zod';
import { api, useData, type AuthState, type Account, type Listing, type Notice, dateLabel } from './api';
import { Hero, Field, Empty, FormActions, ServerSelect, PositionSelect, Message, useAction, formData, str } from './components';
import s from './platform.module.css';
import { ConfirmAction,type Confirmation } from './TeamPages';

const loginSchema=z.object({email:z.string().email('Введи корректную электронную почту.'),password:z.string().min(1,'Введи пароль.'),handle:z.string().optional(),confirm:z.string().optional()});
const signupSchema=z.object({email:z.string().email('Введи корректную электронную почту.'),password:z.string().min(10,'Пароль должен содержать не менее 10 символов.').max(128),handle:z.string().regex(/^[A-Za-zА-Яа-яЁё0-9_-]{3,32}$/,'Имя: 3–32 буквы, цифры, _ или -.'),confirm:z.string()}).refine(v=>v.password===v.confirm,{path:['confirm'],message:'Пароли не совпадают.'});
type AuthValues={email:string;password:string;handle?:string;confirm?:string};
export function AuthPage({signup,auth}:{signup:boolean;auth:AuthState}) {
  const [show,setShow]=useState(false);const a=useAction();
  const {register,handleSubmit,formState:{errors}}=useForm<AuthValues>({resolver:zodResolver(signup?signupSchema:loginSchema) as never});
  const submit=handleSubmit(async(v)=>{const ok=await a.run(()=>signup?auth.register(v.email,v.handle!,v.password):auth.login(v.email,v.password));if(ok)window.location.hash='#home'});
  if(auth.user)return <div className={s.auth}><h1>Вы уже вошли</h1><a className={s.btn} href="#account">Мой аккаунт</a></div>;
  return <section className={s.auth}>
    <h1>{signup?'Регистрация в ScrimOps':'Вход в ScrimOps'}</h1><p>{signup?'Создай аккаунт, чтобы собрать команду и начать тренироваться.':'Войди, чтобы продолжить с того же места.'}</p>
    <form onSubmit={submit} className={s.fields} noValidate>
      <Message error={a.error||(!signup&&auth.expired?'Прежняя сессия истекла. Войди снова.':'')}/>
      {signup&&<Field label="Имя игрока"><input {...register('handle')} placeholder="Raven" autoComplete="username"/>{errors.handle&&<small role="alert">{errors.handle.message}</small>}</Field>}
      <Field label="Электронная почта"><input {...register('email')} type="email" autoComplete="email" placeholder="name@example.com"/>{errors.email&&<small role="alert">{errors.email.message}</small>}</Field>
      <div className={s.field}><label htmlFor="auth-password">Пароль</label><div className={s.passwordControl}><input id="auth-password" className={s.control} {...register('password')} type={show?'text':'password'} autoComplete={signup?'new-password':'current-password'} placeholder="Введи пароль"/><button type="button" aria-label={show?'Скрыть пароль':'Показать пароль'} aria-pressed={show} onClick={()=>setShow(v=>!v)} className={s.passwordToggle}><svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M2 12s3.5-6.5 10-6.5S22 12 22 12s-3.5 6.5-10 6.5S2 12 2 12Z"/><circle cx="12" cy="12" r="2.8"/>{show&&<path d="m4 4 16 16"/>}</svg></button></div>{errors.password&&<small role="alert">{errors.password.message}</small>}</div>
      {signup&&<Field label="Повторите пароль"><input {...register('confirm')} type={show?'text':'password'} autoComplete="new-password" placeholder="Повтори пароль"/>{errors.confirm&&<small role="alert">{errors.confirm.message}</small>}</Field>}
      {signup&&<p className={s.note}>Перед созданием аккаунта ознакомьтесь с <a className={s.link} href="#terms">условиями</a> и <a className={s.link} href="#data-policy">обработкой данных</a>.</p>}{!signup&&<a className={s.link} href="#reset">Забыли пароль?</a>}
      <button className={s.btn+' '+s.full} disabled={a.busy}>{a.busy?'Проверяем…':signup?'Создать аккаунт':'Войти'}</button>
      <a className={s.link} href={signup?'#login':'#signup'}>{signup?'Уже есть аккаунт? Войти':'Создать аккаунт'}</a>
    </form>
  </section>;
}
export function NeedLogin({title,expired=false}:{title:string;expired?:boolean}) {return <><Hero crumb="Аккаунт" title={expired?'Сессия истекла':title} description={expired?'Войди снова, чтобы продолжить работу.':'Для этого раздела нужен аккаунт ScrimOps.'}/><Empty><a className={s.btn} href="#login">Войти</a><a className={s.link} href="#signup">Создать аккаунт</a></Empty></>}
export function AccountPage({auth}:{auth:AuthState}) {
  const a=useAction();const u=auth.user!;const [passwordForm,setPasswordForm]=useState(false),[confirm,setConfirm]=useState<Confirmation|null>(null);
  async function password(e:FormEvent<HTMLFormElement>){const f=formData(e);const ok=await a.run(async()=>{const next=str(f,'next');if(next!==str(f,'confirm'))throw new Error('Пароли не совпадают.');await auth.changePassword(str(f,'current'),next)},'Пароль изменён, прежние сессии отозваны.');if(ok)setPasswordForm(false)}
  return <><Hero crumb="Аккаунт" title={u.handle} description={u.email} action={<button className={s.secondary} disabled={a.busy} onClick={()=>setConfirm({title:'Выйти из ScrimOps?',description:'Для доступа к личным событиям нужно будет войти снова.',submit:'Выйти',run:async()=>{if(await a.run(auth.logout))window.location.assign('/')}})}>Выйти</button>}/>
    <Message error={a.error} success={a.success}/>
    <div className={s.teamsGrid}>
      {[['Игровые профили','#game-accounts','Сохранённые Riot ID без ложной отметки владения.'],['Моя анкета','#my-listing','Опубликуй позицию, ранг и доступность.'],['Настройки уведомлений','#preferences','Какие события получать в приложении.'],['Приватность','#privacy','Видимость анкеты игрока.'],['Помощь и поддержка','#support','Обращения оператору.'],['Возможности доступа','#plans','Доступные и будущие функции.'],['Рабочая главная','#home','Ближайшие события и личные игры.'],['Календарь','#calendar','Расписание твоих команд.'],['Мои команды','#my-teams','Создай состав или проверь участников.'],['Приглашения','#invitations','Входящие и отправленные приглашения.'],['Заявки','#applications','Мои заявки и решения капитанов.'],['Мои тренировки','#training','Личные цели и заметки по матчам.'],['Тренерская команды','#team-training','Командные задачи и сроки.'],['Уведомления','#notifications','Изменения расписания и состава.']].map(([title,href,description])=><section className={s.panel} key={href}><h2>{title}</h2><p className={s.note}>{description}</p><a className={s.link} href={href}>Открыть →</a></section>)}
    </div>
    {u.is_admin&&<section className={s.section}><h2>Оператор платформы</h2><a className={s.link} href="#disputes">Рассмотреть споры →</a><a className={s.link} href="#support-admin">Обращения поддержки →</a></section>}<ConfirmAction value={confirm} busy={a.busy} close={()=>setConfirm(null)}/>
    <section className={s.section}><h2>Безопасность</h2><button className={s.secondary} onClick={()=>setPasswordForm(v=>!v)}>{passwordForm?'Закрыть':'Изменить пароль'}</button>
    {passwordForm&&<form className={s.panel+' '+s.fields+' '+s.formPanel+' '+s.section} onSubmit={password}><Field label="Текущий пароль"><input type="password" name="current" autoComplete="current-password" required/></Field><Field label="Новый пароль"><input type="password" name="next" minLength={10} maxLength={128} autoComplete="new-password" required/></Field><Field label="Повтор нового пароля"><input type="password" name="confirm" minLength={10} maxLength={128} autoComplete="new-password" required/></Field><FormActions busy={a.busy} submit="Сохранить новый пароль"/></form>}</section>
    <section className={s.section}><h2>Игровой профиль</h2><p className={s.note}>Можно указать Riot ID в анкете. Это не подтверждение владения аккаунтом Riot; для такой отметки понадобится RSO.</p><a className={s.link} href="#game-accounts">Сохранённые игровые профили →</a></section>
  </>;
}
export function ListingPage({user}:{user:Account}) {
  const state=useData<Listing|null>('/listings/me',null);const a=useAction();
  const [dirty,setDirty]=useState(false),[exit,setExit]=useState<Confirmation|null>(null);const allow=useRef(false);
  useEffect(()=>{if(!dirty)return;const unload=(e:BeforeUnloadEvent)=>{if(!allow.current){e.preventDefault();e.returnValue=''}};const click=(e:MouseEvent)=>{if(allow.current||e.defaultPrevented||e.button!==0||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return;const link=(e.target as Element|null)?.closest('a[href]') as HTMLAnchorElement|null;if(!link||link.target&&link.target!=='_self'||link.download)return;const url=new URL(link.href,location.href);if(url.origin!==location.origin||url.href===location.href)return;e.preventDefault();e.stopPropagation();setExit({title:'Несохранённые изменения',description:'Изменения анкеты не сохранены. Вернись к форме, чтобы сохранить их, или уйди без сохранения.',submit:'Уйти без сохранения',run:async()=>{allow.current=true;setDirty(false);location.assign(url.href)}})};window.addEventListener('beforeunload',unload);document.addEventListener('click',click,true);return()=>{window.removeEventListener('beforeunload',unload);document.removeEventListener('click',click,true)}},[dirty]);
  async function save(e:FormEvent<HTMLFormElement>){const f=formData(e);const ok=await a.run(()=>api('/listings/me',{method:'PUT',csrf:user.csrf,body:{platform:str(f,'platform'),position:str(f,'position'),riot_id:str(f,'riot_id'),rank:str(f,'rank'),availability:str(f,'availability'),description:str(f,'description'),published:f.get('published')==='on'}}),'Анкета сохранена');if(ok){setDirty(false);state.refresh()}}
  return <><Hero crumb="Каталог / Моя анкета" title="Анкета игрока" description="Помоги капитанам найти тебя по позиции и серверу." action={<a className={s.secondary} href="#players">Каталог</a>}/><Message error={state.error||a.error} success={a.success}/><ConfirmAction value={exit} busy={a.busy} close={()=>setExit(null)}/>{dirty&&<p role="status" className={s.note}>Есть несохранённые изменения.</p>}
    {state.data&&<p className={s.note}><span className={s.status} data-status={state.data.published?'confirmed':'pending'}>{state.data.published?'Анкета опубликована':'Черновик · не виден в каталоге'}</span></p>}
    {state.loading?<Empty>Загружаем анкету…</Empty>:<form key={state.data?.id||'new'} className={s.panel+' '+s.formPanel+' '+s.fields} onChange={()=>setDirty(true)} onSubmit={save}>
      <div className={s.formGrid}>
        <Field label="Сервер"><select name="platform" defaultValue={state.data?.platform||'ru'}>{['ru','euw','eune','tr','na','br','lan','las','kr','jp','oce','sg','ph','tw','th','vn'].map(v=><option key={v} value={v}>{v.toUpperCase()}</option>)}</select></Field>
        <Field label="Позиция"><select name="position" defaultValue={state.data?.position||'MIDDLE'}>{Object.entries({TOP:'Топ',JUNGLE:'Лес',MIDDLE:'Мид',BOTTOM:'Керри',UTILITY:'Поддержка'}).map(([v,l])=><option key={v} value={v}>{l}</option>)}</select></Field>
        <Field label="Riot ID" note="Указывается вручную, без отметки владения"><input name="riot_id" placeholder="Raven#RU1" maxLength={64} defaultValue={state.data?.riot_id}/></Field>
        <Field label="Ранг LoL" note="Указывается вручную"><input name="rank" maxLength={32} placeholder="Алмаз" defaultValue={state.data?.rank}/></Field>
        <div className={s.wide}><Field label="Доступность"><input name="availability" maxLength={120} placeholder="Будни, 19:00–22:00 МСК" defaultValue={state.data?.availability}/></Field></div>
        <div className={s.wide}><Field label="О себе"><textarea name="description" maxLength={500} defaultValue={state.data?.description} placeholder="Стиль игры и цели команды"/></Field></div>
      </div>
      <label className={s.inlineCheck}><input type="checkbox" name="published" defaultChecked={state.data?.published??true}/> Показывать мою анкету в каталоге</label><FormActions busy={a.busy} submit="Сохранить анкету"/>
    </form>}
  </>;
}
const noticeKinds:Record<string,string>={team:'События команды',scrim:'Скримы',tournament:'Турниры',training:'Тренировки',general:'Сервис'};
export function NotificationsPage({user}:{user:Account}) {
  const [filter,setFilter]=useState<'all'|'unread'|'read'>('all'),[category,setCategory]=useState(''),[page,setPage]=useState(0);
  const params=new URLSearchParams({limit:'30',offset:String(page*30)});if(filter!=='all')params.set('read',String(filter==='read'));if(category)params.set('category',category);
  const data=useData<Notice[]>('/notifications?'+params,[],10000);const count=useData<{count:number}>('/notifications/unread-count',{count:0},10000);const a=useAction();
  const refresh=()=>{data.refresh();count.refresh();window.dispatchEvent(new Event('scrimops-notice-change'))};
  async function mark(id:string){await a.run(()=>api('/notifications/'+id+'/read',{method:'POST',csrf:user.csrf}));refresh()}
  async function all(){if(await a.run(()=>api('/notifications/read-all',{method:'POST',csrf:user.csrf}),'Все уведомления отмечены прочитанными')){setPage(0);refresh()}}
  const safeTarget=(target:string)=>['#invitations','#applications','#my-teams','#scrims','#scrim-search','#practice-queue','#calendar','#tournaments','#training','#team-training','#duels','#challenges','#achievements','#support'].includes(target)?target:'#home';
  return <><Hero crumb="Аккаунт" title="Уведомления" description="Приглашения, расписание и события команд." action={<button className={s.secondary} onClick={all} disabled={a.busy||count.data.count===0}>Прочитать все{count.data.count>0?` · ${count.data.count}`:''}</button>}/><Message error={data.error||count.error||a.error} success={a.success}/>
  <div className={s.itemToolbar}><div className={s.filterTabs}>{([['all','Все'],['unread','Новые'],['read','Прочитанные']] as const).map(([v,l])=><button key={v} className={filter===v?s.btn:s.secondary} onClick={()=>{setFilter(v);setPage(0)}}>{l}</button>)}</div><Field label="Категория"><select value={category} onChange={e=>{setCategory(e.target.value);setPage(0)}}><option value="">Все события</option>{Object.entries(noticeKinds).filter(([v])=>v!=='general').map(([v,l])=><option key={v} value={v}>{l}</option>)}</select></Field></div>
  <p className={s.note}>Уведомления фиксируют событие на момент получения. Актуальный статус встречи, заявки или состава указан в соответствующем разделе.</p>
  {data.loading?<Empty>Загрузка…</Empty>:data.data.length===0?<Empty>{filter==='unread'?'Все уведомления прочитаны.':filter==='read'?'Нет прочитанных уведомлений по этому фильтру.':'Пока нет уведомлений.'}</Empty>:data.data.map(n=><article className={s.notice+(n.read?' '+s.noticeRead:'')} key={n.id}><div><div className={s.actions}><span className={s.status} data-status={n.read?'cancelled':'confirmed'}>{n.read?'Прочитано':'Новое'}</span><small>{noticeKinds[n.category||'general']||'Сервис'}</small></div><p>{n.text}</p><small>{dateLabel(n.created_at)}</small></div><div className={s.actions}><a className={s.link} href={safeTarget(n.target)} onClick={async e=>{if(n.read)return;e.preventDefault();await mark(n.id);window.location.hash=safeTarget(n.target)}}>Открыть →</a>{!n.read&&<button className={s.secondary} disabled={a.busy} onClick={()=>mark(n.id)}>Прочитано</button>}</div></article>)}
  <div className={s.pager}><button className={s.secondary} disabled={page===0} onClick={()=>setPage(v=>v-1)}>Назад</button><span>Страница {page+1}</span><button className={s.secondary} disabled={data.data.length<30||page>=166} onClick={()=>setPage(v=>v+1)}>Далее</button></div>
  </>;
}
