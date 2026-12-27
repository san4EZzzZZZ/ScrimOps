import { useState,useEffect,type FormEvent } from 'react';
import { useData,SERVERS } from './api';
import { Hero,Field,Empty,Message,formData,str } from './components';
import s from './platform.module.css';

export type BuildAssets={version?:string|null;items?:Record<string,{name:string}>;champions?:Record<string,string>;runes?:Record<string,{name:string;icon?:string}>;spells?:Record<string,{name:string;image?:{full:string}}>};
type Stats={games:number;wins:number;win_rate:number;share:number};
type Builds={champion:string;platform:string;role:string;source:string;matches_analyzed:number;observations:number;rune_observations:number;spell_observations:number;patch:string;available_patches:string[];
  items:(Stats&{item_id:number})[];sets:(Stats&{item_ids:number[]})[];runes:(Stats&{primary_style:number;secondary_style:number;primary_ids:number[];secondary_ids:number[];stat_ids:number[]})[];spells:(Stats&{spell_ids:number[]})[]};
const defaults={champion:'Ahri',platform:'ru',role:'ALL',patch:'auto'};
function initial(){try{const raw=sessionStorage.getItem('scrimops-build-query');sessionStorage.removeItem('scrimops-build-query');if(!raw)return defaults;const x=JSON.parse(raw);return {champion:typeof x.champion==='string'&&x.champion.length<=40?x.champion:defaults.champion,platform:SERVERS.includes(x.platform)?x.platform:'ru',role:['ALL','TOP','JUNGLE','MIDDLE','BOTTOM','UTILITY'].includes(x.role)?x.role:'ALL',patch:typeof x.patch==='string'&&/^(auto|unknown|DEMO|[0-9]{1,4}[.][0-9]{1,4})$/.test(x.patch)?x.patch:'auto'}}catch{return defaults}}
function Item({id,assets,kind='item'}:{id:number;assets?:BuildAssets;kind?:'item'|'rune'|'spell'}) {
  const [failed,setFailed]=useState(false);useEffect(()=>setFailed(false),[id,assets?.version]);const info=kind==='rune'?assets?.runes?.[id]:kind==='spell'?assets?.spells?.[id]:assets?.items?.[id];
  const name=info?.name||(kind==='rune'?'Руна ':kind==='spell'?'Заклинание ':'Предмет ')+id;
  const url=assets?.version&&(kind==='rune'?(assets.runes?.[id]?.icon?'https://ddragon.leagueoflegends.com/cdn/img/'+assets.runes[id].icon:null):kind==='spell'?(assets.spells?.[id]?.image?.full?'https://ddragon.leagueoflegends.com/cdn/'+encodeURIComponent(assets.version)+'/img/spell/'+assets.spells[id].image?.full:null):'https://ddragon.leagueoflegends.com/cdn/'+encodeURIComponent(assets.version)+'/img/item/'+id+'.png');
  return <span className={s.equipmentItem} title={name}>{url&&!failed?<img src={url} alt="" onError={()=>setFailed(true)}/>:<span>{id}</span>}<small>{name}</small></span>;
}
function Metrics({r}:{r:Stats}){return <dl className={s.buildMetrics}><div><dt>Игры</dt><dd>{r.games}</dd></div><div><dt>Доля</dt><dd>{r.share}%</dd></div><div><dt>Винрейт</dt><dd>{r.win_rate}%</dd></div></dl>}
const labelPatch=(p:string)=>p==='DEMO'?'Учебный':p==='unknown'?'Неизвестный':p;
export function BuildsPage({assets}:{assets?:BuildAssets}) {
  const [query,setQuery]=useState(initial);
  const data=useData<Builds|null>('/lol/champions/builds?'+new URLSearchParams(query),null);
  function apply(e:FormEvent<HTMLFormElement>){const f=formData(e);setQuery({champion:str(f,'champion').trim(),platform:str(f,'platform'),role:str(f,'role'),patch:str(f,'patch')})}
  const v=data.data;const [historical,setHistorical]=useState<BuildAssets|null>(null);
  useEffect(()=>{const patch=v?.patch;if(!patch||!/^\d+[.]\d+$/.test(patch)||assets?.version?.startsWith(patch+'.')){setHistorical(null);return}const c=new AbortController();setHistorical(null);async function load(){try{const get=async(url:string)=>{const r=await fetch(url,{signal:c.signal});if(!r.ok)throw Error('assets');return r.json()};const root='https://ddragon.leagueoflegends.com';const versions=await get(root+'/api/versions.json');const version=Array.isArray(versions)?versions.find((x:unknown)=>typeof x==='string'&&x.startsWith(patch+'.')):null;if(!version||c.signal.aborted)return;const base=`${root}/cdn/${version}/data/ru_RU`;const [items,runes,spells]=await Promise.allSettled([get(base+'/item.json'),get(base+'/runesReforged.json'),get(base+'/summoner.json')]);if(!c.signal.aborted)setHistorical({version,items:items.status==='fulfilled'?items.value.data:{},runes:runes.status==='fulfilled'&&Array.isArray(runes.value)?Object.fromEntries(runes.value.flatMap((t:any)=>[t,...t.slots.flatMap((x:any)=>x.runes)]).map((r:any)=>[r.id,r])):{},spells:spells.status==='fulfilled'?Object.fromEntries(Object.values(spells.value.data).map((sp:any)=>[sp.key,sp])):{}})}catch{/* Fallback safely to IDs when official assets are unavailable. */}}void load();return()=>c.abort()},[v?.patch,assets?.version]);
  const patchAssets=v?.patch==='DEMO'||assets?.version?.startsWith((v?.patch||'')+'.')?assets:historical?.version?.startsWith((v?.patch||'')+'.')?historical||undefined:undefined;
  const suggested=[...new Set(['Ahri','Lux','Ekko','Nami','Ornn',...Object.values(assets?.champions||{})])].sort();
  const options=[...new Set([...(v?.available_patches||[]),...(query.patch==='auto'?[]:[query.patch])])];
  return <><Hero crumb="League of Legends / Чемпионы" title="Сборки чемпионов" description="Наблюдаемые наборы предметов, рун и заклинаний сохранённых рейтинговых соло-матчей одного патча." action={<a className={s.secondary} href="#tiers">Тир-лист</a>}/>
    <div className={s.catalog}>
      <section className={s.catalogList}>
      <Message error={data.error}/>
      {data.loading?<Empty>Загружаем наблюдения…</Empty>:!v?<Empty>Статистика пока недоступна.</Empty>:<>
        <div className={s.panel}><h2>{v.champion}</h2>
        {v.source==='demo'&&<span className={s.status} data-status="confirmed">ДЕМОДАННЫЕ</span>}
        <dl className={s.meta}><div><dt>Патч выборки</dt><dd>{labelPatch(v.patch)}</dd></div><div><dt>Уникальные матчи с предметами</dt><dd>{v.matches_analyzed}</dd></div><div><dt>Наблюдения комплектов</dt><dd>{v.observations}</dd></div></dl>
          {v.observations<100&&<p className={s.note}>Небольшая выборка: показатели описательные, а не рекомендации. Нельзя считать набор оптимальным.</p>}
          <p className={s.note}>До 300 матчей на источник за последние 30 дней; патчи не смешиваются. Предметы в конце игры без тринкета, не порядок покупок. {!patchAssets&&v.patch!=='DEMO'?'Изображения соответствующего патча недоступны; показаны идентификаторы.':''}</p></div>
        {v.observations===0?<Empty>Недостаточно сохранённых матчей с этим чемпионом и ролью. Попробуй другой фильтр.</Empty>:<>
        <div className={s.section}><h2>Наборы предметов</h2>{v.sets.map((r,i)=><article key={r.item_ids.join('-')} className={s.buildRow}><div><strong>Набор {i+1}</strong><div className={s.equipment}>{r.item_ids.map(id=><Item id={id} key={id} assets={patchAssets}/>)}</div></div><Metrics r={r}/></article>)}</div>
        <div className={s.section}><h2>Частота отдельных предметов</h2>{v.items.map(r=><article className={s.buildRow} key={r.item_id}><Item id={r.item_id} assets={patchAssets}/><Metrics r={r}/></article>)}</div></>}
        <div className={s.section}><h2>Руны</h2><p className={s.note}>Полных наборов рун: {v.rune_observations??0}. Доля считается только среди матчей с известными рунами.</p>{v.runes?.length?v.runes.map((r,i)=><article className={s.buildRow} key={i}><div><strong>Набор рун {i+1}</strong><div className={s.equipment}><Item id={r.primary_style} kind="rune" assets={patchAssets}/>{r.primary_ids.map((id,j)=><Item key={j} id={id} kind="rune" assets={patchAssets}/>)}</div><div className={s.equipment}><Item id={r.secondary_style} kind="rune" assets={patchAssets}/>{r.secondary_ids.map((id,j)=><Item key={j} id={id} kind="rune" assets={patchAssets}/>)}</div><p className={s.note}>Осколки: {r.stat_ids.join(' / ')}</p></div><Metrics r={r}/></article>):<Empty>Нет полных данных по рунам.</Empty>}</div>
        <div className={s.section}><h2>Заклинания призывателя</h2><p className={s.note}>Наблюдений: {v.spell_observations??0}.</p>{v.spells?.length?v.spells.map(r=><article className={s.buildRow} key={r.spell_ids.join('-')}><div className={s.equipment}>{r.spell_ids.map(id=><Item key={id} id={id} kind="spell" assets={patchAssets}/>)}</div><Metrics r={r}/></article>):<Empty>Нет сохранённых пар заклинаний.</Empty>}</div>
        <div className={s.section}><h2>Стартовый закуп и core build</h2><Empty>Для последовательности покупок нужны события таймлайна. Финальный инвентарь не позволяет достоверно восстановить порядок; эти наблюдения появятся после обработки таймлайнов.</Empty></div>
      </>}
      </section>
      <aside className={s.filters}><h2>Фильтры</h2><form key={JSON.stringify(query)} className={s.fields} onSubmit={apply}>
        <Field label="Чемпион (имя Riot)"><input name="champion" list="build-champions" required maxLength={40} defaultValue={query.champion} placeholder="Ahri"/><datalist id="build-champions">{suggested.map(n=><option key={n} value={n}/>)}</datalist></Field>
        <Field label="Сервер"><select name="platform" defaultValue={query.platform}>{SERVERS.map(v=><option key={v} value={v}>{v.toUpperCase()}</option>)}</select></Field>
        <Field label="Роль"><select name="role" defaultValue={query.role}><option value="ALL">Любая</option><option value="TOP">Топ</option><option value="JUNGLE">Лес</option><option value="MIDDLE">Мид</option><option value="BOTTOM">Керри</option><option value="UTILITY">Поддержка</option></select></Field>
        <Field label="Патч"><select name="patch" defaultValue={query.patch}><option value="auto">Последний сохранённый</option>{options.map(p=><option key={p} value={p}>{labelPatch(p)}</option>)}</select></Field>
        <button type="submit" className={s.btn}>Показать сборки</button><button type="button" className={s.secondary} onClick={()=>setQuery({...defaults})}>Сбросить</button></form></aside>
    </div>
  </>;
}
