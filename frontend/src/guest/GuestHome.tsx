import { useState,useRef,useEffect,type ReactNode } from 'react';
import * as Dialog from 'radix-ui/dialog';
import { PlayerSearch, type SearchPlayer } from './PlayerSearch';
import symbol from './assets/scrimops-mark.svg';
import wordmark from './assets/scrimops-wordmark.svg';
import styles from './guest.module.css';
import { useData } from '../platform/api';

type Props = {
  children?: ReactNode;
  hasProfile: boolean;
  loading: boolean;
  error: string;
  onSearch: SearchPlayer;
  accountName?: string;
};

function Unavailable({ children }: { children: string }) {
  return <button className={styles.unavailable} type="button" disabled>{children}</button>;
}

function MobileMenu({ accountName }: { accountName?: string }) {
  return (
    <Dialog.Root>
      <Dialog.Trigger className={styles.mobileMenu} aria-label="Открыть меню">
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
          <path d="M4 6h16M4 12h16M4 18h16" />
        </svg>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className={styles.overlay} />
        <Dialog.Content className={styles.mobileDialog}>
          <div className={styles.mobileDialogHeader}>
            <Dialog.Title>Разделы ScrimOps</Dialog.Title>
            <Dialog.Close className={styles.mobileClose} aria-label="Закрыть меню">
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18" /></svg>
            </Dialog.Close>
          </div>
          <Dialog.Description>Выбери раздел платформы.</Dialog.Description>
          <nav className={styles.mobileLinks} aria-label="Мобильная навигация">
            <Dialog.Close asChild><a href="#profile">Поиск игрока <span>Riot ID</span></a></Dialog.Close>
            <Dialog.Close asChild><a href="#players">Игроки <span>Анкеты</span></a></Dialog.Close>
            <Dialog.Close asChild><a href="#teams">Команды <span>Составы</span></a></Dialog.Close>
            <Dialog.Close asChild><a href="#scrim-search">Скримы <span>Тренировки</span></a></Dialog.Close>
            <Dialog.Close asChild><a href="#tournaments">Турниры <span>Сетки</span></a></Dialog.Close>
            <Dialog.Close asChild><a href="#tiers">Рейтинги <span>Тир-лист чемпионов</span></a></Dialog.Close>
            <Dialog.Close asChild><a href="#builds">Сборки <span>Наборы предметов</span></a></Dialog.Close>
            {accountName ? <>
              <Dialog.Close asChild><a href="#home">Рабочая главная</a></Dialog.Close>
              <Dialog.Close asChild><a href="#calendar">Календарь команды</a></Dialog.Close>
              <Dialog.Close asChild><a href="#training">Мои тренировки</a></Dialog.Close>
              <Dialog.Close asChild><a href="#team-training">Командные задачи</a></Dialog.Close>
              <Dialog.Close asChild><a href="#game-accounts">Игровые профили</a></Dialog.Close>
              <Dialog.Close asChild><a href="#challenges">Испытания</a></Dialog.Close>
              <Dialog.Close asChild><a href="#duels">Дуэли</a></Dialog.Close>
              <Dialog.Close asChild><a href="#preferences">Настройки уведомлений</a></Dialog.Close>
              <Dialog.Close asChild><a href="#privacy">Приватность</a></Dialog.Close>
              <Dialog.Close asChild><a href="#notifications">Уведомления</a></Dialog.Close>
              <Dialog.Close asChild><a href="#account">Мой аккаунт <span>{accountName}</span></a></Dialog.Close>
            </> : <div className={styles.mobileAccount}>
              <Dialog.Close asChild><a href="#login">Войти</a></Dialog.Close>
              <Dialog.Close asChild><a href="#signup">Регистрация</a></Dialog.Close>
            </div>}
          </nav>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function MoreNav({accountName,active}:{accountName?:string;active?:string}) {
  const [open,setOpen]=useState(false);
  const wrapper=useRef<HTMLDivElement>(null), trigger=useRef<HTMLButtonElement>(null);
  useEffect(()=>{if(!open)return;const outside=(e:PointerEvent)=>{if(!wrapper.current?.contains(e.target as Node))setOpen(false)};const escape=(e:KeyboardEvent)=>{if(e.key==='Escape'){setOpen(false);trigger.current?.focus()}};document.addEventListener('pointerdown',outside);document.addEventListener('keydown',escape);return()=>{document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',escape)}},[open]);
  useEffect(()=>{setOpen(false)},[active]);
  return <div className={styles.moreBox} ref={wrapper} onBlur={e=>{if(!e.currentTarget.contains(e.relatedTarget as Node))setOpen(false)}}><button ref={trigger} type="button" className={styles.moreTrigger} aria-expanded={open} aria-controls="more-navigation" aria-current={active==='builds'||active==='training'||active==='team-training'?'page':undefined} onClick={()=>setOpen(v=>!v)}>Ещё <svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true"><path d="m4 6 4 4 4-4"/></svg></button>{open&&<div id="more-navigation" className={styles.moreMenu} onClick={()=>setOpen(false)}><a href="#builds">Сборки чемпионов</a>{accountName&&<><a href="#home">Рабочая главная</a><a href="#calendar">Календарь команды</a><a href="#training">Мои тренировки</a><a href="#team-training">Командные задачи</a><a href="#game-accounts">Игровые профили</a><a href="#challenges">Испытания</a><a href="#duels">Дуэли</a><a href="#plans">Возможности доступа</a><a href="#preferences">Настройки уведомлений</a></>}</div>}</div>;
}

export function AppHeader({ accountName, active }: { accountName?: string; active?: string }) {
  const unread=useData<{count:number}>(accountName?'/notifications/unread-count':null,{count:0},15000);
  useEffect(()=>{const refresh=()=>unread.refresh();window.addEventListener('scrimops-notice-change',refresh);return()=>window.removeEventListener('scrimops-notice-change',refresh)},[accountName]);
  return (
    <header className={styles.header}>
      <a className={styles.homeLink} href="/" aria-label="ScrimOps — главная">
        <img src={symbol} width="32" height="32" alt="" />
      </a>
      <label className={styles.game}>
        <span aria-hidden="true">◈</span>
        <select aria-label="Игра" value="league" onChange={e=>{if(e.target.value!=='league')window.location.hash='#games'}}>
          <option value="league">League of Legends</option>
          <option value="valorant">VALORANT · скоро</option>
          <option value="cs2">Counter-Strike 2 · скоро</option>
          <option value="dota2">Dota 2 · скоро</option>
        </select>
      </label>
      <nav className={styles.navigation} aria-label="Основная навигация">
        <a href="#players" aria-current={active === 'players' ? 'page' : undefined}>Игроки</a>
        <a href="#teams" aria-current={active === 'teams' ? 'page' : undefined}>Команды</a>
        <a href="#scrim-search" aria-current={active === 'scrims'||active==='scrim-search' ? 'page' : undefined}>Скримы</a>
        <a href="#tournaments" aria-current={active === 'tournaments' ? 'page' : undefined}>Турниры</a>
        <a href="#tiers" aria-current={active === 'tiers' ? 'page' : undefined}>Рейтинги</a>
        <MoreNav accountName={accountName} active={active}/>
      </nav>
      <div className={styles.account}>
        {accountName ? <>
          <a href="#notifications" className={styles.noticeLink} aria-label="Уведомления">
            <svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" aria-hidden="true"><path d="M5 17h14l-2-3V9a5 5 0 0 0-10 0v5l-2 3M10 21h4"/></svg>
            {unread.data.count>0&&<span className={styles.unreadDot} title={`${unread.data.count} новых уведомлений`} aria-label={`${unread.data.count} новых уведомлений`}/>}
          </a>
          <a href="#account" className={styles.accountProfile} title={accountName}><span>{accountName.slice(0,2).toUpperCase()}</span><b>{accountName}</b></a>
        </> : <><a href="#login" className={styles.loginAction}>Войти</a><a href="#signup" className={styles.registerAction}>Регистрация</a></>}
      </div>
      <MobileMenu accountName={accountName} />
    </header>
  );
}

function ConnectionBanner(){const [online,setOnline]=useState(navigator.onLine);useEffect(()=>{const change=()=>setOnline(navigator.onLine);window.addEventListener('online',change);window.addEventListener('offline',change);return()=>{window.removeEventListener('online',change);window.removeEventListener('offline',change)}},[]);return online?null:<div className={styles.connectionBanner} role="status">Нет подключения к интернету. Новые данные не загрузятся. <a href="#offline">Подробнее</a></div>}

const capabilities = [
  {
    id: 'analysis',
    href: '#profile',
    title: 'Анализ матчей',
    description: 'Изучай историю игр, результаты и действия игроков.',
    available: true,
  },
  {
    id: 'team',
    href: '#teams',
    title: 'Поиск команды',
    description: 'Находи игроков по ролям и собирай свой состав.',
    available: true,
  },
  {
    id: 'scrims',
    href: '#scrim-search',
    title: 'Скримы',
    description: 'Договаривайся о тренировках с другими командами.',
    available: true,
  },
  {
    id: 'tournaments',
    href: '#tournaments',
    title: 'Турниры',
    description: 'Участвуй в соревнованиях и следи за результатами.',
    available: true,
  },
] as const;

function CapabilityIcon({ id }: { id: typeof capabilities[number]['id'] }) {
  return (
    <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {id === 'analysis' && <><path d="M4 19V5M4 19h16"/><path d="m8 15 4-5 3 3 5-6"/><path d="M17 7h3v3"/></>}
      {id === 'team' && <><circle cx="12" cy="8" r="3"/><path d="M6 20v-2a6 6 0 0 1 12 0v2"/><path d="M4.5 7a2 2 0 0 0 0 4M19.5 7a2 2 0 0 1 0 4M2 18v-1a4 4 0 0 1 3-4M22 18v-1a4 4 0 0 0-3-4"/></>}
      {id === 'scrims' && <><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4M17 3v4M3 10h18"/><path d="m8 15 2 2 5-5"/></>}
      {id === 'tournaments' && <><path d="M8 4h8v5a4 4 0 0 1-8 0V4ZM8 6H4v2a4 4 0 0 0 4 4M16 6h4v2a4 4 0 0 1-4 4M12 13v5M8 20h8M10 18h4"/></>}
    </svg>
  );
}

function Capabilities() {
  return (
    <section className={styles.preview} aria-labelledby="capabilities-heading">
      <div className={styles.capabilitiesHeading}>
        <h2 id="capabilities-heading">Возможности ScrimOps</h2>
        <p>От анализа игры до командной подготовки.</p>
      </div>
      <ul className={styles.capabilities}>
        {capabilities.map(({ id, title, description, available, href }) => (
          <li key={id} className={styles.capability}>
            <div className={styles.capabilityIcon}><CapabilityIcon id={id} /></div>
            <h3><a href={href} className={styles.capabilityLink}>{title} <span aria-hidden="true">↗</span></a></h3>
            <p>{description}</p>
            {!available && <span className={styles.planned}>В разработке</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}

export function GuestHome({ children, hasProfile, loading, error, onSearch, accountName }: Props) {
  return (
    <div className={styles.page}>
      <AppHeader accountName={accountName} />
      <ConnectionBanner/>
      <main className={styles.main}>
        <h1 className={styles.brand}><img src={wordmark} width="408" height="144" alt="ScrimOps" /></h1>
        <PlayerSearch onSearch={onSearch} loading={loading} error={error} />
        {!hasProfile && !loading && <Capabilities />}
        {children}
      </main>
      <SiteFooter />
    </div>
  );
}

export function SiteFooter() {
  return <footer className={styles.footer}>
    <div className={styles.legalDisclaimer}><span>© 2026 ScrimOps</span><small lang="en">ScrimOps is not endorsed by Riot Games and does not reflect the views or opinions of Riot Games or anyone officially involved in producing or managing Riot Games properties. Riot Games and all associated properties are trademarks or registered trademarks of Riot Games, Inc.</small></div>
    <div className={styles.footerLinks}>
      <a href="#about">О сервисе</a><a href="#data-policy">Данные и приватность</a><a href="#terms">Условия</a>
      <a href="#support">Поддержка</a>
    </div>
  </footer>;
}

export function SiteFrame({children, accountName, active}:{children:ReactNode; accountName?:string;active?:string}) {
  return <div className={styles.page}>
    <AppHeader accountName={accountName} active={active}/>
    <ConnectionBanner/>
    {children}
    <SiteFooter/>
  </div>;
}
