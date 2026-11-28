import { Monitor, Moon, Sun } from 'lucide-react';
import { useId } from 'react';
import { useTheme, type ThemePreference } from '../theme/theme-context';

const themes = [
  ['system', 'System'],
  ['light', 'Light'],
  ['dark', 'Dark'],
] as const;

export function ThemeSelect({ segmented = false }: { segmented?: boolean }) {
  const { preference, setPreference } = useTheme();
  const group = useId();
  const Icon = preference === 'system' ? Monitor : preference === 'dark' ? Moon : Sun;
  if (segmented) {
    return (
      <fieldset className="theme-segments">
        <legend className="sr-only">Color theme</legend>
        {themes.map(([value, label]) => (
          <label key={value}>
            <input
              className="sr-only"
              type="radio"
              name={group}
              value={value}
              checked={preference === value}
              onChange={() => setPreference(value)}
            />
            <span>{label}</span>
          </label>
        ))}
      </fieldset>
    );
  }
  return (
    <label className="theme-select">
      <Icon size={16} aria-hidden="true" />
      <span className="sr-only">Color theme</span>
      <select
        value={preference}
        onChange={(event) => setPreference(event.target.value as ThemePreference)}
      >
        {themes.map(([value, label]) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </select>
    </label>
  );
}
