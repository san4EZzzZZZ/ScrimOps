import { useState,type FormEvent } from 'react';
import { useData } from './api';
import { Hero,Field,ServerSelect,Empty,Message,formData,str } from './components';
import s from './platform.module.css';

export type BuildAssets={version?:string|null;items?:Record<string,{name:string}>};
type Stats={games:number;wins:number;win_rate:number;share:number};
type Builds={champion:string;platform:string;role:string;source:string;matches_analyzed:number;observations:number;
  items:(Stats&{item_id:number})[];sets:(Stats&{item_ids:number[]})[]};
function Item({id,assets}:{id:number;assets?:BuildAssets}) {
  const [failed,setFailed]=useState(false);
  const name=assets?.items?.[id]?.name||'Предмет '+id;
  return <span className={s.equipmentItem} title={name}>{assets?.version&&!failed?<img src={'https://ddragon.leagueoflegends.com/cdn/'+encodeURIComponent(assets.version)+'/img/item/'+id+'.png'} alt="" onError={()=>setFailed(true)}/>:<span>{id}</span>}<small>{name}</small></span>;
}
export function BuildsPage({assets}:{assets?:BuildAssets}) {
  const [query,setQuery]=useState({champion:'Ahri',platform:'ru',role:'ALL'});
  const data=useData<Builds|null>('/lol/champions/builds?'+new URLSearchParams(query),null);
  function apply(e:FormEvent<HTMLFormElement>){const f=formData(e);setQuery({champion:str(f,'champion').trim(),platform:str(f,'platform'),role:str(f,'role')})}
  const v=data.data;
  return <><Hero crumb="League of Legends / Чемпионы" title="Сборки чемпионов" description="Финальные наборы предметов в сохранённых рейтинговых соло-матчах." action={<a className={s.secondary} href="#tiers">Тир-лист</a>}/>
    <div className={s.catalog}>
      <section className={s.catalogList}>
      <Message error={data.error}/>
      {data.loading?<Empty>Загружаем наблюдения…</Empty>:!v||v.observations===0?<Empty>Недостаточно сохранённых матчей с этим чемпионом и ролью. Попробуй другой фильтр или демопрофиль Ahri.</Empty>:<>
        <div className={s.panel}><h2>{v.champion}</h2>
        {v.source==='demo'&&<span className={s.status} data-status="confirmed">ДЕМОДАННЫЕ</span>}
        <dl className={s.meta}><div><dt>Уникальные матчи</dt><dd>{v.matches_analyzed}</dd></div><div><dt>Наблюдения комплектов</dt><dd>{v.observations}</dd></div><div><dt>Предел выборки</dt><dd>{v.source==='demo'?'Учебная':'До 300 на источник'}</dd></div></dl>
          {v.observations<30&&<p className={s.note}>Небольшая выборка: показатели описательные, а не рекомендации. Нельзя считать набор оптимальным.</p>}
          <p className={s.note}>Учитываются предметы в конце игры, без тринкета. Порядок покупки по этому набору определить нельзя.</p></div>
        <div className={s.section}><h2>Наборы предметов</h2>{v.sets.map((r,i)=><article key={r.item_ids.join('-')} className={s.buildRow}><div><strong>Набор {i+1}</strong><div className={s.equipment}>{r.item_ids.map(id=><Item id={id} key={id} assets={assets}/>)}</div></div><dl className={s.buildMetrics}><div><dt>Игры</dt><dd>{r.games}</dd></div><div><dt>Доля</dt><dd>{r.share}%</dd></div><div><dt>Винрейт</dt><dd>{r.win_rate}%</dd></div></dl></article>)}</div>
        <div className={s.section}><h2>Частота отдельных предметов</h2>{v.items.map(r=><article className={s.buildRow} key={r.item_id}><Item id={r.item_id} assets={assets}/><dl className={s.buildMetrics}><div><dt>Игры</dt><dd>{r.games}</dd></div><div><dt>Доля</dt><dd>{r.share}%</dd></div><div><dt>Винрейт</dt><dd>{r.win_rate}%</dd></div></dl></article>)}</div>
      </>}
      </section>
      <aside className={s.filters}><h2>Фильтры</h2><form className={s.fields} onSubmit={apply}>
        <Field label="Чемпион (имя Riot)"><input name="champion" required maxLength={40} defaultValue={query.champion} placeholder="Ahri"/></Field>
        <Field label="Сервер"><select name="platform" defaultValue={query.platform}>{['ru','euw','eune','tr','na','br','lan','las','kr','jp','oce','sg','ph','tw','th','vn'].map(v=><option key={v} value={v}>{v.toUpperCase()}</option>)}</select></Field>
        <Field label="Роль"><select name="role" defaultValue={query.role}><option value="ALL">Любая</option><option value="TOP">Топ</option><option value="JUNGLE">Лес</option><option value="MIDDLE">Мид</option><option value="BOTTOM">Керри</option><option value="UTILITY">Поддержка</option></select></Field>
        <button type="submit" className={s.btn}>Показать сборки</button></form></aside>
    </div>
  </>;
}
