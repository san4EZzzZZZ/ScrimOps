import React, { useEffect, useState, useRef } from 'react';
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
const modes = {420:'Ранговая соло',440:'Ранговая гибкая',450:'ARAM',2400:'ARAM: Хаос',400:'Обычная',430:'Быстрая игра',490:'Быстрая игра',1700:'Арена'};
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
 return <div className="scoreboard">{teamIds.map(teamId=>{const players=participants.filter(p=>p.team_id===teamId);return <section className="score-team" key={teamId}><div className={`score-title ${players[0]?.win?'score-win':'score-loss'}`}><strong>{players[0]?.win?'ПОБЕДА':'ПОРАЖЕНИЕ'} · {teamId===me?.team_id?'ТВОЯ КОМАНДА':'СОПЕРНИКИ'}</strong><span>{players.length} игроков</span></div><div className="score-scroll"><table><thead><tr><th>ИГРОК</th><th>K / D / A</th><th>CS</th><th>УРОН</th><th>СБОРКА</th></tr></thead><tbody>{players.map((p,index)=><tr key={p.puuid || index} className={p.puuid===match.player_puuid?'own-player':''}><td><div className="score-player"><div className="score-champ"><ChampionImage champion={p.champion} id={p.champion_id} assets={assets}/><small>{p.level ?? '—'}</small></div><div><strong>{p.game_name || (p.puuid===match.player_puuid?'Выбранный игрок':'Игрок')}{p.tag_line && <span>#{p.tag_line}</span>}</strong><small>{p.champion || 'Чемпион'}</small></div></div></td><td><b>{p.kills ?? '—'} / {p.deaths ?? '—'} / {p.assists ?? '—'}</b></td><td>{p.cs ?? '—'}</td><td>{p.damage == null?'—':p.damage.toLocaleString('ru-RU')}</td><td><BuildIcons player={p} assets={assets}/></td></tr>)}</tbody></table></div><div className={profileStyles.mobileScore}>{players.map((p,index)=><details key={p.puuid||index} className={profileStyles.mobileScoreRow}><summary><span className={profileStyles.champ}><ChampionImage champion={p.champion} id={p.champion_id} assets={assets}/><span><strong>{p.game_name||(p.puuid===match.player_puuid?'Выбранный игрок':'Игрок')}</strong><small>{p.tag_line?'#'+p.tag_line+' · ':''}{p.champion||'—'}</small></span></span><b>{p.kills??'—'} / {p.deaths??'—'} / {p.assists??'—'}</b></summary><dl><dt>CS</dt><dd>{p.cs??'—'}</dd><dt>Урон</dt><dd>{p.damage==null?'—':p.damage.toLocaleString('ru-RU')}</dd></dl><BuildIcons player={p} assets={assets}/></details>)}</div></section>})}<p className="score-note">Предметы и руны показаны такими, какими Riot вернул их по завершении матча.</p></div>
}
function Badge({children}){return <span className="badge">{children}</span>}
const roles=[['ALL','Все роли'],['TOP','Топ'],['JUNGLE','Лес'],['MIDDLE','Мид'],['BOTTOM','Бот'],['UTILITY','Поддержка']];
const tierRanks=[['ALL','Все ранги'],['EMERALD_PLUS','Изумруд+'],['DIAMOND_PLUS','Алмаз+'],['MASTER_PLUS','Мастер+'],['IRON','Железо'],['BRONZE','Бронза'],['SILVER','Серебро'],['GOLD','Золото'],['PLATINUM','Платина'],['EMERALD','Изумруд'],['DIAMOND','Алмаз'],['MASTER','Мастер'],['GRANDMASTER','Грандмастер'],['CHALLENGER','Претендент']];
function LaneRate({entry}) {
 const n=entry.lane_games||0;
 const signed=(v,unit='')=>v==null?'—':(v>0?'+':'')+Number(v).toLocaleString('ru-RU')+unit;
 const rate=entry.lane_win_rate;
 return <span className="lane-rate" title={rate==null?`Недостаточно таймлайнов: ${n}`:`15-я минута: золото ${signed(entry.lane_gold_diff)}, опыт ${signed(entry.lane_xp_diff)}, CS ${signed(entry.lane_cs_diff)}; ${n} наблюдений`}><strong className={rate==null?'lane-neutral':rate>=55?'lane-ahead':rate<=45?'lane-behind':'lane-neutral'}>{rate==null?'—':rate+'%'}</strong><small>{n?Number(n).toLocaleString('ru-RU')+' игр':'Нет данных'}{rate!=null&&entry.lane_gold_diff!=null?' · '+signed(entry.lane_gold_diff,' G'):''}</small>{rate!=null&&<small>XP {signed(entry.lane_xp_diff)}{entry.lane_cs_diff!=null?' · CS '+signed(entry.lane_cs_diff):''}</small>}</span>;
}
const tierModes=[['ranked','Ранговая Solo/Duo'],['aram','ARAM'],['aram_mayhem','ARAM: Хаос']];
function TierList({assets}) {
 const [mode,setMode]=useState('ranked'),[server,setServer]=useState('ru'),[role,setRole]=useState('ALL'),[rank,setRank]=useState('ALL'),[patch,setPatch]=useState('auto'),[patches,setPatches]=useState([]),[data,setData]=useState(null),[error,setError]=useState(''),[loading,setLoading]=useState(true),[search,setSearch]=useState(''),[filtersOpen,setFiltersOpen]=useState(false),[showDemo,setShowDemo]=useState(false),[tierSort,setTierSort]=useState('tier');
 const ranked=mode==='ranked';
 const changeMode=value=>{if(value===mode)return;setData(null);setMode(value);setRole('ALL');setRank('ALL');setPatch('auto');setPatches([]);setShowDemo(false);setTierSort('tier')};
 useEffect(()=>{const controller=new AbortController();setLoading(true);setError('');setData(null);const load=()=>fetch(`/api/v1/lol/champions/tiers?platform=${server}&mode=${mode}&role=${role}&rank=${rank}&patch=${encodeURIComponent(patch)}`,{signal:controller.signal}).then(async response=>{const body=await response.json();if(!response.ok)throw new Error(body.detail || 'Не удалось загрузить тир-лист');if(controller.signal.aborted)return;setData(body);setPatches(body.available_patches||[]);setError('')}).catch(e=>{if(e.name!=='AbortError'&&!controller.signal.aborted)setError(e.message)}).finally(()=>{if(!controller.signal.aborted)setLoading(false)});load();const timer=setInterval(load,300000);return ()=>{controller.abort();clearInterval(timer)}},[server,mode,role,rank,patch]);
 const active=data?.mode===mode&&data?.platform===server&&data?.role===role&&data?.rank===rank&&(patch==='auto'||data?.patch===patch)?data:null;
 const demo=active?.source==='demo', unavailable=active?.source==='riot_unavailable', visible=active&&!unavailable&&(!demo||showDemo);
 const needle=search.trim().toLocaleLowerCase();const rows=(visible?active.tiers||[]:[]).filter(e=>[e.champion,assets.championNames?.[e.champion_id],e.champion==='Zilean'?'Зилеан Зелиан':e.champion==='Jinx'?'Джинкс':e.champion==='Vi'?'Вай':''].some(x=>String(x||'').toLocaleLowerCase().includes(needle)));
 if(ranked&&tierSort==='lane')rows.sort((a,b)=>(b.lane_win_rate??-1)-(a.lane_win_rate??-1)||(b.lane_games??0)-(a.lane_games??0));
 const selectedPatch=active?.patch==='DEMO'?'Учебный':active?.patch==='unknown'?'—':active?.patch;
 // The API orders actual stored patches newest first. Never substitute an
 // older patch automatically, even when the new ranked slice has no tiers.
 const previousPatch=ranked&&patch==='auto'&&!loading&&!error&&active?.source==='stored_matches'
   &&/^[0-9]+[.][0-9]+$/.test(active.patch)&&active.available_patches?.[0]===active.patch
   &&!active.tiers?.some(entry=>entry.tier)
   ?active.available_patches.slice(1).find(value=>/^[0-9]+[.][0-9]+$/.test(value)):null;

 return <>
 <Hero crumb="League of Legends / Аналитика" title="Тир-лист чемпионов" description={ranked?'Чемпионы по выбранной роли, рангу и патчу.':'Общая статистика чемпионов только в выбранном режиме.'} action={ranked?<a className={platformStyles.secondary} href='#builds'>Сборки чемпионов</a>:null}/>
 <div className="tier-mode-tabs" role="group" aria-label="Режим статистики">{tierModes.map(([v,label])=><button type="button" className={platformStyles.secondary} aria-pressed={mode===v} onClick={()=>changeMode(v)} key={v}>{label}</button>)}</div>
 <div className={platformStyles.catalog}><section className={platformStyles.catalogList}>
 <Message error={error}/>
 {demo&&<div className="tier-demo-warning" role="status"><strong>Нет реальных данных Riot</strong><p>Учебная имитация демонстрирует интерфейс. Она не показывает актуальную силу чемпионов.</p><button className={platformStyles.secondary} type="button" onClick={()=>setShowDemo(v=>!v)}>{showDemo?'Скрыть учебный пример':'Показать учебный пример'}</button></div>}
 <div className="tier-toolbar"><Field label="Поиск чемпиона"><input aria-label="Поиск чемпиона" value={search} onChange={e=>setSearch(e.target.value)} placeholder="Например, Zilean"/></Field>{visible&&<div className="tier-scope"><span>Патч <b>{selectedPatch}</b></span><span>{Number(role==='ALL'?active.matches_analyzed||0:active.observations||0).toLocaleString('ru-RU')} {demo?'условных ':''}{role==='ALL'?'матчей':'игр'}</span>{active.updated_at&&<span>Обновлено {new Date(active.updated_at).toLocaleString('ru-RU',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'})}</span>}</div>}</div>
 {previousPatch&&<div className="tier-patch-notice"><div role="status"><strong>В патче {selectedPatch} пока нет тиров для выбранных фильтров</strong><p>Данные текущего патча не заменяются старыми. Можно отдельно посмотреть предыдущий сохранённый патч, не меняя сервер, ранг и роль.</p></div><button type="button" className={platformStyles.secondary} onClick={()=>setPatch(previousPatch)}>Открыть патч {previousPatch}</button></div>}
 {ranked&&!demo&&<div className="lane-explainer"><div><strong>Эффективность на линии</strong><p>Доля игр, где чемпион впереди соперника своей роли по золоту на 15-й минуте. Опыт и фарм показываются отдельно; победа на линии не равна победе в матче. От 30 измеренных игр.</p></div><div className="lane-sort"><label htmlFor="tier-sort">Сортировка</label><select id="tier-sort" value={tierSort} onChange={e=>setTierSort(e.target.value)}><option value="tier">По тиру</option><option value="lane">Победы на линии</option></select></div></div>}
 <div className="tier-legend"><span>Тир</span>{['S','A','B','C','D'].map(t=><span className={'tier-pill tier-'+t} key={t}>{t}</span>)}<span className={platformStyles.note}>— недостаточно данных</span></div>
 {ranked&&!demo&&/^(17|27)[.]/.test(active?.patch||"")&&<p className={platformStyles.note}>Ranked Rush: фильтры показывают видимый ранг Riot, а не MMR. После сброса ранг не сопоставим напрямую с рангом прошлого сезона.</p>}
 {!ranked&&<p className={platformStyles.note}>Ранги Solo/Duo и позиции не применяются. Доля пиков — от всех наблюдений в этом режиме; не вероятность выбора из предложенных чемпионов.</p>}
 {loading||(!active&&!error)?<Empty>Загружаем тир-лист…</Empty>:unavailable?<Empty>Riot не предоставляет матчи ARAM: Хаос через открытый API. Статистика режима появится только после разрешения Riot; данные обычного ARAM не используются вместо неё.</Empty>:demo&&!showDemo?<Empty>Подключите Riot API и соберите матчи, чтобы вместо примеров появились реальные тиры.</Empty>:<DataRows nameColumn="Чемпион" columns={[...(ranked?['Роль']:[]),demo?'Учебный тир':'Тир','Win rate',...(ranked&&!demo?['Lane WR · 15 мин']:[]),'Доля пиков',...(ranked&&rank==='ALL'?['Ban rate']:[]),'Игры']} empty={search?'Чемпион не найден.':'Пока недостаточно матчей для выбранных фильтров.'} rows={rows.map(entry=>({id:`${entry.champion_id}-${entry.role}`,name:entry.champion,identity:ranked?<a href="#builds" className={platformStyles.identity} aria-label={`Сборки ${entry.champion}`} onClick={()=>sessionStorage.setItem('scrimops-build-query',JSON.stringify({champion:entry.champion,platform:server,role:entry.role,rank,patch:active?.patch||'auto'}))}><ChampionImage champion={entry.champion} id={entry.champion_id} assets={assets}/>{entry.champion} ›</a>:<span className={platformStyles.identity}><ChampionImage champion={entry.champion} id={entry.champion_id} assets={assets}/>{entry.champion}</span>,values:[...(ranked?[roles.find(r=>r[0]===entry.role)?.[1]||entry.role]:[]),<span className={'tier-pill tier-'+(entry.tier||'none')} aria-label={entry.tier?(demo?'Учебный тир ':'Тир ')+entry.tier:'Недостаточно данных'}>{entry.tier?(demo?'Демо ':'')+entry.tier:'—'}</span>,entry.win_rate+'%',...(ranked&&!demo?[<LaneRate entry={entry}/>]:[]),entry.pick_rate+'%',...(ranked&&rank==='ALL'?[entry.ban_rate==null?'—':entry.ban_rate+'%']:[]),Number(entry.games).toLocaleString('ru-RU')]}))}/>}
 </section><aside className={platformStyles.filters+" "+platformStyles.compactFilters} data-open={filtersOpen}><h2>Фильтры</h2><button className={platformStyles.filterToggle} type="button" aria-expanded={filtersOpen} aria-controls="tier-filter-form" onClick={()=>setFiltersOpen(v=>!v)}><span><strong>Фильтры тир-листа</strong><small>{server.toUpperCase()} · {ranked?tierRanks.find(x=>x[0]===rank)?.[1]:tierModes.find(x=>x[0]===mode)?.[1]}</small></span><span>{filtersOpen?"−":"+"}</span></button><form id="tier-filter-form" className={platformStyles.fields} onSubmit={e=>e.preventDefault()}>
 <Field label="Сервер"><select aria-label="Сервер" value={server} onChange={e=>{setServer(e.target.value);setPatch('auto');setPatches([]);setShowDemo(false)}}>{servers.map(([v,label])=><option key={v} value={v}>{label}</option>)}</select></Field>
 {ranked&&<><Field label="Ранг"><select aria-label="Ранг" value={rank} onChange={e=>setRank(e.target.value)}>{tierRanks.map(([v,label])=><option key={v} value={v}>{label}</option>)}</select></Field>
 <Field label="Роль"><select aria-label="Роль" value={role} onChange={e=>setRole(e.target.value)}>{roles.map(([v,label])=><option key={v} value={v}>{label}</option>)}</select></Field></>}
 <Field label="Патч"><select aria-label="Патч" value={patch} onChange={e=>setPatch(e.target.value)}><option value="auto">Последний сохранённый</option>{patches.map(v=><option key={v} value={v}>{v==='DEMO'?'Учебный':v==='unknown'?'Неизвестный':v}</option>)}</select></Field>
 <button type="button" className={platformStyles.secondary} onClick={()=>{setServer('ru');if(mode!=='ranked')changeMode('ranked');else{setRole('ALL');setRank('ALL');setPatch('auto');setShowDemo(false);if(server!=='ru')setPatches([])}setSearch('');setTierSort('tier')}}>Сбросить</button></form></aside></div></>;
}

function Rank({rank,title}){let total=rank ? n(rank.wins)+n(rank.losses):0;let tier=rank?.tier?.toLowerCase();let src=null;return <div className="rank-card"><div className="card-label">{title}</div>{rank?<><div className="rank-row"><GameImage className="rank-emblem" src={src} alt={`Ранг ${rank.tier}`} fallback={tier?.slice(0,1).toUpperCase()||"—"}/><div><strong>{rank.tier} {rank.rank}</strong><p>{rank.leaguePoints} LP</p></div></div><div className="rank-footer"><span>{rank.wins} побед · {rank.losses} поражений</span><b>{pct(rank.wins,total)}% WR</b></div><div className="bar"><i style={{width:`${pct(rank.wins,total)}%`}}/></div></>:<div className="unranked">Нет рейтинга</div>}</div>}
const roleNames={TOP:'Топ',JUNGLE:'Лес',MIDDLE:'Мид',BOTTOM:'Керри',UTILITY:'Поддержка'};
const rankNames={IRON:'Железо',BRONZE:'Бронза',SILVER:'Серебро',GOLD:'Золото',PLATINUM:'Платина',EMERALD:'Изумруд',DIAMOND:'Алмаз',MASTER:'Мастер',GRANDMASTER:'Грандмастер',CHALLENGER:'Претендент'};
const matchDate=m=>m.started_at?new Date(m.started_at).toLocaleString('ru-RU',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'}):'—';
function openTraining(profile,matchId,kind){sessionStorage.setItem("scrimops-training-draft",JSON.stringify({player_ref:profile.game_name+"#"+profile.tag_line+" · "+profile.platform.toUpperCase(),match_id:matchId||"",kind:kind||"goal"}));window.location.hash="#training"}
function NewMatchRow({g,assets,onNote,platform,focus}) {
  const [opened,setOpened]=useState(Boolean(focus)),[detailTab,setDetailTab]=useState('timeline');const detailsRef=useRef(null);
  useEffect(()=>{if(focus&&detailsRef.current){detailsRef.current.open=true;setOpened(true);const frame=requestAnimationFrame(()=>detailsRef.current?.scrollIntoView({block:'start'}));return()=>cancelAnimationFrame(frame)}},[focus]);
  const result=<span className={profileStyles.result+(g.win===false?' '+profileStyles.loss:g.win!==true?' '+profileStyles.unknownResult:'')}>{g.win===true?'Победа':g.win===false?'Поражение':'Нет данных'}</span>;
  const champ=<span className={profileStyles.champ}><ChampionImage champion={g.champion} id={g.champion_id} assets={assets}/>{g.champion||'Чемпион'}</span>;
  const kills=[g.kills,g.deaths,g.assists].map(v=>v??'—').join(' / ');
  const mode=modes[g.queue_id]||'Другой режим';
  return <details ref={detailsRef} className={profileStyles.match} onToggle={e=>{if(e.currentTarget.open)setOpened(true)}}><summary>
    <div className={profileStyles.desktopMatch}>{champ}<span>{matchDate(g)}</span><span>{mode}</span><span>{roleNames[g.role]||'—'}</span>{result}<span>{kills} ›</span></div>
    <div className={profileStyles.mobileMatch}>{champ}<dl><dt>Дата</dt><dd>{matchDate(g)}</dd><dt>Режим</dt><dd>{mode}</dd><dt>Роль</dt><dd>{roleNames[g.role]||'—'}</dd><dt>Итог</dt><dd>{result}</dd><dt>K / D / A</dt><dd>{kills}</dd></dl></div>
  </summary>{opened&&<div className={profileStyles.detailBody}><div className={profileStyles.detailTabs} role="tablist" aria-label="Разбор матча"><button role="tab" aria-selected={detailTab==='timeline'} onClick={()=>setDetailTab('timeline')}>Ход матча</button><button role="tab" aria-selected={detailTab==='scoreboard'} onClick={()=>setDetailTab('scoreboard')}>Составы</button></div>
  <div hidden={detailTab!=='timeline'}><MatchTimeline matchId={g.id} platform={platform} puuid={g.player_puuid}/></div>
  {detailTab==='scoreboard'&&<MatchDetails match={g} assets={assets}/>}
  {onNote&&<button className={profileStyles.link} onClick={onNote}>Добавить личную заметку →</button>}</div>}</details>;
}
function ProfileView({profile,games,assets,loading,onRefresh,onNewSearch,historyStatus,onRetry,retryBlocked,error,accountName,focusMatchId}) {
  const [tab,setTab]=useState('overview'),[filter,setFilter]=useState('all'),[advanced,setAdvanced]=useState(false),[queue,setQueue]=useState(''),[position,setPosition]=useState(''),[champ,setChamp]=useState(''),[patch,setPatch]=useState('');
  const resetFilters=()=>{setFilter('all');setQueue('');setPosition('');setChamp('');setPatch('')};
  const openedFocus=useRef(null);
  useEffect(()=>{setTab('overview');resetFilters();setAdvanced(false);openedFocus.current=null},[profile.game_name,profile.tag_line,profile.platform]);
  useEffect(()=>{if(focusMatchId&&openedFocus.current!==focusMatchId&&games.some(g=>g.id===focusMatchId)){openedFocus.current=focusMatchId;setTab('matches');resetFilters()}},[focusMatchId,games.length,profile.game_name,profile.tag_line]);
  const total=games.length,knownGames=games.filter(g=>typeof g.win==='boolean'),wins=knownGames.filter(g=>g.win).length;
  const farmGames=games.filter(g=>typeof g.cs==='number'&&typeof g.duration_seconds==='number'&&g.duration_seconds>0),damageGames=games.filter(g=>typeof g.damage==='number');const farm=farmGames.length?farmGames.reduce((a,g)=>a+g.cs,0)/(farmGames.reduce((a,g)=>a+g.duration_seconds,0)/60):null;const damage=damageGames.length?Math.round(damageGames.reduce((a,g)=>a+g.damage,0)/damageGames.length):null;
  const completeCombat=games.filter(g=>['kills','deaths','assists'].every(k=>typeof g[k]==='number'));const combatDeaths=completeCombat.reduce((a,g)=>a+g.deaths,0);const kda=completeCombat.length?(combatDeaths?(completeCombat.reduce((a,g)=>a+g.kills+g.assists,0)/combatDeaths).toFixed(1):'Без смертей'):'—';
  const rank=profile.ranks?.find(r=>r.queueType==='RANKED_SOLO_5x5');
  const roleCount=Object.entries(games.reduce((a,g)=>{if(g.role)a[g.role]=(a[g.role]||0)+1;return a},{})).sort((a,b)=>b[1]-a[1]);
  const champions=Object.values(games.reduce((a,g)=>{const key=g.champion||'Неизвестно';const c=a[key] ||= {name:key,id:g.champion_id,total:0,wins:0,known:0};c.total++;if(typeof g.win==='boolean'){c.known++;c.wins+=Number(g.win)};return a},{})).sort((a,b)=>b.total-a.total);
  const patchOf=g=>g.game_version==='DEMO'?'DEMO':typeof g.game_version==='string'&&/^\d+\.\d+/.test(g.game_version)?g.game_version.split('.').slice(0,2).join('.'):'unknown';
  const patches=[...new Set(games.map(patchOf))];
  const displayed=tab==='overview'?games.slice(0,3):games.filter(g=>(filter==='all'||(filter==='wins'?g.win===true:filter==='losses'?g.win===false:typeof g.win!=='boolean'))&&(!queue||String(g.queue_id)===queue)&&(!position||g.role===position)&&(!champ||g.champion===champ)&&(!patch||patchOf(g)===patch));
  const hasFilters=filter!=='all'||Boolean(queue||position||champ||patch);
  const last=games.slice(0,20),previous=games.slice(20,40),percentage=arr=>{const known=arr.filter(g=>typeof g.win==='boolean');return known.length?Math.round(known.filter(g=>g.win).length/known.length*100):null};
  return <SiteFrame accountName={accountName} active="players"><main className={profileStyles.page}>
    <p className={profileStyles.crumb}>Профиль игрока</p>
    <div className={profileStyles.header}><div className={profileStyles.player}><h1>{profile.game_name}#{profile.tag_line}</h1><p>{profile.platform.toUpperCase()} · {roleNames[roleCount[0]?.[0]]||'Роль не определена'} · обновлено {profile.updated_at?new Date(profile.updated_at).toLocaleString('ru-RU'):'время неизвестно'}</p><span className={profileStyles.source}>{profile.source==='demo'?'ДЕМОДАННЫЕ':profile.from_cache?'ИЗ БАЗЫ':'ДАННЫЕ RIOT'}</span></div>
      <div className={profileStyles.actions}><button className={profileStyles.secondary} type="button" onClick={onNewSearch}>Новый поиск</button><button className={profileStyles.primary} type="button" disabled={loading} onClick={onRefresh}>{loading?'Обновляем…':'Обновить'}</button></div></div>
    {error&&<p className={profileStyles.error} role="alert">Не удалось обновить профиль. Показаны ранее полученные данные. {error}</p>}
    {games.some(g=>typeof g.win!=='boolean'||typeof g.kills!=='number'||typeof g.damage!=='number')&&<p className={profileStyles.note}>Часть статистики недоступна; неизвестные значения не учитываются в соответствующих расчётах.</p>}
    <div className={profileStyles.tabs} role="tablist" aria-label="Профиль">{[['overview','Обзор'],['matches','Матчи'],['champions','Чемпионы'],['roles','Роли']].map(([value,label])=><button type="button" role="tab" key={value} aria-selected={tab===value} onClick={()=>setTab(value)}>{label}</button>)}</div>
    {tab==='overview'&&<dl className={profileStyles.metrics}><div><dt>Ранг</dt><dd>{rank?(rankNames[rank.tier]||rank.tier)+' '+(rank.rank||''):Array.isArray(profile.ranks)?'Без ранга':'Нет данных'}</dd></div><div><dt>Победы</dt><dd className={profileStyles.accent}>{knownGames.length?`${wins} из ${knownGames.length}`:'—'}</dd></div><div><dt>KDA</dt><dd>{kda}</dd></div><div><dt>Основная роль</dt><dd>{roleNames[roleCount[0]?.[0]]||'—'}</dd></div></dl>}
    {(tab==='overview'||tab==='matches')&&<div className={tab==='overview'?profileStyles.overview:undefined}><section className={profileStyles.section}><h2>{tab==='overview'?'Последние матчи':'История матчей'}</h2>
      {tab==='matches'&&<><div className={profileStyles.filters}>{[['all','Все'],['wins','Победы'],['losses','Поражения'],['unknown','Нет данных']].map(([v,l])=><button key={v} type="button" aria-pressed={filter===v} onClick={()=>setFilter(v)}>{l}</button>)}<button type="button" aria-expanded={advanced} onClick={()=>setAdvanced(v=>!v)}>Фильтры {hasFilters?'· активны':''}</button></div>{advanced&&<div className={profileStyles.advancedFilters}><Field label="Режим"><select value={queue} onChange={e=>setQueue(e.target.value)}><option value="">Все режимы</option>{[...new Set(games.map(g=>g.queue_id).filter(v=>v!=null))].map(id=><option key={id} value={id}>{modes[id]||'Другой режим · '+id}</option>)}</select></Field><Field label="Роль"><select value={position} onChange={e=>setPosition(e.target.value)}><option value="">Все роли</option>{Object.entries(roleNames).map(([v,l])=><option value={v} key={v}>{l}</option>)}</select></Field><Field label="Чемпион"><select value={champ} onChange={e=>setChamp(e.target.value)}><option value="">Все чемпионы</option>{champions.filter(c=>c.name!=='Неизвестно').map(c=><option key={c.name} value={c.name}>{c.name}</option>)}</select></Field><Field label="Патч"><select value={patch} onChange={e=>setPatch(e.target.value)}><option value="">Все патчи</option>{patches.map(v=><option key={v} value={v}>{v==='unknown'?'Неизвестный':v==='DEMO'?'Учебный':v}</option>)}</select></Field><button className={profileStyles.secondary} onClick={resetFilters}>Сбросить фильтры</button></div>}<p className={profileStyles.note}>Показано {displayed.length} из {total} загруженных матчей.</p></>}
      <div className={profileStyles.tableHead}><span>Чемпион</span><span>Дата</span><span>Режим</span><span>Роль</span><span>Итог</span><span>K / D / A</span></div>
      {displayed.length?displayed.map(g=><NewMatchRow key={g.id} g={g} assets={assets} platform={profile.platform} focus={g.id===focusMatchId} onNote={accountName?()=>openTraining(profile,g.id,"note"):undefined}/>):<div className={profileStyles.empty}>{hasFilters?<><p>Ничего не найдено по выбранным фильтрам.</p><button className={profileStyles.secondary} onClick={resetFilters}>Сбросить фильтры</button></>:<p>История матчей пока пуста.</p>}</div>}
      <p className={profileStyles.note}>{historyStatus||'Загружено матчей: '+total}</p>{(historyStatus.startsWith('Ошибка:')||historyStatus.startsWith('Есть ещё')||historyStatus.startsWith('Лимит Riot'))&&<button className={profileStyles.link} disabled={retryBlocked} onClick={onRetry}>Продолжить загрузку</button>}
      {tab==='overview'&&<button className={profileStyles.link} onClick={()=>setTab('matches')}>Вся история матчей →</button>}
    </section>{tab==='overview'&&<aside className={profileStyles.winrate}><h2>Процент побед</h2><div className={profileStyles.rateLine}><span>Последние {last.length} игр</span><strong>{percentage(last)!=null?percentage(last)+'%':'—'}</strong></div><div className={profileStyles.track}><i style={{width:(percentage(last)??0)+'%'}}/></div>
      {games.length>=40?<><div className={profileStyles.rateLine}><span>Предыдущие 20 игр</span><strong>{percentage(previous)!=null?percentage(previous)+'%':'—'}</strong></div><div className={profileStyles.track+' '+profileStyles.mutedTrack}><i style={{width:(percentage(previous)??0)+'%'}}/></div></>:<p className={profileStyles.note}>Для сравнения двух периодов нужно 40 матчей. Сейчас загружено {total}.</p>}
      <p className={profileStyles.note}>Фарм в минуту: {farm!=null?farm.toFixed(1):'—'}</p><p className={profileStyles.note}>Средний урон: {damage!=null?damage.toLocaleString('ru-RU'):'—'}</p>{accountName&&<button className={profileStyles.link} onClick={()=>openTraining(profile,null,"goal")}>Сохранить цель тренировки →</button>}</aside>}</div>}
    {tab==='champions'&&<section className={profileStyles.section}><h2>Чемпионы</h2><table className={profileStyles.breakdown}><thead><tr><th>Чемпион</th><th>Матчи</th><th>Победы</th><th>Винрейт</th></tr></thead><tbody>{champions.map(c=><tr key={c.name}><td><span className={profileStyles.champ}><ChampionImage champion={c.name} id={c.id} assets={assets}/>{c.name}</span></td><td>{c.total}</td><td>{c.wins}</td><td>{c.known?`${pct(c.wins,c.known)}%`:'—'}</td></tr>)}</tbody></table></section>}
    {tab==='roles'&&<section className={profileStyles.section}><h2>Распределение по ролям</h2><table className={profileStyles.breakdown}><thead><tr><th>Роль</th><th>Матчи</th><th>Победы</th><th>Винрейт</th></tr></thead><tbody>{roleCount.map(([r,count])=>{const roleKnown=games.filter(g=>g.role===r&&typeof g.win==='boolean');const roleWins=roleKnown.filter(g=>g.win).length;return <tr key={r}><td>{roleNames[r]||r}</td><td>{count}</td><td>{roleWins}</td><td>{roleKnown.length?`${pct(roleWins,roleKnown.length)}%`:'—'}</td></tr>})}</tbody></table></section>}
  </main></SiteFrame>;
}
function getView(){const hash=window.location.hash.slice(1).split('?')[0];if(!hash)return 'profile';return hash==='profile'||hash==='tiers'||isPlatformView(hash)?hash:'not-found'}
function App(){const auth=useAuth();const [profile,setProfile]=useState(null),[error,setError]=useState(''),[loading,setLoading]=useState(false),[filter,setFilter]=useState('all'),[view,setView]=useState(getView),[focusMatchId,setFocusMatchId]=useState(null);
 useEffect(() => {
   function syncView() {
     setView(getView());
   }
   window.addEventListener('hashchange', syncView);
   return () => window.removeEventListener('hashchange', syncView);
 }, []);
 const [history,setHistory]=useState([]),[historyStatus,setHistoryStatus]=useState(''),[historyRetry,setHistoryRetry]=useState(0),[retryUntil,setRetryUntil]=useState(0);
 useEffect(()=>{if(!retryUntil)return;const timer=window.setTimeout(()=>setRetryUntil(0),Math.max(1,retryUntil-Date.now()));return()=>window.clearTimeout(timer)},[retryUntil]);
 const [assets,setAssets]=useState({version:null,champions:{},items:{},spells:{},runes:{}});
 useEffect(()=>{if(!profile&&view!=='tiers'&&view!=='builds')return;let active=true;async function loadAssets(){try{const get=async path=>{const r=await fetch(path);if(!r.ok)throw Error();return r.json()};const versions=await get(`${dragon}/api/versions.json`);const version=versions[0];if(active)setAssets(v=>({...v,version}));const base=`${dragon}/cdn/${version}/data/ru_RU`;const [champions,items,spells,runes]=await Promise.allSettled([get(`${base}/champion.json`),get(`${base}/item.json`),get(`${base}/summoner.json`),get(`${base}/runesReforged.json`)]);if(active)setAssets({version,champions:champions.status==='fulfilled'?Object.fromEntries(Object.values(champions.value.data).map(c=>[c.key,c.id])):{},championNames:champions.status==='fulfilled'?Object.fromEntries(Object.values(champions.value.data).map(c=>[c.key,c.name])):{},items:items.status==='fulfilled'?items.value.data:{},spells:spells.status==='fulfilled'?Object.fromEntries(Object.values(spells.value.data).map(s=>[s.key,s])):{},runes:runes.status==='fulfilled'?Object.fromEntries(runes.value.flatMap(s=>[s,...s.slots.flatMap(x=>x.runes)]).map(r=>[r.id,r])):{}})}catch{/* The page remains usable if artwork is unavailable. */}}loadAssets();return ()=>{active=false}},[view,Boolean(profile)]);
 async function search(name,tag,server,refresh=false,focusId=null){setError('');setLoading(true);if(!refresh){setProfile(null);setFocusMatchId(focusId);}setFilter('all');try{const res=await fetch(`/api/v1/lol/players/${encodeURIComponent(name)}/${encodeURIComponent(tag)}?platform=${server}&count=10${refresh?'&refresh=true':''}`);const data=await res.json().catch(()=>null);if(!res.ok || !data)throw new Error(typeof data?.detail==='string'?data.detail:'Проверь Riot ID и сервер или повтори поиск позже.');setProfile(data);if(refresh)setHistoryRetry(v=>v+1);}catch(e){setError(e.message || 'Не удалось связаться с сервером');}finally{setLoading(false)}}
 useEffect(()=>{
   if(view!=='profile')return;
   try {
      const raw=sessionStorage.getItem('scrimops-profile-ref');
      if(!raw)return;
      sessionStorage.removeItem('scrimops-profile-ref');
      const ref=JSON.parse(raw);
      if(typeof ref.name==='string'&&typeof ref.tag==='string'&&typeof ref.platform==='string')void search(ref.name,ref.tag,ref.platform,false,typeof ref.matchId==='string'?ref.matchId:null);
   } catch{/* Ignore malformed local navigation state. */}
 },[view]);
 const historyName=profile?.game_name, historyTag=profile?.tag_line, historyPlatform=profile?.platform;
 useEffect(()=>{setHistory([]);setHistoryStatus('')},[historyName,historyTag,historyPlatform]);
 useEffect(()=>{if(!historyName||!historyTag||!historyPlatform||view!=='profile'||retryUntil>Date.now())return;const controller=new AbortController();async function load(){try{for(let batch=0;batch<4&&!controller.signal.aborted;batch++){setHistoryStatus('Загружаем историю матчей…');const res=await fetch(`/api/v1/lol/players/${encodeURIComponent(historyName)}/${encodeURIComponent(historyTag)}/history?platform=${encodeURIComponent(historyPlatform)}`,{method:'POST',signal:controller.signal});if(res.status===429){const seconds=Math.max(1,Number(res.headers.get('Retry-After'))||30);setRetryUntil(Date.now()+seconds*1000);setHistoryStatus(`Лимит Riot API: продолжение доступно через ${seconds} сек.`);return}const data=await res.json();if(!res.ok)throw new Error(data.detail || 'Ошибка загрузки истории');setHistory(data.matches);if(data.complete){setHistoryStatus(data.limited?'Достигнут предел 200 матчей за 30 дней':'История загружена'+(data.window_days?` · последние ${data.window_days} дней`:''));return}}if(!controller.signal.aborted)setHistoryStatus('Есть ещё матчи в пределах 30 дней.');}catch(e){if(e.name!=='AbortError')setHistoryStatus(`Ошибка: ${e.message}`)}}load();return ()=>controller.abort()},[historyName,historyTag,historyPlatform,historyRetry,view]);
 let games=[...new Map([...(profile?.matches || []),...history].map(m=>[m.id,m])).values()].sort((a,b)=>n(b.started_at)-n(a.started_at));
 const effectiveView=!window.location.hash&&auth.user&&!profile?'home':view;
 if (isPlatformView(effectiveView)) return <React.Suspense fallback={<SiteFrame accountName={auth.user?.handle}><main className={platformStyles.content}><Empty>Загрузка раздела…</Empty></main></SiteFrame>}><PlatformApp view={effectiveView} auth={auth} assets={assets}/></React.Suspense>;
 if (view === 'tiers') {
   return <SiteFrame accountName={auth.user?.handle} active="tiers"><main className={platformStyles.content}><TierList assets={assets}/></main></SiteFrame>;
 }
 if(profile)return <ProfileView profile={profile} games={games} assets={assets} loading={loading} onRefresh={()=>search(profile.game_name,profile.tag_line,profile.platform,true)} onNewSearch={()=>{setProfile(null);setFocusMatchId(null);setError('');setHistory([]);window.scrollTo(0,0)}} historyStatus={historyStatus} onRetry={()=>{if(!retryUntil||Date.now()>=retryUntil)setHistoryRetry(v=>v+1)}} retryBlocked={retryUntil>Date.now()} error={error} accountName={auth.user?.handle} focusMatchId={focusMatchId}/>;
 return <GuestHome accountName={auth.user?.handle} hasProfile={false} loading={loading} error={error} onSearch={search} />;
}

createRoot(document.getElementById('root')).render(<App/>);
