import { useCallback, useEffect, useState, useRef } from 'react';

export type Account = { id: string; handle: string; email: string; csrf: string; is_admin: boolean };
export type PublicUser = { id: string; handle: string };
export type Position = 'TOP' | 'JUNGLE' | 'MIDDLE' | 'BOTTOM' | 'UTILITY';
export type Team = {
  id: string; name: string; platform: string; description: string; captain_id: string; rank_requirement:string; availability:string; recruiting:boolean;
  roster: { user: PublicUser; position: Position; role: string }[]; open_positions: Position[];
};
export type Listing = PublicUser & { platform: string; position: Position; rank: string; riot_id: string; availability: string; description: string; published: boolean };
export type Invitation = {
  id: string; team_id: string; team_name: string; user: PublicUser; position: Position; status: string; expires_at: number;
};
type TeamName = { id: string; name: string };
export type Scrim = {
  id: string; team_a: TeamName; team_b: TeamName; status: string; best_of: number;
  starts_at: number; duration_minutes: number; proposed_by: string; version: number; score_a: number | null; score_b: number | null;
  reschedule: { team_id: string; starts_at: number; duration_minutes: number } | null;
  resolution: { score_a:number; score_b:number; reason:string; created_at:number } | null;
  reports: { team_id: string; wins_a: number; wins_b: number; note: string }[];
  proposals: { version: number; team_id: string; starts_at: number; duration_minutes: number }[];
};
export type Tournament = { id: string; name: string; platform: string; description: string; organizer_id: string; status: string; starts_at: number; rules:string;registration_deadline:number|null;registration_closed:boolean;seed_order:string[];capacity: number; best_of: number; demo_mode: boolean; admitted_count: number; entries: (TeamName & {status:string; roster_count:number})[]; matches: {
  id: string; round: number; slot: number; team_a: TeamName | null; team_b: TeamName | null; score_a: number | null; score_b: number | null; winner_id: string | null; scheduled_at:number|null;report_state: string; reported_team_ids: string[];
}[] };
export type Notice = { id: string; text: string; target: string; read: boolean; created_at: number; category?:string };

export class ApiError extends Error { constructor(public status:number, message:string){ super(message); } }
export async function api<T>(path: string, options: { method?: string; body?: unknown; csrf?: string; signal?: AbortSignal } = {}): Promise<T> {
  const headers: Record<string,string> = { 'X-ScrimOps-Request':'1' };
  if(options.body !== undefined) headers['Content-Type']='application/json';
  if(options.csrf) headers['X-CSRF-Token']=options.csrf;
  const response = await fetch('/api/v1'+path, { method: options.method || 'GET', headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body), credentials:'same-origin', signal:options.signal });
  const data = await response.json().catch(()=>null);
  if(!response.ok) {
    if(response.status===401&&!['/auth/login','/auth/register','/auth/me','/auth/password'].includes(path)&&!path.startsWith('/auth/reset/'))window.dispatchEvent(new Event('scrimops-auth-expired'));
    const detail = data?.detail;
    throw new ApiError(response.status, typeof detail==='string' ? detail : Array.isArray(detail)
      ? detail.map((x:{msg?:string})=>x.msg?.replace(/^Value error, /,'')).filter(Boolean).join(' · ') : 'Сервис временно недоступен');
  }
  return data as T;
}
export type AuthState = { user: Account | null; loading:boolean; expired:boolean; login:(email:string,password:string)=>Promise<void>;
  register:(email:string,handle:string,password:string)=>Promise<void>; logout:()=>Promise<void>; changePassword:(current:string,next:string)=>Promise<void> };
function rememberAuth(known:boolean){try{if(known)sessionStorage.setItem('scrimops-session-known','1');else sessionStorage.removeItem('scrimops-session-known')}catch{}}
function knownAuth(){try{return sessionStorage.getItem('scrimops-session-known')==='1'}catch{return false}}
export function useAuth():AuthState {
  const [user,setUser]=useState<Account|null>(null),[expired,setExpired]=useState(false);
  const [loading,setLoading]=useState(true);
  useEffect(()=>{const c=new AbortController();const expire=()=>{if(knownAuth()){setUser(null);setExpired(true)}};window.addEventListener('scrimops-auth-expired',expire);api<Account>('/auth/me',{signal:c.signal}).then(u=>{setUser(u);rememberAuth(true);setExpired(false)}).catch(e=>{if(e instanceof ApiError&&e.status===401&&knownAuth())setExpired(true)}).finally(()=>{if(!c.signal.aborted)setLoading(false)});return()=>{c.abort();window.removeEventListener('scrimops-auth-expired',expire)}},[]);
  const login=useCallback(async(email:string,password:string)=>{setUser(await api<Account>('/auth/login',{method:'POST',body:{email,password}}));rememberAuth(true);setExpired(false)},[]);
  const register=useCallback(async(email:string,handle:string,password:string)=>{setUser(await api<Account>('/auth/register',{method:'POST',body:{email,handle,password}}));rememberAuth(true);setExpired(false)},[]);
  const logout=useCallback(async()=>{await api('/auth/logout',{method:'POST',csrf:user?.csrf});setUser(null);rememberAuth(false);setExpired(false)},[user]);
  const changePassword=useCallback(async(current:string,next:string)=>{setUser(await api<Account>('/auth/password',{method:'POST',csrf:user?.csrf,body:{current_password:current,new_password:next}}));rememberAuth(true);setExpired(false)},[user]);
  return {user,loading,expired,login,register,logout,changePassword};
}

export function useData<T>(path:string|null, initial:T, pollMs=0) {
  const [data,setData]=useState<T>(initial);
  const [loading,setLoading]=useState(Boolean(path));
  const [error,setError]=useState('');
  const [version,refresh]=useState(0);
  const previousPath=useRef<string|null>(null);
  useEffect(()=>{
    if(!path){previousPath.current=null;setLoading(false);return;}
    const c=new AbortController();
    if(previousPath.current!==path){previousPath.current=path;setLoading(true);}
    setError('');
    let inFlight=false;
    const load=async()=>{if(inFlight||c.signal.aborted)return;inFlight=true;
      try{const value=await api<T>(path,{signal:c.signal});if(!c.signal.aborted){setData(value);setError('')}}
      catch(e){if(!c.signal.aborted)setError(e instanceof Error?e.message:'Ошибка загрузки')}
      finally{inFlight=false;if(!c.signal.aborted)setLoading(false)}
    };
    void load();
    const timer=pollMs?window.setInterval(load,pollMs):undefined;
    const focused=()=>{void load()};if(pollMs)window.addEventListener('focus',focused);
    return()=>{c.abort();if(timer!==undefined)window.clearInterval(timer);window.removeEventListener('focus',focused)};
  },[path,version,pollMs]);
  return {data,loading,error,refresh:()=>refresh(n=>n+1)};
}
export const POSITIONS:Record<Position,string>={TOP:'Топ',JUNGLE:'Лес',MIDDLE:'Мид',BOTTOM:'Керри',UTILITY:'Поддержка'};
export const SERVERS=['ru','euw','eune','tr','na','br','lan','las','kr','jp','oce','sg','ph','tw','th','vn'];
export const dateLabel=(epoch:number)=>new Date(epoch*1000).toLocaleString('ru-RU',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'});
export const STATUS:Record<string,string>={pending:'Ожидает ответа',confirmed:'Подтверждён',reported:'Ожидает счёта',matched:'Счёт согласован',waiting:'Отчётов нет',completed:'Завершён',disputed:'Спор',declined:'Отклонён',cancelled:'Отменён',accepted:'Принято',admitted:'Допущена',rejected:'Отклонена',withdrawn:'Отозвана',expired:'Истёк срок',open:'Свободно',blocked:'Интервал занят',consumed:'Предложение получено',registration:'Идёт набор',closed:'Регистрация закрыта',draft:'Черновик',active:'Идут матчи'};

export const TEAM_ROLES:Record<string,string>={captain:'Капитан',member:'Игрок',manager:'Менеджер',coach:'Тренер'};
export function teamRole(team:Team,userId?:string):string|undefined {
  if(!userId)return undefined;
  return team.captain_id===userId?'captain':team.roster.find(m=>m.user.id===userId)?.role;
}
export function canRecruit(team:Team,userId?:string){return ['captain','manager'].includes(teamRole(team,userId)||'')}
export function canSchedule(team:Team,userId?:string){return canRecruit(team,userId)}
