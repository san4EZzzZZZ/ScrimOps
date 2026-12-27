import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import './style.css';
import { GuestHome, SiteFrame } from './guest/GuestHome';
import { isPlatformView } from './platform/routes';
const PlatformApp=React.lazy(()=>import('./platform/PlatformApp').then(module=>({default:module.PlatformApp})));
import { useAuth } from './platform/api';
import profileStyles from './platform/profile.module.css';
import { MatchTimeline } from './platform/MatchTimeline';
import platformStyles from './platform/platform.module.css';
import { Hero, Field, DataRows, Empty, Message } from './platform/components';

const servers = [['ru','RU · Россия'],['euw','EUW · Западная Европа'],['eune','EUNE · Восточная Европа'],['tr','TR · Турция'],['na','NA · Северная Америка'],['br','BR · Бразилия'],['lan','LAN · Латинская Америка (север)'],['las','LAS · Латинская Америка (юг)'],['kr','KR · Корея'],['jp','JP · Япония'],['oce','OCE · Океания'],['sg','SG · Сингапур'],['ph','PH · Филиппины'],['tw','TW · Тайвань'],['th','TH · Таиланд'],['vn','VN · Вьетнам']];
const modes = {420:'Ранговая соло',440:'Ранговая гибкая',450:'ARAM',400:'Обычная',430:'Быстрая игра',490:'Быстрая игра',1700:'Арена'};
const n = (v) => Number(v || 0);
const avg = (v, count) => count ? (v / count).toFixed(1) : '—';
const pct = (v, count) => count ? Math.round(v / count * 100) : 0;
const duration = s => `${Math.floor(n(s)/60)}:${String(n(s)%60).padStart(2,'0')}`;
const dragon = 'https://ddragon.leagueoflegends.com';
function GameImage({src, alt, className, fallback = '?'}) {
 const [failed,setFailed] = useState(false);
 useEffect(()=>setFailed(false),[src]);
 return <span className={className}>{src && !failed ? <img src={src} alt={alt} onError={()=>setFailed(true)}/> : <span aria-label={alt}>{fallback}</span>}</span>;
}
function ChampionImage({champion, id, assets, large = false}) {
 const imageId = assets.champions[String(id)] || champion;
 const src = assets.version && imageId ? `${dragon}/cdn/${assets.version}/img/champion/${encodeURIComponent(imageId)}.png` : null;
 return <GameImage className={`champ-avatar${large?' large':''}`} src={src} alt={`Чемпион ${champion || 'неизвестен'}`} fallback={(champion||'?').slice(0,1)}/>;
}
function BuildIcons({player,assets}) {
 const spellByKey=assets.spells || {}; const runes=assets.runes || {};
 const styles=player.perks?.styles || [];
 const primary=styles.find(s=>s.description==='primaryStyle');
 const secondary=styles.find(s=>s.description==='subStyle');
 const runeIds=[primary?.selections?.[0]?.perk, secondary?.style].filter(Boolean);
 return <div className="build-icons"><div className="spell-stack">{(player.summoner_spells || []).map((id,i)=>{const spell=spellByKey[id];return <GameImage key={i} className="build-spell" alt={spell?.name || `Заклинание ${id || '—'}`} src={spell && assets.version ? `${dragon}/cdn/${assets.version}/img/spell/${spell.image.full}`:null} fallback="·"/>})}</div><div className="spell-stack">{runeIds.map(id=><GameImage key={id} className="build-rune" alt={runes[id]?.name || 'Руна'} src={runes[id]?.icon ? `${dragon}/cdn/img/${runes[id].icon}`:null} fallback="·"/>)}</div><div className="items">{(player.items || []).map((id,i)=>{const item=assets.items?.[id];return <span className="item-slot" title={id ? (item?.name || `Предмет ${id}`):'Пустой слот'} key={i}>{id && assets.version ? <GameImage className="item-image" alt={item?.name || `Предмет ${id}`} src={`${dragon}/cdn/${assets.version}/img/item/${id}.png`} fallback="?"/>:null}</span>})}</div></div>
}
function MatchDetails({match, assets}) {
 const participants=match.participants || []; const me=participants.find(p=>p.puuid===match.player_puuid); const teamIds=[...new Set(participants.map(p=>p.team_id))].sort((a,b)=>a===me?.team_id?-1:b===me?.team_id?1:a-b);
 if(!participants.length)return <div className="match-empty">Подробности матча недоступны. Обнови профиль.</div>;
 return <div className="scoreboard">{teamIds.map(teamId=>{const players=participants.filter(p=>p.team_id===teamId);return <section className="score-team" key={teamId}><div className={`score-title ${players[0]?.win?'score-win':'score-loss'}`}><strong>{players[0]?.win?'ПОБЕДА':'ПОРАЖЕНИЕ'} · {teamId===me?.team_id?'ТВОЯ КОМАНДА':'СОПЕРНИКИ'}</strong><span>{players.length} игроков</span></div><div className="score-scroll"><table><thead><tr><th>ИГРОК</th><th>K / D / A</th><th>CS</th><th>УРОН</th><th>СБОРКА</th></tr></thead><tbody>{players.map((p,index)=><tr key={p.puuid || index} className={p.puuid===match.player_puuid?'own-player':''}><td><div className="score-player"><div className="score-champ"><ChampionImage champion={p.champion} id={p.champion_id} assets={assets}/><small>{p.level ?? '—'}</small></div><div><strong>{p.game_name || 'Имя недоступно'}{p.tag_line && <span>#{p.tag_line}</span>}</strong><small>{p.champion || 'Чемпион'}</small></div></div></td><td><b>{p.kills ?? '—'} / {p.deaths ?? '—'} / {p.assists ?? '—'}</b></td><td>{p.cs ?? '—'}</td><td>{p.damage == null?'—':p.damage.toLocaleString('ru-RU')}</td><td><BuildIcons player={p} assets={assets}/></td></tr>)}</tbody></table></div><div className={profileStyles.mobileScore}>{players.map((p,index)=><details key={p.puuid||index} className={profileStyles.mobileScoreRow}><summary><span className={profileStyles.champ}><ChampionImage champion={p.champion} id={p.champion_id} assets={assets}/><span><strong>{p.game_name||'Игрок'}</strong><small>{p.tag_line?'#'+p.tag_line+' · ':''}{p.champion||'—'}</small></span></span><b>{p.kills??'—'} / {p.deaths??'—'} / {p.assists??'—'}</b></summary><dl><dt>CS</dt><dd>{p.cs??'—'}</dd><dt>Урон</dt><dd>{p.damage==null?'—':p.damage.toLocaleString('ru-RU')}</dd></dl><BuildIcons player={p} assets={assets}/></details>)}</div></section>})}<p className="score-note">Предметы и руны показаны такими, какими Riot вернул их по завершении матча.</p></div>
}
function Badge({children}){return <span className="badge">{children}</span>}
const roles=[['ALL','Все роли'],['TOP','Топ'],['JUNGLE','Лес'],['MIDDLE','Мид'],['BOTTOM','Бот'],['UTILITY','Поддержка']];
function TierList({assets}) {
 const [server,setServer]=useState('ru'),[role,setRole]=useState('ALL'),[data,setData]=useState(null),[error,setError]=useState(''),[loading,setLoading]=useState(true);
 const [collector,setCollector]=useState(null);
 useEffect(()=>{const controller=new AbortController();setLoading(true);setError('');setData(null);const load=()=>fetch(`/api/v1/lol/champions/tiers?platform=${server}&role=${role}`,{signal:controller.signal}).then(async response=>{const body=await response.json();if(!response.ok)throw new Error(body.detail || 'Не удалось загрузить тир-лист');setData(body);setError('')}).catch(e=>{if(e.name!=='AbortError')setError(e.message)}).finally(()=>{if(!controller.signal.aborted)setLoading(false)});load();const timer=setInterval(load,60000);return ()=>{controller.abort();clearInterval(timer)}},[server,role]);
 useEffect(()=>{const controller=new AbortController();const load=()=>fetch(`/api/v1/lol/collector/status?platform=${server}`,{signal:controller.signal}).then(r=>r.ok?r.json():null).then(setCollector).catch(e=>{if(e.name!=='AbortError')setCollector(null)});setCollector(null);load();const timer=setInterval(load,15000);return ()=>{controller.abort();clearInterval(timer)}},[server]);
 const states={target_reached:'Цель выборки достигнута',budget_wait:'Дневной бюджет исчерпан',queue_wait:'Ожидает активных игроков',demo:'Деморежим',starting:'Запускается',discovering_players:'Ищет игроков',collecting_matches:'Загружает матчи',rate_limited:'Пауза: лимит Riot',key_rejected:'Ключ отклонён',missing_key:'Ключ не указан',network_wait:'Ожидает сеть',riot_unavailable:'Riot API недоступен',error_wait:'Пауза после ошибки'};
 return <>
 <Hero crumb="League of Legends / Аналитика" title="Тир-лист чемпионов" description={data?.source==='demo'?'Демонстрационные данные: вымышленные матчи, не статистика Riot.':'Результаты рейтинговых соло-матчей, сохранённых в ScrimOps.'} action={<a className={platformStyles.secondary} href='#builds'>Сборки чемпионов</a>}/>
 <div className={platformStyles.catalog}><section className={platformStyles.catalogList}>
 <div className={platformStyles.panel} style={{marginBottom:20}}><strong>Сбор данных · {server.toUpperCase()}</strong><p className={platformStyles.note}>{states[collector?.state]||collector?.state||'Сборщик для сервера не запущен'}</p><p className={platformStyles.note}>{collector?.matches??0} матчей · {collector?.players??0} игроков найдено · {collector?.processed??0} обработано</p></div>
 <Message error={error}/>
 {loading?<Empty>Считаем статистику…</Empty>:<DataRows nameColumn="Чемпион" columns={['Роль','Тир','Win rate','Pick rate','Ban rate','Оценка','Игры']} empty="Пока нет подходящих матчей. Открой профили игроков на выбранном сервере." rows={(data?.tiers||[]).map(entry=>({id:`${entry.champion_id}-${entry.role}`,name:entry.champion,identity:<span className={platformStyles.identity}><ChampionImage champion={entry.champion} id={entry.champion_id} assets={assets}/>{entry.champion}</span>,values:[roles.find(r=>r[0]===entry.role)?.[1]||entry.role,entry.tier||'—',entry.win_rate+'%',entry.pick_rate+'%',entry.ban_rate==null?'—':entry.ban_rate+'%',entry.score,entry.games+(entry.games<(data?.min_games||30)?' · мало игр':'')]}))}/>}
 <div className={platformStyles.section}><details><summary>Как рассчитывается тир-лист?</summary><p className={platformStyles.note}>Последние 30 дней, Ranked Solo. Нижняя граница 95% интервала Уилсона для винрейта + 0,05 × частота выбора (до 20%) + 0,02 × частота банов (до 50%, если известны баны минимум 80% матчей). Баны известны для {data?.ban_sample??0} из {data?.matches_analyzed??0} матчей. Тиры присваиваются при 30 играх чемпиона и не менее 10 подходящих чемпионах на роли. Выборка неполная, может включать разные патчи и ранги.</p></details></div>
 </section><aside className={platformStyles.filters}><h2>Фильтры</h2><div className={platformStyles.fields}>
 <Field label="Сервер"><select value={server} onChange={e=>setServer(e.target.value)}>{servers.map(([v,label])=><option key={v} value={v}>{label}</option>)}</select></Field>
 <Field label="Роль"><select value={role} onChange={e=>setRole(e.target.value)}>{roles.map(([v,label])=><option key={v} value={v}>{label}</option>)}</select></Field>
 <button className={platformStyles.secondary} onClick={()=>{setServer('ru');setRole('ALL')}}>Сбросить</button></div></aside></div></>;
}
function Rank({rank,title}){let total=rank ? n(rank.wins)+n(rank.losses):0;let tier=rank?.tier?.toLowerCase();let src=/^(iron|bronze|silver|gold|platinum|emerald|diamond|master|grandmaster|challenger)$/.test(tier) ? `https://raw.communitydragon.org/latest/plugins/rcp-fe-lol-static-assets/global/default/ranked-emblem/emblem-${tier}.png` : null;return <div className="rank-card"><div className="card-label">{title}</div>{rank?<><div className="rank-row"><GameImage className="rank-emblem" src={src} alt={`Ранг ${rank.tier}`} fallback="—"/><div><strong>{rank.tier} {rank.rank}</strong><p>{rank.leaguePoints} LP</p></div></div><div className="rank-footer"><span>{rank.wins} побед · {rank.losses} поражений</span><b>{pct(rank.wins,total)}% WR</b></div><div className="bar"><i style={{width:`${pct(rank.wins,total)}%`}}/></div></>:<div className="unranked">Нет рейтинга</div>}</div>}
const roleNames={TOP:'Топ',JUNGLE:'Лес',MIDDLE:'Мид',BOTTOM:'Керри',UTILITY:'Поддержка'};
const rankNames={IRON:'Железо',BRONZE:'Бронза',SILVER:'Серебро',GOLD:'Золото',PLATINUM:'Платина',EMERALD:'Изумруд',DIAMOND:'Алмаз',MASTER:'Мастер',GRANDMASTER:'Грандмастер',CHALLENGER:'Претендент'};
const matchDate=m=>m.started_at?new Date(m.started_at).toLocaleString('ru-RU',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'}):'—';
function openTraining(profile,matchId,kind){sessionStorage.setItem("scrimops-training-draft",JSON.stringify({player_ref:profile.game_name+"#"+profile.tag_line+" · "+profile.platform.toUpperCase(),match_id:matchId||"",kind:kind||"goal"}));window.location.hash="#training"}
function NewMatchRow({g,assets,onNote,platform}) {
  const [opened,setOpened]=useState(false),[detailTab,setDetailTab]=useState('timeline');
  const result=<span className={profileStyles.result+(g.win?'':' '+profileStyles.loss)}>{g.win?'Победа':'Поражение'}</span>;
  const champ=<span className={profileStyles.champ}><ChampionImage champion={g.champion} id={g.champion_id} assets={assets}/>{g.champion||'Чемпион'}</span>;
  const kills=[g.kills,g.deaths,g.assists].map(v=>v??'—').join(' / ');
  const mode=modes[g.queue_id]||'Другой режим';
  return <details className={profileStyles.match} onToggle={e=>{if(e.currentTarget.open)setOpened(true)}}><summary>
    <div className={profileStyles.desktopMatch}>{champ}<span>{matchDate(g)}</span><span>{mode}</span><span>{roleNames[g.role]||'—'}</span>{result}<span>{kills} ›</span></div>
    <div className={profileStyles.mobileMatch}>{champ}<dl><dt>Дата</dt><dd>{matchDate(g)}</dd><dt>Режим</dt><dd>{mode}</dd><dt>Роль</dt><dd>{roleNames[g.role]||'—'}</dd><dt>Итог</dt><dd>{result}</dd><dt>K / D / A</dt><dd>{kills}</dd></dl></div>
  </summary>{opened&&<div className={profileStyles.detailBody}><div className={profileStyles.detailTabs} role="tablist" aria-label="Разбор матча"><button role="tab" aria-selected={detailTab==='timeline'} onClick={()=>setDetailTab('timeline')}>Ход матча</button><button role="tab" aria-selected={detailTab==='scoreboard'} onClick={()=>setDetailTab('scoreboard')}>Составы</button></div>
  <div hidden={detailTab!=='timeline'}><MatchTimeline matchId={g.id} platform={platform} puuid={g.player_puuid}/></div>
  {detailTab==='scoreboard'&&<MatchDetails match={g} assets={assets}/>}
  {onNote&&<button className={profileStyles.link} onClick={onNote}>Добавить личную заметку →</button>}</div>}</details>;
}
function ProfileView({profile,games,assets,loading,onRefresh,onNewSearch,historyStatus,onRetry,error,accountName}) {
  const [tab,setTab]=useState('overview'),[filter,setFilter]=useState('all');
  useEffect(()=>{setTab('overview');setFilter('all')},[profile.game_name,profile.tag_line,profile.platform]);
  const total=games.length,wins=games.filter(g=>g.win).length, sum=key=>games.reduce((a,g)=>a+n(g[key]),0),deaths=sum('deaths');
  const kda=total?(deaths?((sum('kills')+sum('assists'))/deaths).toFixed(1):'Без смертей'):'—';
  const rank=profile.ranks?.find(r=>r.queueType==='RANKED_SOLO_5x5');
  const roleCount=Object.entries(games.reduce((a,g)=>{if(g.role)a[g.role]=(a[g.role]||0)+1;return a},{})).sort((a,b)=>b[1]-a[1]);
  const champions=Object.values(games.reduce((a,g)=>{const key=g.champion||'Неизвестно';const c=a[key] ||= {name:key,id:g.champion_id,total:0,wins:0};c.total++;c.wins+=Boolean(g.win);return a},{})).sort((a,b)=>b.total-a.total);
  const displayed=tab==='overview'?games.slice(0,3):games.filter(g=>filter==='all'||(filter==='wins'?g.win:!g.win));
  const last=games.slice(0,20),previous=games.slice(20,40),percentage=arr=>arr.length?Math.round(arr.filter(g=>g.win).length/arr.length*100):0;
  return <SiteFrame accountName={accountName} active="players"><main className={profileStyles.page}>
    <p className={profileStyles.crumb}>Профиль игрока</p>
    <div className={profileStyles.header}><div className={profileStyles.player}><h1>{profile.game_name}#{profile.tag_line}</h1><p>{profile.platform.toUpperCase()} · {roleNames[roleCount[0]?.[0]]||'Роль не определена'} · обновлено {profile.updated_at?new Date(profile.updated_at).toLocaleString('ru-RU'):'недавно'}</p><span className={profileStyles.source}>{profile.source==='demo'?'ДЕМОДАННЫЕ':profile.from_cache?'ИЗ БАЗЫ':'ДАННЫЕ RIOT'}</span></div>
      <div className={profileStyles.actions}><button className={profileStyles.secondary} type="button" onClick={onNewSearch}>Новый поиск</button><button className={profileStyles.primary} type="button" disabled={loading} onClick={onRefresh}>{loading?'Обновляем…':'Обновить'}</button></div></div>
    {error&&<p className={profileStyles.error} role="alert">{error}</p>}
    <div className={profileStyles.tabs} role="tablist" aria-label="Профиль">{[['overview','Обзор'],['matches','Матчи'],['champions','Чемпионы'],['roles','Роли']].map(([value,label])=><button type="button" role="tab" key={value} aria-selected={tab===value} onClick={()=>setTab(value)}>{label}</button>)}</div>
    {tab==='overview'&&<dl className={profileStyles.metrics}><div><dt>Ранг</dt><dd>{rank?(rankNames[rank.tier]||rank.tier)+' '+(rank.rank||''):'Без ранга'}</dd></div><div><dt>Победы</dt><dd className={profileStyles.accent}>{wins} из {total}</dd></div><div><dt>KDA</dt><dd>{kda}</dd></div><div><dt>Основная роль</dt><dd>{roleNames[roleCount[0]?.[0]]||'—'}</dd></div></dl>}
    {(tab==='overview'||tab==='matches')&&<div className={tab==='overview'?profileStyles.overview:undefined}><section className={profileStyles.section}><h2>{tab==='overview'?'Последние матчи':'История матчей'}</h2>
      {tab==='matches'&&<div className={profileStyles.filters}>{[['all','Все'],['wins','Победы'],['losses','Поражения']].map(([v,l])=><button key={v} type="button" aria-pressed={filter===v} onClick={()=>setFilter(v)}>{l}</button>)}</div>}
      <div className={profileStyles.tableHead}><span>Чемпион</span><span>Дата</span><span>Режим</span><span>Роль</span><span>Итог</span><span>K / D / A</span></div>
      {displayed.length?displayed.map(g=><NewMatchRow key={g.id} g={g} assets={assets} platform={profile.platform} onNote={accountName?()=>openTraining(profile,g.id,"note"):undefined}/>):<p className={profileStyles.empty}>Матчи не найдены.</p>}
      <p className={profileStyles.note}>{historyStatus||'Загружено матчей: '+total}</p>{historyStatus.startsWith('Ошибка:')&&<button className={profileStyles.link} onClick={onRetry}>Продолжить загрузку</button>}
      {tab==='overview'&&<button className={profileStyles.link} onClick={()=>setTab('matches')}>Вся история матчей →</button>}
    </section>{tab==='overview'&&<aside className={profileStyles.winrate}><h2>Процент побед</h2><div className={profileStyles.rateLine}><span>Последние {last.length} игр</span><strong>{last.length?percentage(last)+'%':'—'}</strong></div><div className={profileStyles.track}><i style={{width:percentage(last)+'%'}}/></div>
      {games.length>=40?<><div className={profileStyles.rateLine}><span>Предыдущие 20 игр</span><strong>{percentage(previous)}%</strong></div><div className={profileStyles.track+' '+profileStyles.mutedTrack}><i style={{width:percentage(previous)+'%'}}/></div></>:<p className={profileStyles.note}>Для сравнения двух периодов нужно 40 матчей. Сейчас загружено {total}.</p>}
      <p className={profileStyles.note}>Фарм в минуту: {sum('duration_seconds')?(sum('cs')/(sum('duration_seconds')/60)).toFixed(1):'—'}</p><p className={profileStyles.note}>Средний урон: {total?Math.round(sum('damage')/total).toLocaleString('ru-RU'):'—'}</p>{accountName&&<button className={profileStyles.link} onClick={()=>openTraining(profile,null,"goal")}>Сохранить цель тренировки →</button>}</aside>}</div>}
    {tab==='champions'&&<section className={profileStyles.section}><h2>Чемпионы</h2><table className={profileStyles.breakdown}><thead><tr><th>Чемпион</th><th>Матчи</th><th>Победы</th><th>Винрейт</th></tr></thead><tbody>{champions.map(c=><tr key={c.name}><td><span className={profileStyles.champ}><ChampionImage champion={c.name} id={c.id} assets={assets}/>{c.name}</span></td><td>{c.total}</td><td>{c.wins}</td><td>{pct(c.wins,c.total)}%</td></tr>)}</tbody></table></section>}
    {tab==='roles'&&<section className={profileStyles.section}><h2>Распределение по ролям</h2><table className={profileStyles.breakdown}><thead><tr><th>Роль</th><th>Матчи</th><th>Победы</th><th>Винрейт</th></tr></thead><tbody>{roleCount.map(([r,count])=>{const roleWins=games.filter(g=>g.role===r&&g.win).length;return <tr key={r}><td>{roleNames[r]||r}</td><td>{count}</td><td>{roleWins}</td><td>{pct(roleWins,count)}%</td></tr>})}</tbody></table></section>}
  </main></SiteFrame>;
}
function getView(){const hash=window.location.hash.slice(1).split('?')[0];if(!hash)return 'profile';return hash==='profile'||hash==='tiers'||isPlatformView(hash)?hash:'not-found'}
function App(){const auth=useAuth();const [profile,setProfile]=useState(null),[error,setError]=useState(''),[loading,setLoading]=useState(false),[filter,setFilter]=useState('all'),[view,setView]=useState(getView);
 useEffect(() => {
   function syncView() {
     setView(getView());
   }
   window.addEventListener('hashchange', syncView);
   return () => window.removeEventListener('hashchange', syncView);
 }, []);
 const [history,setHistory]=useState([]),[historyStatus,setHistoryStatus]=useState(''),[historyRetry,setHistoryRetry]=useState(0);
 const [assets,setAssets]=useState({version:null,champions:{},items:{},spells:{},runes:{}});
 useEffect(()=>{if(!profile&&view!=='tiers'&&view!=='builds')return;let active=true;async function loadAssets(){try{const get=async path=>{const r=await fetch(path);if(!r.ok)throw Error();return r.json()};const versions=await get(`${dragon}/api/versions.json`);const version=versions[0];if(active)setAssets(v=>({...v,version}));const base=`${dragon}/cdn/${version}/data/ru_RU`;const [champions,items,spells,runes]=await Promise.allSettled([get(`${base}/champion.json`),get(`${base}/item.json`),get(`${base}/summoner.json`),get(`${base}/runesReforged.json`)]);if(active)setAssets({version,champions:champions.status==='fulfilled'?Object.fromEntries(Object.values(champions.value.data).map(c=>[c.key,c.id])):{},items:items.status==='fulfilled'?items.value.data:{},spells:spells.status==='fulfilled'?Object.fromEntries(Object.values(spells.value.data).map(s=>[s.key,s])):{},runes:runes.status==='fulfilled'?Object.fromEntries(runes.value.flatMap(s=>[s,...s.slots.flatMap(x=>x.runes)]).map(r=>[r.id,r])):{}})}catch{/* The page remains usable if artwork is unavailable. */}}loadAssets();return ()=>{active=false}},[view,Boolean(profile)]);
 async function search(name,tag,server,refresh=false){setError('');setLoading(true);if(!refresh)setProfile(null);setFilter('all');try{const res=await fetch(`/api/v1/lol/players/${encodeURIComponent(name)}/${encodeURIComponent(tag)}?platform=${server}&count=10${refresh?'&refresh=true':''}`);const data=await res.json().catch(()=>null);if(!res.ok || !data)throw new Error(typeof data?.detail==='string'?data.detail:'Проверь Riot ID и сервер или повтори поиск позже.');setProfile(data);if(refresh)setHistoryRetry(v=>v+1);}catch(e){setError(e.message || 'Не удалось связаться с сервером');}finally{setLoading(false)}}
 useEffect(()=>{
   if(view!=='profile')return;
   try {
      const raw=sessionStorage.getItem('scrimops-profile-ref');
      if(!raw)return;
      sessionStorage.removeItem('scrimops-profile-ref');
      const ref=JSON.parse(raw);
      if(typeof ref.name==='string'&&typeof ref.tag==='string'&&typeof ref.platform==='string')void search(ref.name,ref.tag,ref.platform);
   } catch{/* Ignore malformed local navigation state. */}
 },[view]);
 const historyName=profile?.game_name, historyTag=profile?.tag_line, historyPlatform=profile?.platform;
 useEffect(()=>{if(!historyName || !historyTag || !historyPlatform){setHistory([]);setHistoryStatus('');return}const controller=new AbortController();setHistory([]);async function load(){try{while(!controller.signal.aborted){setHistoryStatus('Загружаем историю матчей…');const res=await fetch(`/api/v1/lol/players/${encodeURIComponent(historyName)}/${encodeURIComponent(historyTag)}/history?platform=${encodeURIComponent(historyPlatform)}`,{method:'POST',signal:controller.signal});if(res.status===429){const seconds=Math.min(120,Math.max(1,Number(res.headers.get('Retry-After'))||30));setHistoryStatus(`Лимит Riot API: продолжим через ${seconds} сек.`);await new Promise((resolve,reject)=>{const timer=setTimeout(resolve,seconds*1000);controller.signal.addEventListener('abort',()=>{clearTimeout(timer);reject(new DOMException('Aborted','AbortError'))},{once:true})});continue}const data=await res.json();if(!res.ok)throw new Error(data.detail || 'Ошибка загрузки истории');setHistory(data.matches);if(data.complete){setHistoryStatus('История загружена');return}}}catch(e){if(e.name!=='AbortError')setHistoryStatus(`Ошибка: ${e.message}`)}}load();return ()=>controller.abort()},[historyName,historyTag,historyPlatform,historyRetry]);
 let games=[...new Map([...(profile?.matches || []),...history].map(m=>[m.id,m])).values()].sort((a,b)=>n(b.started_at)-n(a.started_at));
 const effectiveView=!window.location.hash&&auth.user&&!profile?'home':view;
 if (isPlatformView(effectiveView)) return <React.Suspense fallback={<SiteFrame accountName={auth.user?.handle}><main className={platformStyles.content}><Empty>Загрузка раздела…</Empty></main></SiteFrame>}><PlatformApp view={effectiveView} auth={auth} assets={assets}/></React.Suspense>;
 if (view === 'tiers') {
   return <SiteFrame accountName={auth.user?.handle} active="tiers"><main className={platformStyles.content}><TierList assets={assets}/></main></SiteFrame>;
 }
 if(profile)return <ProfileView profile={profile} games={games} assets={assets} loading={loading} onRefresh={()=>search(profile.game_name,profile.tag_line,profile.platform,true)} onNewSearch={()=>{setProfile(null);setError('');setHistory([]);window.scrollTo(0,0)}} historyStatus={historyStatus} onRetry={()=>setHistoryRetry(v=>v+1)} error={error} accountName={auth.user?.handle}/>;
 return <GuestHome accountName={auth.user?.handle} hasProfile={false} loading={loading} error={error} onSearch={search} />;
}

createRoot(document.getElementById('root')).render(<App/>);
