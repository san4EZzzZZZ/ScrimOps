import { useEffect, useState, type KeyboardEvent } from 'react';
import { useForm, useWatch } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import * as Dialog from 'radix-ui/dialog';
import { z } from 'zod';
import styles from './guest.module.css';

export type SearchPlayer = (name: string, tag: string, server: string) => void | Promise<void>;

const servers = [
  ['ru', 'Россия'], ['euw', 'Западная Европа'], ['eune', 'Восточная Европа'],
  ['tr', 'Турция'], ['na', 'Северная Америка'], ['br', 'Бразилия'],
  ['lan', 'Латинская Америка (север)'], ['las', 'Латинская Америка (юг)'],
  ['kr', 'Корея'], ['jp', 'Япония'], ['oce', 'Океания'], ['sg', 'Сингапур'],
  ['ph', 'Филиппины'], ['tw', 'Тайвань'], ['th', 'Таиланд'], ['vn', 'Вьетнам'],
];

function splitRiotId(value: string) {
  const separator = value.lastIndexOf('#');
  if (separator < 1) return [];
  return [value.slice(0, separator).trim(), value.slice(separator + 1).trim()];
}

const searchSchema = z.object({
  id: z.string().refine(value => {
    const [name, tag] = splitRiotId(value);
    return Boolean(name && tag && !name.includes('#'));
  }, 'Введи Riot ID в формате Никнейм#тег.'),
  server: z.string(),
});

const suggestionsSchema = z.array(z.object({
  game_name: z.string(),
  tag_line: z.string(),
  platform: z.string(),
}));

type SearchValues = z.infer<typeof searchSchema>;
type Suggestion = z.infer<typeof suggestionsSchema>[number];

function RiotIdHelp() {
  return (
    <Dialog.Root>
      <Dialog.Trigger className={styles.help}>
        <span aria-hidden="true">?</span> Где найти Riot ID?
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className={styles.overlay} />
        <Dialog.Content className={styles.dialog}>
          <Dialog.Title>Где найти Riot ID?</Dialog.Title>
          <Dialog.Description>
            Открой профиль в клиенте League of Legends и наведи курсор на имя игрока.
            Скопируй имя вместе с тегом после #. Например, Raven#RU1.
          </Dialog.Description>
          <Dialog.Close className={styles.dialogClose}>Понятно</Dialog.Close>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

export function PlayerSearch({ onSearch, loading, error }: {
  onSearch: SearchPlayer;
  loading: boolean;
  error: string;
}) {
  const { control, register, handleSubmit, reset, formState: { errors } } = useForm<SearchValues>({
    defaultValues: { id: '', server: 'ru' },
    resolver: zodResolver(searchSchema),
  });
  const [id, server] = useWatch({ control, name: ['id', 'server'] });
  const [focused, setFocused] = useState(false);
  const [active, setActive] = useState(-1);
  const [result, setResult] = useState<{ query: string; server: string; items: Suggestion[] }>();
  const query = id.trim();
  const items = focused && result?.query === query && result.server === server ? result.items : [];
  const visible = items.length > 0;

  useEffect(() => {
    if (!focused || query.length < 2 || query.length > 64) return;
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const params = new URLSearchParams({ q: query, platform: server });
        const response = await fetch(`/api/v1/lol/players/suggestions?${params}`, { signal: controller.signal });
        if (!response.ok) return;
        const parsed = suggestionsSchema.safeParse(await response.json());
        if (!controller.signal.aborted && parsed.success) {
          setActive(-1);
          setResult({ query, server, items: parsed.data });
        }
      } catch {
        // Full Riot ID search remains available without suggestions.
      }
    }, 250);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [focused, query, server]);

  function choose({ game_name, tag_line, platform }: Suggestion) {
    reset({ id: `${game_name}#${tag_line}`, server: platform });
    setFocused(false);
    setActive(-1);
    void onSearch(game_name, tag_line, platform);
  }

  function handleKeys(event: KeyboardEvent<HTMLInputElement>) {
    if (!visible) return;
    if (event.key === 'Escape') {
      setFocused(false);
      setActive(-1);
    } else if (event.key === 'Enter' && items[active] && !loading) {
      event.preventDefault();
      choose(items[active]);
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      const direction = event.key === 'ArrowDown' ? 1 : -1;
      setActive(index => index < 0 && direction < 0 ? items.length - 1 : (index + direction + items.length) % items.length);
    }
  }

  const submit = handleSubmit(({ id, server }) => {
    if (loading) return;
    const [name, tag] = splitRiotId(id);
    setFocused(false);
    setActive(-1);
    return onSearch(name, tag, server);
  });

  return (
    <form className={styles.search} id="profile" onSubmit={submit} role="search" aria-label="Поиск игрока">
      <div className={styles.searchHeading}>
        <label htmlFor="riot-id">Поиск игрока</label>
        <RiotIdHelp />
      </div>
      <div className={styles.fields}>
        <input
          {...register('id', {
            onBlur: () => { setFocused(false); setActive(-1); },
            onChange: () => { setFocused(true); setActive(-1); },
          })}
          id="riot-id"
          className={styles.riotId}
          placeholder="Никнейм#тег"
          autoComplete="off"
          spellCheck={false}
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={visible}
          aria-controls={visible ? 'player-suggestions' : undefined}
          aria-activedescendant={visible && items[active] ? `suggestion-${active}` : undefined}
          aria-describedby={errors.id ? 'riot-id-hint riot-id-error' : 'riot-id-hint'}
          aria-invalid={Boolean(errors.id)}
          onFocus={() => setFocused(true)}
          onKeyDown={handleKeys}
        />
        <div className={styles.region}>
          <span aria-hidden="true">{server.toUpperCase()}</span>
          <select {...register('server')} aria-label="Сервер">
            {servers.map(([value, name]) => (
              <option key={value} value={value}>{value.toUpperCase()} · {name}</option>
            ))}
          </select>
        </div>
        <button className={styles.submit} type="submit" disabled={loading} aria-label="Найти игрока">
          <svg width="32" height="32" viewBox="0 0 32 32" fill="none" aria-hidden="true">
            <circle cx="14" cy="14" r="8.5" stroke="currentColor" strokeWidth="2.6" />
            <path d="m20 20 7 7" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" />
          </svg>
        </button>
        {visible && (
          <ul className={styles.suggestions} id="player-suggestions" role="listbox" aria-label="Найденные игроки">
            {items.map((item, index) => (
              <li
                key={`${item.game_name}#${item.tag_line}`}
                id={`suggestion-${index}`}
                role="option"
                aria-selected={active === index}
                onMouseDown={event => event.preventDefault()}
                onClick={() => { if (!loading) choose(item); }}
                onMouseEnter={() => setActive(index)}
              >
                <span>{item.game_name}<span className={styles.tag}>#{item.tag_line}</span></span>
                <span className={styles.tag}>{item.platform.toUpperCase()}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
      <p className={styles.hint} id="riot-id-hint">Например, Raven#RU1</p>
      {errors.id && <p className={styles.error} id="riot-id-error" role="alert">{errors.id.message}</p>}
      {error && <p className={styles.error} role="alert">Не удалось загрузить профиль. {error}</p>}
      {loading && <p className={styles.hint} role="status">Загружаем профиль и матчи…</p>}
    </form>
  );
}
