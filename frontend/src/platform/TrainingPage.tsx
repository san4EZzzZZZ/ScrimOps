import { useState,type FormEvent } from 'react';
import { api,useData,dateLabel,type Account } from './api';
import { Hero,Empty,Field,Message,FormActions,DataRows,useAction,formData,str } from './components';
import s from './platform.module.css';

type Item={id:string;kind:'note'|'goal';title:string;note:string;player_ref:string;match_id:string;minute:number|null;completed:boolean;created_at:number};
type Draft={player_ref?:string;match_id?:string;kind?:'note'|'goal'};
function takeDraft():Draft {
  try{const raw=sessionStorage.getItem('scrimops-training-draft');sessionStorage.removeItem('scrimops-training-draft');return raw?JSON.parse(raw):{}}catch{return {}}
}
export function TrainingPage({user}:{user:Account}) {
  const [draft]=useState(takeDraft);
  const [creating,setCreating]=useState(Boolean(draft.player_ref||draft.match_id));
  const [kind,setKind]=useState<'note'|'goal'>(draft.kind||'goal');
  const [filter,setFilter]=useState<'all'|'goal'|'note'>('all');
  const data=useData<Item[]>('/training',[]);const a=useAction();
  async function save(e:FormEvent<HTMLFormElement>){const f=formData(e);const minute=str(f,'minute');const ok=await a.run(()=>api('/training',{method:'POST',csrf:user.csrf,body:{kind,title:str(f,'title'),note:str(f,'note'),player_ref:str(f,'player_ref'),match_id:str(f,'match_id'),minute:minute===''?null:Number(minute)}}),'Запись сохранена');if(ok){setCreating(false);data.refresh()}}
  async function toggle(item:Item){if(await a.run(()=>api('/training/'+item.id,{method:'PATCH',csrf:user.csrf,body:{completed:!item.completed}})))data.refresh()}
  async function remove(item:Item){if(window.confirm('Удалить эту личную запись?')&&await a.run(()=>api('/training/'+item.id,{method:'DELETE',csrf:user.csrf}),'Запись удалена'))data.refresh()}
  const items=data.data.filter(x=>filter==='all'||x.kind===filter);
  return <><Hero crumb="Тренерская" title="Мои тренировки" description="Личные заметки по матчам и цели. Никто, кроме владельца аккаунта, их не видит." action={<button className={s.btn} onClick={()=>setCreating(v=>!v)}>{creating?'Закрыть':'Новая запись'}</button>}/>
    <div className={s.filterTabs}>{([['all','Все'],['goal','Цели'],['note','Заметки']] as const).map(([id,label])=><button key={id} className={id===filter?s.btn:s.secondary} onClick={()=>setFilter(id)}>{label}</button>)}</div>
    <Message error={data.error||a.error} success={a.success}/>
    {creating&&<form onSubmit={save} className={s.panel+' '+s.formPanel+' '+s.fields}><h2>Новая запись</h2><div className={s.formGrid}>
      <Field label="Тип"><select value={kind} onChange={e=>setKind(e.target.value as 'goal'|'note')}><option value="goal">Цель тренировки</option><option value="note">Заметка</option></select></Field>
      <Field label="Заголовок"><input name="title" required minLength={2} maxLength={100} placeholder="Улучшить фарм на миде"/></Field>
      <Field label="Игровой профиль"><input name="player_ref" maxLength={80} defaultValue={draft.player_ref} placeholder="Raven#RU1 · RU"/></Field>
      <Field label="Матч (необязательно)"><input name="match_id" maxLength={100} defaultValue={draft.match_id} placeholder="ID матча"/></Field>
      <Field label="Минута (необязательно)"><input name="minute" type="number" min={0} max={180} placeholder="15"/></Field>
      <div className={s.wide}><Field label="Описание"><textarea name="note" maxLength={2000} placeholder="Что заметил и над чем поработать на следующей тренировке?"/></Field></div>
      </div><FormActions busy={a.busy} submit="Сохранить запись" onCancel={()=>setCreating(false)}/></form>}
    {data.loading?<Empty>Загружаем записи…</Empty>:items.length===0?<Empty>Пока нет заметок и целей.</Empty>:<div className={s.teamsGrid}>{items.map(x=><article className={s.panel} key={x.id}><div className={s.formTitle}><h2>{x.title}</h2><span className={s.status} data-status={x.completed?'completed':'pending'}>{x.kind==='note'?'Заметка':x.completed?'Выполнена':'Цель'}</span></div><p className={s.note}>{dateLabel(x.created_at)}{x.player_ref?' · '+x.player_ref:''}{x.minute!==null?' · '+x.minute+' мин.':''}</p>{x.match_id&&<p className={s.note}>Матч {x.match_id}</p>}<p style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere',lineHeight:'1.5'}}>{x.note}</p><div className={s.actions}>{x.kind==='goal'&&<button className={s.btn} disabled={a.busy} onClick={()=>toggle(x)}>{x.completed?'Вернуть в работу':'Выполнено'}</button>}<button className={s.secondary} disabled={a.busy} onClick={()=>remove(x)}>Удалить</button></div></article>)}</div>}
  </>;
}
