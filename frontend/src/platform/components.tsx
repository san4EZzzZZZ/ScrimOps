import { useState, type ReactNode, type FormEvent } from 'react';
import { POSITIONS, SERVERS, STATUS, type Position, type Team } from './api';
import s from './platform.module.css';

export function useAction() {
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[success,setSuccess]=useState('');
  async function run(task:()=>Promise<unknown>, message='') {
    if(busy)return false;
    setBusy(true);setError('');setSuccess('');
    try {await task();setSuccess(message);return true;}catch(e){setError(e instanceof Error?e.message:'Не удалось выполнить действие');return false;}finally{setBusy(false)}
  }
  return {busy,error,success,run,clear:()=>{setError('');setSuccess('')}};
}
export type Action = ReturnType<typeof useAction>;
export function Message({error,success}:{error?:string;success?:string}) {
  return <>{error && <p className={s.error} role="alert">{error}</p>}{success && <p className={s.success} role="status">{success}</p>}</>;
}
export function Hero({crumb,title,description,action}:{crumb:string;title:string;description?:string;action?:ReactNode}) {
  return <><p className={s.crumb}>{crumb}</p><div className={s.hero}><div><h1>{title}</h1>{description&&<p>{description}</p>}</div>{action}</div></>;
}
export function Empty({children}:{children:ReactNode}){return <div className={s.empty}>{children}</div>}
export function Field({label,children,note}:{label:string;children:ReactNode;note?:string}) {
  return <label className={s.field}>{label}{children}{note&&<small>{note}</small>}</label>;
}
export function ServerSelect({name='platform',value,all=false,onChange}:{name?:string;value?:string;all?:boolean;onChange?:(v:string)=>void}) {
  return <select name={name} value={value} defaultValue={value===undefined?'ru':undefined} onChange={onChange?e=>onChange(e.target.value):undefined}>{all&&<option value="">Все регионы</option>}{SERVERS.map(v=><option key={v} value={v}>{v.toUpperCase()}</option>)}</select>
}
export function PositionSelect({name='position',value,all=false,positions=Object.keys(POSITIONS) as Position[],onChange}:{name?:string;value?:string;all?:boolean;positions?:Position[];onChange?:(v:string)=>void}) {
  return <select name={name} value={value} defaultValue={value===undefined?(positions[0]||''):undefined} onChange={onChange?e=>onChange(e.target.value):undefined}>{all&&<option value="">Любая</option>}{positions.map(v=><option key={v} value={v}>{POSITIONS[v]}</option>)}</select>
}
export function TeamSelect({teams,name='team_id',value,onChange,placeholder='Выберите команду'}:{teams:Team[];name?:string;value?:string;onChange?:(v:string)=>void;placeholder?:string}) {
  return <select name={name} required value={value} defaultValue={value===undefined?'':undefined} onChange={onChange?e=>onChange(e.target.value):undefined}><option value="" disabled>{placeholder}</option>{teams.map(t=><option key={t.id} value={t.id}>{t.name} · {t.platform.toUpperCase()}</option>)}</select>;
}
export function Tabs({active,items}:{active:string;items:{id:string;title:string}[]}) {
  return <nav className={s.tabs} aria-label="Разделы">{items.map(x=><a key={x.id} href={'#'+x.id} aria-current={active===x.id?'page':undefined}>{x.title}</a>)}</nav>;
}
export function Status({value}:{value:string}){return <span className={s.status} data-status={value}>{STATUS[value]||value}</span>}
export function Identity({name}:{name:string}){return <span className={s.identity}><span className={s.emblem} aria-hidden="true">{name.slice(0,2).toUpperCase()}</span>{name}</span>}
type Row={id:string;name:string;identity?:ReactNode;values:ReactNode[];action?:ReactNode}
export function DataRows({columns,rows,empty='Пока здесь ничего нет.',nameColumn='Название'}:{columns:string[];rows:Row[];empty?:string;nameColumn?:string}) {
  if(rows.length===0)return <Empty>{empty}</Empty>;
  return <>
    <div className={s.tableWrap}><table className={s.table}><thead><tr><th>{nameColumn}</th>{columns.map(c=><th key={c}>{c}</th>)}{rows.some(r=>r.action)&&<th>Действие</th>}</tr></thead><tbody>{rows.map(row=><tr key={row.id}><td>{row.identity||<Identity name={row.name}/>}</td>{row.values.map((v,i)=><td key={i}>{v}</td>)}{rows.some(r=>r.action)&&<td>{row.action}</td>}</tr>)}</tbody></table></div>
    <div className={s.mobileRows}>{rows.map(row=><article key={row.id} className={s.mobileRow}>{row.identity||<Identity name={row.name}/>}<dl>{row.values.map((v,i)=><div key={columns[i]} style={{display:'contents'}}><dt>{columns[i]}</dt><dd>{v}</dd></div>)}</dl>{row.action&&<div className={s.rowActions}>{row.action}</div>}</article>)}</div>
  </>;
}
export function FormActions({busy,submit='Сохранить',onCancel}:{busy:boolean;submit?:string;onCancel?:()=>void}) {
  return <div className={s.actions}><button type="submit" className={s.btn} disabled={busy}>{busy?'Сохраняем…':submit}</button>{onCancel&&<button className={s.secondary} type="button" onClick={onCancel}>Отмена</button>}</div>;
}
export function formData(e:FormEvent<HTMLFormElement>){e.preventDefault();return new FormData(e.currentTarget);}
export const str=(f:FormData,key:string)=>String(f.get(key)||'');
export const localDate=(offset=120)=>{const d=new Date(Date.now()+offset*60000);return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16);};
export function isoDate(value:string){const d=new Date(value); if(!Number.isFinite(d.getTime()))throw new Error('Выберите дату и время');return d.toISOString();}
export const statusStyle=s;
