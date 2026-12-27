import { useState,type FormEvent } from 'react';
import { api,useData,type Account } from './api';
import { Hero,Field,ServerSelect,Empty,Message,FormActions,useAction,formData,str } from './components';
import s from './platform.module.css';
import { ConfirmAction,type Confirmation } from './TeamPages';

type Link={id:string;game_name:string;tag_line:string;platform:string;source:'demo'|'manual'|'riot_lookup';verified:false;created_at:number};
const sourceLabel={demo:'Учебный профиль',manual:'Указано вручную',riot_lookup:'Публичный профиль найден'};

export function GameAccountsPage({user}:{user:Account}) {
  const data=useData<Link[]>('/game-accounts/me',[]),a=useAction();
  const [lookup,setLookup]=useState(true),[creating,setCreating]=useState(false),[confirm,setConfirm]=useState<Confirmation|null>(null);
  async function save(e:FormEvent<HTMLFormElement>){
    const f=formData(e);
    const raw=str(f,'riot_id').trim(),separator=raw.lastIndexOf('#');
    const name=separator>=0?raw.slice(0,separator).trim():'',tag=separator>=0?raw.slice(separator+1).trim():'';
    const ok=await a.run(async()=>{
      if(!name||!tag||name.includes('#'))throw new Error('Введите Riot ID в формате Никнейм#тег.');
      await api('/game-accounts',{method:'POST',csrf:user.csrf,body:{game_name:name,tag_line:tag,platform:str(f,'platform'),lookup}})
    },'Профиль сохранён');
    if(ok){setCreating(false);data.refresh()}
  }
  async function remove(link:Link){
    if(await a.run(()=>api('/game-accounts/'+link.id,{method:'DELETE',csrf:user.csrf}),'Ссылка удалена'))data.refresh()
  }
  function open(link:Link){
    sessionStorage.setItem('scrimops-profile-ref',JSON.stringify({name:link.game_name,tag:link.tag_line,platform:link.platform}));
    window.location.hash='#profile';
  }
  return <><Hero crumb="Аккаунт / Игровые профили" title="Мои игровые профили" description="Сохраняй ссылки на Riot ID для быстрого открытия статистики." action={<button className={s.btn} onClick={()=>setCreating(v=>!v)}>{creating?'Закрыть':'Добавить профиль'}</button>}/>
    <p className={s.note}>Сохранённая ссылка не является подтверждением владения аккаунтом Riot. Подтверждение потребует официальной авторизации Riot (RSO).</p>
    <Message error={a.error||data.error} success={a.success}/><ConfirmAction value={confirm} busy={a.busy} close={()=>setConfirm(null)}/>
    {creating&&<form className={s.panel+' '+s.formPanel+' '+s.fields} onSubmit={save}>
      <Field label="Riot ID"><input name="riot_id" placeholder="Raven#RU1" maxLength={105} required/></Field>
      <Field label="Сервер"><ServerSelect/></Field>
      <label className={s.inlineCheck}><input type="checkbox" checked={lookup} onChange={e=>setLookup(e.target.checked)}/> Проверить существование публичного профиля</label>
      <p className={s.note}>Без действующего ключа Riot сохрани ссылку вручную. В деморежиме доступны учебные профили.</p>
      <FormActions busy={a.busy} submit="Сохранить профиль" onCancel={()=>setCreating(false)}/>
    </form>}
    {data.loading?<Empty>Загрузка профилей…</Empty>:data.data.length? <section className={s.teamsGrid}>{data.data.map(link=><article className={s.panel} key={link.id}><h2>{link.game_name}#{link.tag_line}</h2><p className={s.note}>{link.platform.toUpperCase()} · {sourceLabel[link.source]} · Владение не подтверждено</p><div className={s.actions}><button className={s.btn} onClick={()=>open(link)}>Открыть профиль</button><button className={s.secondary} disabled={a.busy} onClick={()=>setConfirm({title:`Отвязать ${link.game_name}#${link.tag_line}?`,description:"Удаляется только сохранённая ссылка в ScrimOps. Игровой аккаунт Riot не изменится.",submit:"Удалить ссылку",run:()=>remove(link)})}>Удалить ссылку</button></div></article>)}</section>:<Empty>Пока нет сохранённых игровых профилей.<button className={s.btn} onClick={()=>setCreating(true)}>Добавить Riot ID</button></Empty>}
  </>;
}
