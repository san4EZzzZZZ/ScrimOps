import { useData } from './api';
import { useEffect,useState } from 'react';
import { Empty,Message } from './components';
import s from './profile.module.css';

type Point={timestamp_seconds:number;home_gold:number;away_gold:number;gold_diff:number;player_cs:number|null;opponent_cs:number|null;cs_diff:number|null};
type Timeline={match_id:string;source:'demo'|'riot';home_team_id:number;role:string|null;player_found:boolean;opponent_found:boolean;points:Point[];checkpoint:Point|null;kill_participation:number|null};
const signed=(value:number)=> (value>0?'+':'')+value.toLocaleString('ru-RU');
const time=(sec:number)=>Math.floor(sec/60)+':'+String(sec%60).padStart(2,'0');
function GoldChart({points,checkpoint}:{points:Point[];checkpoint:Point|null}) {
  const maxTime=Math.max(60,...points.map(p=>p.timestamp_seconds));
  const maxGold=Math.max(1000,...points.map(p=>Math.abs(p.gold_diff)));
  const bound=Math.ceil(maxGold/1000)*1000;
  const x=(s:number)=>55+s/maxTime*405,y=(g:number)=>90-g/bound*65;
  const d=points.map((p,i)=>(i===0?'M':'L')+x(p.timestamp_seconds).toFixed(1)+' '+y(p.gold_diff).toFixed(1)).join(' ');
  return <svg className={s.chart} viewBox="0 0 480 188" role="img" aria-label="График разницы золота">
    <title>Разница между золотом своей команды и соперника</title>
    <desc>Значение выше нуля означает преимущество команды игрока.</desc>
    {[bound,0,-bound].map(g=><g key={g}><line x1={55} x2={460} y1={y(g)} y2={y(g)} stroke={g===0?'#748094':'#2e3a49'} strokeDasharray={g===0?'4 4':undefined}/><text x={45} y={y(g)+4} textAnchor="end" fill="#b4bece" fontSize="13">{g===0?'0':g/1000+'k'}</text></g>)}
    {[0,Math.round(maxTime/2),maxTime].map(sec=><text key={sec} x={x(sec)} y={180} textAnchor="middle" fill="#b4bece" fontSize="13">{Math.floor(sec/60)}′</text>)}
    <path d={d} fill="none" stroke="#68e8ba" strokeWidth={3} strokeLinejoin="round" strokeLinecap="round"/>
    {checkpoint&&<g><line x1={x(checkpoint.timestamp_seconds)} x2={x(checkpoint.timestamp_seconds)} y1={24} y2={156} stroke="#7d90a9" strokeDasharray="3 4"/><circle cx={x(checkpoint.timestamp_seconds)} cy={y(checkpoint.gold_diff)} r={5} fill="#68e8ba" stroke="#0b0e15" strokeWidth={2}/></g>}
  </svg>
}
export function MatchTimeline({matchId,platform,puuid}:{matchId:string;platform:string;puuid?:string}) {
  const params=new URLSearchParams({platform});if(puuid)params.set('player_puuid',puuid);
  const {data,loading,error,refresh}=useData<Timeline|null>('/lol/matches/'+encodeURIComponent(matchId)+'/timeline?'+params,null);
  const [selected,setSelected]=useState<number|null>(null);
  useEffect(()=>setSelected(null),[matchId]);
  const point=selected==null?data?.checkpoint:data?.points[selected];
  const idx=selected??(data?.points.findIndex(p=>p.timestamp_seconds===data.checkpoint?.timestamp_seconds) ?? -1);
  const sliderIndex=idx<0?0:idx;
  return <section className={s.timelineSection} aria-label="Ход матча">
    <h3>Ход матча</h3>
    {data?.source==='demo'&&<span className={s.source}>ДЕМОДАННЫЕ</span>}
    {loading?<Empty>Загружаем временную шкалу…</Empty>:error?<><Message error={error}/><button className={s.secondary} onClick={refresh}>Повторить</button></>:!data?.points.length?<Empty>Нет достаточных кадров для расчёта.</Empty>:<div className={s.timelineGrid}>
      <div className={s.timelineChart}><h4>Разница золота команд</h4><GoldChart points={data.points} checkpoint={point??null}/><div className={s.timelineControl}><label htmlFor={'timeline-point-'+matchId}>Минута матча <strong>{point?time(point.timestamp_seconds):'нет кадра'}</strong></label><input id={'timeline-point-'+matchId} type="range" min={0} max={Math.max(0,data.points.length-1)} value={sliderIndex} onChange={e=>setSelected(Number(e.target.value))}/><button type="button" className={s.secondary} onClick={()=>setSelected(null)}>К 15:00</button></div><p className={s.note}>Значения выше нуля — преимущество своей команды; ниже нуля — преимущество соперника.</p></div>
      <aside className={s.timelineMetrics}><h4>Контрольная точка · {point?time(point.timestamp_seconds):'15:00'}</h4>
        <dl><div><dt>Разница золота</dt><dd>{point?signed(point.gold_diff):'—'}</dd></div><div><dt>Фарм на линии</dt><dd>{point?.player_cs??'—'}</dd></div><div><dt>Разница фарма с соперником</dt><dd>{point?.cs_diff!=null?signed(point.cs_diff):'—'}</dd></div><div><dt>Участие в убийствах за матч</dt><dd>{data.kill_participation!=null?data.kill_participation.toLocaleString('ru-RU')+'%':'—'}</dd></div></dl>
        {!point&&<p className={s.note}>Нет полного кадра для контрольной точки. Пропущенные значения не заменяются нулями.</p>}
        {point?.cs_diff!=null&&point.cs_diff<0&&<p className={s.note}>На этой отметке фарм ниже, чем у найденного соперника. Причину отставания нужно выяснить по повтору.</p>}
      </aside></div>}
  </section>;
}
