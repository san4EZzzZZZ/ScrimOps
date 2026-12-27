import { useState,type FormEvent } from 'react';
import { api,useData,dateLabel,teamRole,type Account,type Team } from './api';
import { Hero,Empty,Field,Message,FormActions,TeamSelect,useAction,formData,str,isoDate } from './components';
import s from './platform.module.css';

type Task={id:string;title:string;note:string;match_ref:string;assignee_id:string|null;assignee:string|null;author:string;due_at:number|null;completed:boolean;created_at:number};
function initialTeam(){try{const v=sessionStorage.getItem('scrimops-team-training')||'';sessionStorage.removeItem('scrimops-team-training');return v}catch{return ''}}
export function TeamTrainingPage({user}:{user:Account}) {
  const [selected,setSelected]=useState(initialTeam),[creating,setCreating]=useState(false);
  const mine=useData<Team[]>('/teams/me',[],12000);const team=mine.data.find(t=>t.id===selected)||mine.data[0];
  const data=useData<Task[]>(team?'/teams/'+team.id+'/training':null,[],12000);
  const a=useAction(),role=team?teamRole(team,user.id):undefined;
  const mentor=role==='captain'||role==='coach';
  async function create(e:FormEvent<HTMLFormElement>){const f=formData(e);if(!team)return;
    if(await a.run(()=>api('/teams/'+team.id+'/training',{method:'POST',csrf:user.csrf,body:{title:str(f,'title'),note:str(f,'note'),match_ref:str(f,'match_ref'),assignee_id:str(f,'assignee_id')||null,due_at:str(f,'due_at')?isoDate(str(f,'due_at')):null}}),'Задача создана')){setCreating(false);data.refresh()}}
  async function toggle(t:Task){if(team&&await a.run(()=>api('/teams/'+team.id+'/training/'+t.id,{method:'PATCH',csrf:user.csrf,body:{completed:!t.completed}})))data.refresh()}
  async function remove(t:Task){if(team&&window.confirm('Удалить тренировочную задачу?')&&await a.run(()=>api('/teams/'+team.id+'/training/'+t.id,{method:'DELETE',csrf:user.csrf}),'Задача удалена'))data.refresh()}
  return <><Hero crumb="Тренерская / Команда" title="Тренировки команды" description="Капитан и тренер ставят задачи, участники отмечают выполнение." action={mentor?<button className={s.btn} onClick={()=>setCreating(v=>!v)}>{creating?'Закрыть':'Создать задачу'}</button>:undefined}/>
    <Message error={mine.error||data.error||a.error} success={a.success}/>
    {mine.loading?<Empty>Загружаем команды…</Empty>:!team?<Empty>Сначала вступи в команду или создай свою.<a className={s.btn} href="#my-teams">Мои команды</a></Empty>:<>
      <section className={s.formPanel}><Field label="Команда"><TeamSelect teams={mine.data} value={team.id} onChange={id=>{setSelected(id);setCreating(false);a.clear()}}/></Field></section>
      {creating&&mentor&&<form className={s.panel+' '+s.fields+' '+s.formPanel} onSubmit={create}><h2>Тренировочная задача</h2>
      <div className={s.formGrid}><div className={s.wide}><Field label="Название"><input name="title" required minLength={2} maxLength={100} placeholder="Отработать выход к дракону"/></Field></div>
        <Field label="Исполнитель"><select name="assignee_id" defaultValue=""><option value="">Вся команда</option>{team.roster.map(m=><option key={m.user.id} value={m.user.id}>{m.user.handle}</option>)}</select></Field>
        <Field label="Срок (необязательно)"><input name="due_at" type="datetime-local"/></Field>
        <div className={s.wide}><Field label="Матч (необязательно)"><input name="match_ref" maxLength={100} placeholder="ID или ссылка на матч"/></Field></div>
        <div className={s.wide}><Field label="Задача"><textarea name="note" maxLength={2000} placeholder="Что нужно отработать, критерий выполнения"/></Field></div>
      </div><FormActions busy={a.busy} submit="Поставить задачу" onCancel={()=>setCreating(false)}/></form>}
      {data.loading?<Empty>Загрузка задач…</Empty>:data.data.length===0?<Empty>Пока нет тренировочных задач.</Empty>:<div className={s.teamsGrid}>{data.data.map(t=><article className={s.panel} key={t.id}><div className={s.formTitle}><h2>{t.title}</h2><span className={s.status} data-status={t.completed?'completed':'pending'}>{t.completed?'Выполнена':'В работе'}</span></div><p className={s.note}>Автор: {t.author} · {t.assignee||'Вся команда'}{t.due_at?' · До '+dateLabel(t.due_at):''}</p>{t.match_ref&&<p className={s.note}>Матч: {t.match_ref}</p>}<p style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere',lineHeight:'1.5'}}>{t.note}</p><div className={s.actions}>{(mentor||t.assignee_id===user.id)&&<button className={s.btn} disabled={a.busy} onClick={()=>toggle(t)}>{t.completed?'Вернуть в работу':'Выполнено'}</button>}{mentor&&<button className={s.secondary} disabled={a.busy} onClick={()=>remove(t)}>Удалить</button>}</div></article>)}</div>}
    </>}
  </>;
}
