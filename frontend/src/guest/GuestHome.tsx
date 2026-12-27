import type { ReactNode } from 'react';
import * as Dialog from 'radix-ui/dialog';
import { PlayerSearch, type SearchPlayer } from './PlayerSearch';
import symbol from './assets/scrimops-mark.svg';
import league from './assets/league-mark.svg';
import wordmark from './assets/scrimops-wordmark.svg';
import styles from './guest.module.css';

type Props = {
  children?: ReactNode;
  hasProfile: boolean;
  loading: boolean;
  error: string;
  onSearch: SearchPlayer;
};

function Unavailable({ children }: { children: string }) {
  return <button className={styles.unavailable} type="button" disabled>{children}</button>;
}

function MobileMenu() {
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
            <Dialog.Close asChild><a href="#profile">Игроки <span>Поиск Riot ID</span></a></Dialog.Close>
            <Unavailable>Команды</Unavailable>
            <Unavailable>Скримы</Unavailable>
            <Unavailable>Турниры</Unavailable>
            <Dialog.Close asChild><a href="#tiers">Рейтинги <span>Тир-лист чемпионов</span></a></Dialog.Close>
            <div className={styles.mobileAccount}><Unavailable>Войти</Unavailable><Unavailable>Регистрация</Unavailable></div>
          </nav>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function AppHeader() {
  return (
    <header className={styles.header}>
      <a className={styles.homeLink} href="/" aria-label="ScrimOps — главная">
        <img src={symbol} width="32" height="32" alt="" />
      </a>
      <label className={styles.game}>
        <img src={league} width="24" height="24" alt="" />
        <select aria-label="Игра" defaultValue="league">
          <option value="league">League of Legends</option>
        </select>
      </label>
      <nav className={styles.navigation} aria-label="Основная навигация">
        <a href="#profile">Игроки</a>
        <Unavailable>Команды</Unavailable>
        <Unavailable>Скримы</Unavailable>
        <Unavailable>Турниры</Unavailable>
        <a href="#tiers">Рейтинги</a>
      </nav>
      <div className={styles.account}>
        <Unavailable>Войти</Unavailable>
        <Unavailable>Регистрация</Unavailable>
      </div>
      <MobileMenu />
    </header>
  );
}

const capabilities = [
  {
    id: 'analysis',
    title: 'Анализ матчей',
    description: 'Изучай историю игр, результаты и действия игроков.',
    available: true,
  },
  {
    id: 'team',
    title: 'Поиск команды',
    description: 'Находи игроков по ролям и собирай свой состав.',
    available: false,
  },
  {
    id: 'scrims',
    title: 'Скримы',
    description: 'Договаривайся о тренировках с другими командами.',
    available: false,
  },
  {
    id: 'tournaments',
    title: 'Турниры',
    description: 'Участвуй в соревнованиях и следи за результатами.',
    available: false,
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
        {capabilities.map(({ id, title, description, available }) => (
          <li key={id} className={styles.capability}>
            <div className={styles.capabilityIcon}><CapabilityIcon id={id} /></div>
            <h3>{title}</h3>
            <p>{description}</p>
            {!available && <span className={styles.planned}>В разработке</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}

export function GuestHome({ children, hasProfile, loading, error, onSearch }: Props) {
  return (
    <div className={styles.page}>
      <AppHeader />
      <main className={styles.main}>
        <h1 className={styles.brand}><img src={wordmark} width="408" height="144" alt="ScrimOps" /></h1>
        <PlayerSearch onSearch={onSearch} loading={loading} error={error} />
        {!hasProfile && !loading && <Capabilities />}
        {children}
      </main>
      <footer className={styles.footer}>
        <span>© 2026 ScrimOps</span>
        <div className={styles.footerLinks}>
          <Unavailable>О сервисе</Unavailable>
          <Unavailable>Поддержка</Unavailable>
        </div>
      </footer>
    </div>
  );
}
