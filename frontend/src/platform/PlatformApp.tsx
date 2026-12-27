import { SiteFrame } from '../guest/GuestHome';
import type { AuthState } from './api';
import { AccountPage,AuthPage,ListingPage,NeedLogin,NotificationsPage } from './AccountPages';
import { CatalogPage,MyTeamsPage,InvitationsPage,ApplicationsPage } from './TeamPages';
import { ScrimsPage } from './ScrimPages';
import { TournamentsPage } from './TournamentPages';
import { TrainingPage } from './TrainingPage';
import { Empty } from './components';
import s from './platform.module.css';

export const platformViews=['login','signup','account','players','teams','my-listing','my-teams','invitations','applications','scrims','notifications','tournaments','training'] as const;
export type PlatformView=typeof platformViews[number];
export function isPlatformView(view:string):view is PlatformView{return (platformViews as readonly string[]).includes(view)}
export function PlatformApp({view,auth}:{view:PlatformView;auth:AuthState}) {
  const user=auth.user;
  let content;
  if(auth.loading)content=<Empty>Загрузка…</Empty>;
  else if(view==='login'||view==='signup')content=<AuthPage key={view} signup={view==='signup'} auth={auth}/>;
  else if(view==='players'||view==='teams')content=<CatalogPage key={view} kind={view} user={user}/>;
  else if(view==='tournaments')content=<TournamentsPage user={user}/>;
  else if(!user)content=<NeedLogin title={view==='scrims'?'Скримы':'Войди в ScrimOps'}/>;
  else if(view==='account')content=<AccountPage auth={auth}/>;
  else if(view==='my-listing')content=<ListingPage user={user}/>;
  else if(view==='my-teams')content=<MyTeamsPage user={user}/>;
  else if(view==='invitations')content=<InvitationsPage user={user}/>;
  else if(view==='applications')content=<ApplicationsPage user={user}/>;
  else if(view==='scrims')content=<ScrimsPage user={user}/>;
  else if(view==='training')content=<TrainingPage user={user}/>;
  else content=<NotificationsPage user={user}/>;
  return <SiteFrame accountName={user?.handle} active={view}><main className={s.content}>{content}</main></SiteFrame>;
}
