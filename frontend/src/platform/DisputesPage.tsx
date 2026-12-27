import { useState,type FormEvent } from 'react';
import { api,useData,dateLabel,type Account,type Scrim } from './api';
import { Hero,Empty,Field,Status,Message,FormActions,useAction,formData,str } from './components';
import s from './platform.module.css';
import { DisputePanel } from './DisputePanel';

export function DisputesPage({user}:{user:Account}) {
  const [closed,setClosed]=useState(false),[selected,setSelected]=useState('');const data=useData<Scrim[]>(user.is_admin?'/admin/disputes?closed='+closed:null,[],12000),a=useAction();
  if(!user.is_admin)return <><Hero crumb="Аккаунт" title="Доступ закрыт"/><Empty>Решения по спорам принимает оператор системы.</Empty></>;
  async function resolve(e:FormEvent<HTMLFormElement>,id:string){const f=formData(e);if(await a.run(()=>api('/admin/disputes/'+id+'/resolve',{method:'POST',csrf:user.csrf,body:{score_a:Number(f.get('a')),score_b:Number(f.get('b')),reason:str(f,'reason')}}),'Спор разрешён'))data.refresh()}
  return <><Hero crumb="Администрирование" title="Споры по скримам" description="Рассмотри оба отчёта капитанов и зафиксируй обоснованное решение."/>
    <div className={s.filterTabs}><button className={!closed?s.btn:s.secondary} onClick={()=>{setClosed(false);setSelected('')}}>Открытые споры</button><button className={closed?s.btn:s.secondary} onClick={()=>{setClosed(true);setSelected('')}}>Архив решений</button></div><Message error={a.error||data.error} success={a.success}/>
    {data.loading?<Empty>Загрузка…</Empty>:data.data.length===0?<Empty>{closed?'Решённых споров нет.':'Открытых споров нет.'}</Empty>:data.data.map(t=><article className={s.panel+' '+s.section} key={t.id}>
      <div className={s.formTitle}><h2>{t.team_a.name} · {t.team_b.name}</h2><Status value={t.status}/></div>
      <p className={s.note}>{dateLabel(t.starts_at)} · BO{t.best_of}</p>
      <h3>Отчёты (счёт в порядке команд выше)</h3>{t.reports.map(r=><p className={s.note} key={r.team_id}>{r.team_id===t.team_a.id?t.team_a.name:t.team_b.name}: {r.wins_a} : {r.wins_b}{r.note?' · '+r.note:''}</p>)}
      <button className={s.secondary} onClick={()=>setSelected(v=>v===t.id?'':t.id)}>{selected===t.id?'Скрыть материалы':'Материалы спора'}</button>{selected===t.id&&<DisputePanel id={t.id} user={user} operator/>}{closed&&t.resolution&&<div className={s.success}>Решение: {t.resolution.score_a}:{t.resolution.score_b} · {t.resolution.reason}</div>}{!closed&&<form className={s.fields} onSubmit={e=>resolve(e,t.id)}><div className={s.formGrid}><Field label={'Победы '+t.team_a.name}><input name="a" type="number" min={0} max={Math.floor(t.best_of/2)+1} required/></Field>
      <Field label={'Победы '+t.team_b.name}><input name="b" type="number" min={0} max={Math.floor(t.best_of/2)+1} required/></Field><div className={s.wide}><Field label="Обоснование решения"><textarea name="reason" minLength={8} maxLength={1000} required/></Field></div></div>
      <FormActions busy={a.busy} submit="Разрешить спор"/></form>}
    </article>)}
  </>;
}
